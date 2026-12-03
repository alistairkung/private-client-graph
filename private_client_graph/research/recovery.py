"""Run and reconstruct bounded recovery from Source-only inputs and sealed attempts."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.extraction.evidence_recovery import (
    RecoveryFlag, RecoveryPlanningResponse, RecoveryReassessmentPacket, RecoveryReassessmentResponse,
    RecoverySkipPlan, verify_recovery_plan,
)
from private_client_graph.extraction.recovery_publication import (
    ValidatedRecoveryChange, publish_recovery, validate_recovery_change,
)
from private_client_graph.extraction.recovery_search import (
    RecoverySearchRecord, recovery_source_hashes,
)

from .provider import RECOVERY_INPUT_LIMIT, RECOVERY_OUTPUT_LIMIT, ModelRequest, ModelResponse, ModelSettings, json_request_envelope
from .recovery_audit import RecoveryAttemptAudit, RecoveryAudit, RecoveryFlagAudit
from .recovery_inputs import (
    RecoveryCondition, RecoveryFlagCommitment, ordered_source_digest, planning_request, reassessment_request, request_digest,
)
from .digests import value_digest
from .retrieval import LITERAL_SOURCE_TOOL, RetrievalTool

AttemptReader = Callable[[str, ModelRequest], Mapping[str, Any] | None]
SearchRecorder = Callable[[str, RecoverySearchRecord], None]


@dataclass(frozen=True)
class FlagResult:
    audit: RecoveryFlagAudit
    change: ValidatedRecoveryChange | None = None


@dataclass(frozen=True)
class RecoveryObservation:
    audit: RecoveryAudit
    state: CanonicalState | None
    candidates: SourcedExtractionResult | None


def recover_observation(condition: RecoveryCondition, settings: ModelSettings, observe: AttemptReader, *,
                        parent_run_id: str, discovery_run_id: str, record_search: SearchRecorder | None = None,
                        retrieval: RetrievalTool = LITERAL_SOURCE_TOOL,
                        ) -> RecoveryObservation | None:
    _verify_condition(condition)
    audit = RecoveryAudit(parent_run_id=parent_run_id, discovery_run_id=discovery_run_id, status='no_flags')
    if condition.state is None:
        audit.status = 'inherited_unavailable'
        audit.failure_detail = condition.inherited_error or condition.commitment.inherited_status
        return RecoveryObservation(audit, None, None)
    assert condition.candidates is not None
    if not condition.flags:
        return RecoveryObservation(audit, condition.state, condition.candidates)

    changes = []
    for flag, frozen in zip(condition.flags, condition.commitment.flags, strict=True):
        outcome = _review_flag(flag, frozen, condition, settings, observe, record_search, retrieval)
        if outcome is None:
            return None
        audit.flags.append(outcome.audit)
        if outcome.change is not None:
            changes.append(outcome.change)
    publication = publish_recovery(condition.state, condition.candidates, condition.flags, changes)
    audit.status = publication.status
    audit.remaining_flag_ids = publication.remaining_flag_ids
    audit.failure_detail = publication.diagnostics.get('publication')
    for row in audit.flags:
        flag_id = row.flag.flag_id
        row.applied = flag_id in publication.applied_flag_ids
        if row.applied:
            row.added_attachments = [attachment for attachment in row.proposed_attachments if not attachment.already_attached]
        if flag_id in publication.diagnostics:
            row.diagnostic = publication.diagnostics[flag_id]
    return RecoveryObservation(audit, publication.graph, publication.candidates)


def _review_flag(flag: RecoveryFlag, frozen: RecoveryFlagCommitment, condition: RecoveryCondition,
                 settings: ModelSettings, observe: AttemptReader, record_search: SearchRecorder | None,
                 retrieval: RetrievalTool,
                 ) -> FlagResult | None:
    request = planning_request(flag, settings, version=condition.planning_version)
    if frozen.flag_id != flag.flag_id or frozen.planning_request_sha256 != request_digest(request):
        raise ValueError('Recovery planning packet differs from its frozen request')
    planned = _read_attempt(frozen.planning_attempt_id, request, observe)
    if planned is None:
        return None
    planning, response = planned
    audit = RecoveryFlagAudit(flag=flag, planning=planning, diagnostic=planning.failure_detail)
    if response is None:
        return FlagResult(audit)
    try:
        assert request.recovery_planning is not None
        parsed = RecoveryPlanningResponse.model_validate(response.payload)
        audit.plan = parsed
        intent = verify_recovery_plan(request.recovery_planning, parsed)
    except ValueError as error:
        audit.diagnostic = _invalid(planning, error)
        return FlagResult(audit)
    if isinstance(intent, RecoverySkipPlan):
        audit.diagnostic = intent.reason
        return FlagResult(audit)
    try:
        search = retrieval.search(intent, condition.sources)
    except ValueError as error:
        audit.diagnostic = f'Search failed: {error}'
        return FlagResult(audit)
    audit.search = search
    if record_search is not None:
        record_search(frozen.planning_attempt_id, search)
    packet = RecoveryReassessmentPacket(flag=flag, plan=intent, search=search)
    return _review_reassessment(audit, packet, frozen, condition, settings, observe)


def _review_reassessment(audit: RecoveryFlagAudit, packet: RecoveryReassessmentPacket, frozen: RecoveryFlagCommitment,
                         condition: RecoveryCondition, settings: ModelSettings, observe: AttemptReader
                         ) -> FlagResult | None:
    request = reassessment_request(packet, settings, version=condition.reassessment_version)
    observed = _read_attempt(frozen.reassessment_attempt_id, request, observe)
    if observed is None:
        return None
    reassessment, response = observed
    audit.reassessment, audit.diagnostic = reassessment, reassessment.failure_detail
    if response is None:
        return FlagResult(audit)
    try:
        parsed = RecoveryReassessmentResponse.model_validate(response.payload)
        audit.decision = parsed
        change = validate_recovery_change(packet, parsed, condition.sources, receipt_id=reassessment.attempt_id)
    except ValueError as error:
        audit.diagnostic = _invalid(reassessment, error)
        return FlagResult(audit)
    audit.proposed_attachments = change.attachments
    return FlagResult(audit, change)


def _read_attempt(attempt_id: str, request: ModelRequest, observe: AttemptReader
                  ) -> tuple[RecoveryAttemptAudit, ModelResponse | None] | None:
    audit = RecoveryAttemptAudit(attempt_id=attempt_id, status='completed', request_sha256=request_digest(request))
    if json_request_envelope(request) > RECOVERY_INPUT_LIMIT:
        audit.status, audit.failure_detail = 'envelope_exceeded', 'Recovery packet exceeds its frozen input envelope'
        return audit, None
    attempt = observe(attempt_id, request)
    if attempt is None:
        return None
    if attempt.get('attempt_id') != attempt_id or attempt.get('request') != request.model_dump(mode='json'):
        raise ValueError('Retained recovery attempt differs from its scoped request')
    audit.receipt_sha256 = value_digest(dict(attempt))
    audit.provider_seconds = attempt.get('provider_seconds')
    if attempt['status'] == 'uncertain':
        audit.status, audit.failure_detail = 'uncertain', 'Reserved attempt has no sealed completion'
        return audit, None
    if attempt['status'] == 'provider_error':
        audit.status, audit.failure_detail = 'provider_error', attempt.get('error_type') or 'Provider failed'
        return audit, None
    if attempt['status'] != 'completed':
        raise ValueError('Unknown recovery receipt outcome')
    response = ModelResponse.model_validate(attempt['response'])
    audit.usage, audit.returned_model = response.usage, response.returned_model
    if ((response.usage.input_tokens or 0) > RECOVERY_INPUT_LIMIT
            or (response.usage.output_tokens or 0) > RECOVERY_OUTPUT_LIMIT):
        audit.status, audit.failure_detail = 'envelope_exceeded', 'Provider usage exceeded the frozen recovery envelope'
        return audit, None
    return audit, response


def _invalid(attempt: RecoveryAttemptAudit, error: ValueError) -> str:
    message = error.errors(include_input=False)[0]['msg'] if isinstance(error, ValidationError) else str(error)
    attempt.status, attempt.failure_detail = 'invalid', message
    return message


def _verify_condition(condition: RecoveryCondition) -> None:
    frozen = condition.commitment
    if (ordered_source_digest(condition.sources) != frozen.source_digest
            or recovery_source_hashes(condition.sources) != frozen.source_hashes):
        raise ValueError('Recovery Sources differ from the committed bundle')
    state_digest = value_digest(condition.state.model_dump(mode='json')) if condition.state is not None else None
    candidates_digest = (value_digest(condition.candidates.model_dump(mode='json'))
                         if condition.candidates is not None else None)
    if (state_digest != frozen.state_digest or candidates_digest != frozen.candidates_digest
            or (condition.state is None) != (condition.candidates is None)
            or (condition.state is None) != (frozen.inherited_status is not None)
            or (condition.state is not None and condition.state.sources != condition.sources)):
        raise ValueError('Recovery graph differs from its committed reflected state')
