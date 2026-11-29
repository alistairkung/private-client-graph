"""Replay the verified worker outputs and deterministic merge."""
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput, WorkerRole
from private_client_graph.graph import SYMMETRIC_TYPES, build_canonical_state
from private_client_graph.models import RelationshipType, SourcedExtractionResult, SourcedRelationshipCandidate
from private_client_graph.models.source import Source

from .inputs import ResearchInput
from .metrics import estimate_cost
from .plan import Pricing
from .provider import ModelRequest, ModelResponse, ModelSettings
from .results import DirectedDiscoveryConflict, DiscoveryWorkerAudit, ParallelDiscoveryAudit, ResearchResult
from .retained_inputs import value_digest
from .run_plan import ObservationSlot

_CandidateKey = tuple[str, RelationshipType, str, str, str]


def worker_request(role: WorkerRole, template: ResearchInput, settings: ModelSettings) -> ModelRequest:
    """Both requests see the same frozen Sources, in their original order."""
    return ModelRequest(stage=role, source='', sources=template.sources, settings=settings)


def build_parallel_result(template: ResearchInput, slot: ObservationSlot,
                          attempts: Mapping[WorkerRole, Mapping[str, Any]], *,
                          pricing: Pricing | None) -> ResearchResult:
    """Replay the merge and construction from retained worker receipts without a provider."""
    if template.sources is None or slot.worker_attempt_ids is None:
        raise ValueError('Parallel replay requires frozen Sources and worker attempt identities')
    parsed: list[WorkerOutput] = []
    workers: dict[WorkerRole, DiscoveryWorkerAudit] = {}
    for role in WORKER_ROLES:
        worker, output = read_worker_receipt(slot.worker_attempt_ids[role], attempts.get(role), template.sources, pricing)
        workers[role] = worker
        if worker.status == 'completed' and output is not None:
            parsed.append(output)

    pair_seconds = _retained_pair_seconds(attempts)
    audit = ParallelDiscoveryAudit(workers=workers, pair_seconds=pair_seconds)
    result = ResearchResult(sample_id=slot.sample_id, case_id=slot.case_id, cohort='fresh',
                            configuration=slot.configuration, repetition=slot.repetition,
                            provider_seconds=pair_seconds, parallel_discovery=audit)
    if len(parsed) != len(WORKER_ROLES):
        _record_failed_pair(result, workers)
        return result

    merged, duplicate_candidates, conflicts = _merge_workers(parsed)
    audit.duplicate_candidates = duplicate_candidates
    audit.directed_conflicts = conflicts
    result.sourced_extraction = merged
    try:
        result.state = build_canonical_state(merged.relationships, sources=template.sources)
    except ValueError as error:
        result.status, result.stage = 'graph_error', 'graph'
        result.error_type = type(error).__name__
        audit.graph_error_detail = str(error)
    else:
        result.graph = reconstruct_graph(result.state)
    return result


def _retained_pair_seconds(attempts: Mapping[WorkerRole, Mapping[str, Any]]) -> float | None:
    durations = [attempt['parallel_pair_seconds'] for attempt in attempts.values() if 'parallel_pair_seconds' in attempt]
    if len(durations) > 1:
        raise ValueError('Parallel Discovery has multiple retained pair durations')
    return durations[0] if durations else None


def read_worker_receipt(attempt_id: str, attempt: Mapping[str, Any] | None, sources: list[Source],
                        pricing: Pricing | None = None) -> tuple[DiscoveryWorkerAudit, WorkerOutput | None]:
    if attempt is None:
        return DiscoveryWorkerAudit(attempt_id=attempt_id, status='not_attempted'), None
    if attempt.get('attempt_id') != attempt_id:
        raise ValueError('Retained worker attempt does not match its frozen identity')
    status = attempt['status']
    audit = DiscoveryWorkerAudit(attempt_id=attempt_id, receipt_sha256=value_digest(dict(attempt)),
        status=status, error_type=attempt.get('error_type'), provider_seconds=attempt.get('provider_seconds'))
    if status != 'completed':
        return audit, None
    response = ModelResponse.model_validate(attempt['response'])
    audit.usage = response.usage
    audit.incremental_cost = estimate_cost(response.usage, pricing)
    audit.returned_model = response.returned_model
    audit.system_fingerprint = response.raw_response.get('response_metadata', {}).get('system_fingerprint')
    try:
        output = WorkerOutput.model_validate(response.payload)
    except ValidationError:
        audit.status, audit.error_type = 'parse_error', response.error_type or 'ValidationError'
        return audit, None
    try:
        _validate_finding_citations(output, sources)
    except ValueError as error:
        # The original structured output remains inspectable even when a citation fails.
        audit.status, audit.error_type, audit.error_detail = 'parse_error', 'InvalidFindingCitation', str(error)
    return audit, output


def _validate_finding_citations(output: WorkerOutput, sources: list[Source]) -> None:
    source_texts = {source.id: source.text for source in sources}
    for index, finding in enumerate(output.findings, start=1):
        for quotation in finding.quotations:
            if (quotation.source_id not in source_texts or not quotation.supporting_text.strip()
                    or quotation.supporting_text not in source_texts[quotation.source_id]):
                raise ValueError(f'Documentary Finding {index} requires a verbatim quotation from its attributed Source')


def _record_failed_pair(result: ResearchResult, workers: Mapping[WorkerRole, DiscoveryWorkerAudit]) -> None:
    def first_with_status(status: str) -> DiscoveryWorkerAudit | None:
        return next((worker for worker in workers.values() if worker.status == status), None)

    if (worker := first_with_status('uncertain')) is not None:
        result.status, result.stage = 'uncertain', 'provider'
    elif (worker := first_with_status('provider_error')) is not None:
        result.status, result.stage = 'provider_error', 'provider'
    elif (worker := first_with_status('parse_error')) is not None:
        result.status, result.stage = 'parse_error', 'parse'
    else:
        result.status, result.stage = 'unavailable', 'extraction'
        return
    result.error_type = worker.error_type


def _merge_workers(outputs: list[WorkerOutput]) -> tuple[
    SourcedExtractionResult, int, list[DirectedDiscoveryConflict]
]:
    keys: set[_CandidateKey] = set()
    total = 0
    for output in outputs:
        total += len(output.relationships)
        for candidate in output.relationships:
            source, target = candidate.source_name, candidate.target_name
            if candidate.relationship_type in SYMMETRIC_TYPES:
                source, target = sorted((source, target))
            keys.add((source, candidate.relationship_type, target, candidate.source_id, candidate.supporting_text))
    candidates = SourcedExtractionResult(relationships=[
        SourcedRelationshipCandidate(source_name=source, relationship_type=kind, target_name=target,
                                      source_id=source_id, supporting_text=quote)
        for source, kind, target, source_id, quote in sorted(keys)
    ])
    directed = {(source, kind, target) for source, kind, target, _, _ in keys if kind not in SYMMETRIC_TYPES}
    conflicts = [
        DirectedDiscoveryConflict(source_name=source, relationship_type=kind, target_name=target)
        for source, kind, target in sorted(directed) if source < target and (target, kind, source) in directed
    ]
    return candidates, total - len(keys), conflicts
