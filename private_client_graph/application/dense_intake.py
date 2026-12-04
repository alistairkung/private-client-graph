"""Orchestrate the internal synthetic Dense milestone with an injected model boundary."""
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
import logging
from time import monotonic
from typing import Any, Protocol, TypeVar, cast
from uuid import UUID

from pydantic import BaseModel, ValidationError

from private_client_graph.extraction.final_supported_relationships import (
    FinalSupportedResponse, project_final_supported_relationships,
)
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput
from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.persistence import dense_jobs
from private_client_graph.persistence.proposal_errors import DuplicateReference
from private_client_graph.pipeline import Pipeline, PipelineExecutionError
from private_client_graph.research.evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, exceeds_provider_limits
from private_client_graph.research.provider import ModelRequest, ModelResponse, ModelSettings, model_request_digest

from .analysis_config import APPROVED_APPLICATION_PIPELINE_CONFIG
from .dense_analysis import DenseRunFailure, PassageEncoder, preflight_workers, prepare_reconciliation
from .dense_intake_contracts import AttemptStage, ClaimedDenseJob, DenseJobStatus, DenseSnapshot, DenseStage, WorkspaceApproval
from .pdf_acquisition import PdfAcquisitionError
from .proposal_contracts import MatterIntakeMetadata
from .proposal_errors import ProposalFailure
from .proposal_sources import PdfSourceInput, acquire_proposal_sources

Response = TypeVar('Response', bound=BaseModel)
_LOGGER = logging.getLogger(__name__)


class SubstitutedProvider(Protocol):
    def __call__(self, request: ModelRequest, *, max_output_tokens: int) -> ModelResponse: ...


@dataclass(frozen=True)
class DensePilot:
    """Only explicitly injected local/test composition can mount this intake."""
    subjects: Callable[[], set[str]]
    provider: SubstitutedProvider
    encoder: Callable[[], PassageEncoder]
    workspace_authority: Callable[[WorkspaceApproval], AbstractContextManager[None]] | None = None
    _pending_dispatches: set[Future[Any]] = field(default_factory=set, init=False, compare=False, repr=False)

    @cached_property
    def _encoder(self) -> PassageEncoder:
        return self.encoder()

    def eligible(self, subject: str) -> bool:
        return subject in self.subjects()

    def submit(self, subject: str, request_id: UUID, metadata: MatterIntakeMetadata,
               inputs: list[PdfSourceInput]) -> DenseJobStatus:
        if not self.eligible(subject):
            raise ProposalFailure('dense_access_denied', 'Dense analysis access is unavailable.', status_code=403)
        try:
            sources = acquire_proposal_sources(inputs)
        except PdfAcquisitionError as error:
            raise ProposalFailure(error.code, error.message, retryable=error.retryable) from None
        return dense_jobs.enqueue(subject, request_id, DenseSnapshot(metadata=metadata, sources=sources))

    def run_next(self) -> bool:
        """Claim one durable job. Restart recovery never repeats a reserved dispatch."""
        self._pending_dispatches.difference_update(
            [future for future in self._pending_dispatches if future.done()]
        )
        if self._pending_dispatches:
            # A stopped job can still have work in its provider transport.
            # Drain it before taking another job to preserve the single-job envelope.
            return False
        job = dense_jobs.claim()
        if job is None:
            return False
        try:
            state = self._analyse(job)
            self._advance(job, 'publication')
            with self._authorize_workspace(job):
                if not dense_jobs.publish(job.id, state):
                    raise DenseRunFailure('job_stopped')
        except DenseRunFailure as error:
            dense_jobs.terminate(job.id, error.code)
        except DuplicateReference:
            dense_jobs.terminate(job.id, 'duplicate_reference')
        except dense_jobs.ProposalDeadlineReached:
            dense_jobs.terminate(job.id, 'job_deadline')
        except Exception:
            # Exception details can contain provider or Source text.
            _LOGGER.error('Dense intake %s failed unexpectedly', job.id)
            dense_jobs.terminate(job.id, 'internal_error')
        return True

    def _analyse(self, job: ClaimedDenseJob) -> CanonicalState:
        with self._authorize_workspace(job):
            pass
        sources = job.snapshot.sources
        settings = ModelSettings()
        requests = [
            ModelRequest(stage=role, source='', sources=sources, settings=settings,
                         worker_prompt_version='live-dense-v1')
            for role in WORKER_ROLES
        ]
        try:
            passages = preflight_workers(requests, sources, self._encoder)
        except (OSError, ValueError) as error:
            raise DenseRunFailure('encoder_unavailable') from error

        self._advance(job, 'discovery')
        workers = self._run_provider_stage(job, requests, WorkerOutput)
        packet = build_reconciliation_packet(sources, dict(zip(WORKER_ROLES, workers, strict=True)))
        if any(item.evidence_reference is None for worker in packet.workers.values() for item in worker.candidates):
            raise DenseRunFailure('invalid_worker_evidence')
        if any(None in item.evidence_references for worker in packet.workers.values() for item in worker.findings):
            raise DenseRunFailure('invalid_worker_evidence')

        self._advance(job, 'retrieval')
        try:
            request = prepare_reconciliation(packet, settings, self._encoder, passages,
                                             monotonic() + min(45, _remaining(job)))
        except ValueError as error:
            raise DenseRunFailure('invalid_retrieval') from error

        self._advance(job, 'reconciliation')
        response, = self._run_provider_stage(job, (request,), FinalSupportedResponse)
        try:
            extraction = project_final_supported_relationships(packet, response).extraction
        except ValueError as error:
            raise DenseRunFailure(_reconciliation_error(error)) from error
        self._advance(job, 'construction')
        try:
            return Pipeline(APPROVED_APPLICATION_PIPELINE_CONFIG).run_from_sourced_extraction(sources, extraction).state
        except PipelineExecutionError as error:
            raise DenseRunFailure('invalid_graph') from error

    def _run_provider_stage(
        self, job: ClaimedDenseJob, requests: Sequence[ModelRequest], schema: type[Response],
    ) -> list[Response]:
        executor = ThreadPoolExecutor(max_workers=len(requests))
        futures = []
        try:
            for request in requests:
                future = executor.submit(self._dispatch, job, request, schema)
                self._pending_dispatches.add(future)
                futures.append(future)
            _require_finished(job, futures)
            return [future.result() for future in futures]
        finally:
            # An interrupted stage returns promptly. Late work has no path to publication.
            executor.shutdown(wait=False, cancel_futures=True)
            self._pending_dispatches.difference_update([future for future in futures if future.done()])

    def _dispatch(self, job: ClaimedDenseJob, request: ModelRequest, schema: type[Response]) -> Response:
        stage = cast(AttemptStage, request.stage)
        with self._authorize_workspace(job):
            if not dense_jobs.reserve(job.id, stage, model_request_digest(request)):
                raise DenseRunFailure('job_stopped')
        try:
            response = self.provider(request, max_output_tokens=AGENT_OUTPUT_LIMIT)
        except (TimeoutError, ConnectionError) as error:
            dense_jobs.settle(job.id, stage, 'uncertain')
            raise DenseRunFailure('provider_outcome_unknown') from error
        except Exception as error:
            dense_jobs.settle(job.id, stage, 'failed')
            raise DenseRunFailure('provider_failed') from error
        dense_jobs.settle(job.id, stage, 'completed')
        return _validated_response(response, schema)

    def _advance(self, job: ClaimedDenseJob, stage: DenseStage) -> None:
        self._require_eligible(job)
        if not dense_jobs.advance(job.id, stage):
            raise DenseRunFailure('job_stopped')

    def _authorize_workspace(self, job: ClaimedDenseJob) -> AbstractContextManager[None]:
        self._require_eligible(job)
        if job.workspace_approval is None:
            return nullcontext()
        if self.workspace_authority is None:
            raise DenseRunFailure('workspace_approval_unavailable')
        return self.workspace_authority(job.workspace_approval)

    def _require_eligible(self, job: ClaimedDenseJob) -> None:
        if not self.eligible(job.subject):
            raise DenseRunFailure('access_revoked')


def _remaining(job: ClaimedDenseJob) -> float:
    return max(0, (job.deadline - datetime.now(UTC)).total_seconds())


def _require_finished(job: ClaimedDenseJob, futures: Sequence[Future[Response]]) -> None:
    deadline = monotonic() + min(90, _remaining(job))
    pending = set(futures)
    while pending and dense_jobs.can_continue(job.id):
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        _, pending = wait(pending, timeout=min(0.25, remaining))
    if monotonic() >= deadline:
        raise DenseRunFailure('stage_deadline')
    if pending or not dense_jobs.can_continue(job.id):
        raise DenseRunFailure('stage_interrupted')


def _validated_response(response: ModelResponse, schema: type[Response]) -> Response:
    metadata = response.raw_response.get('response_metadata', {})
    finish = metadata.get('finish_reason') if isinstance(metadata, dict) else None
    if finish == 'length':
        raise DenseRunFailure('provider_output_limit')
    if exceeds_provider_limits(response.usage, AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT):
        raise DenseRunFailure('provider_token_limit')
    if response.error_type is not None or finish not in (None, 'stop', 'tool_calls'):
        raise DenseRunFailure('provider_invalid_response')
    try:
        return schema.model_validate(response.payload)
    except ValidationError as error:
        raise DenseRunFailure('provider_invalid_response') from error


def _reconciliation_error(error: ValueError) -> str:
    return {
        'Correction requires a worker-raised endpoint': 'unraised_endpoint',
        'Final relationship conflicts with an unresolved claim': 'unresolved_conflict',
    }.get(str(error), 'invalid_reconciliation')
