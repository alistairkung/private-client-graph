"""Replay one bounded adjudication through the unchanged canonical graph builder."""
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from benchmark_v3.evaluation_protocol import UnavailablePrediction
from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.extraction.final_supported_relationships import (
    FinalSupportedResponse, project_final_supported_relationships,
)
from private_client_graph.extraction.reasoned_reconciliation import (
    ReconciliationPacket, ReconciliationResult, project_reconciliation,
)
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult

from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .metrics import estimate_cost
from .provider import ModelRequest, ModelResponse, ModelSettings, request_messages
from .results import ReconciliationAudit, ResearchResult
from .retained_inputs import value_digest
from .run_plan import ObservationSlot, RunPlan


def reconciliation_request(packet: ReconciliationPacket, settings: ModelSettings, *, hybrid: bool = False) -> ModelRequest:
    return ModelRequest(stage='reconciliation', source='', reconciliation=packet, settings=settings,
                        hybrid_reconciliation=hybrid)


def reconciliation_input_envelope(request: ModelRequest) -> int:
    # UTF-8 bytes plus chat framing conservatively bound the JSON-mode input.
    return sum(len(text.encode()) for _, text in request_messages(request)) + 512


def build_reconciliation_result(plan: RunPlan, origin: DiscoveryOrigin, slot: ObservationSlot,
                                attempt: Mapping[str, Any] | None) -> ResearchResult | None:
    packet = origin.packets.get(slot.sample_id)
    audit = ReconciliationAudit(status='not_attempted', attempt_id=slot.reconciliation_attempt_id)
    result = ResearchResult(sample_id=slot.sample_id, case_id=slot.case_id, cohort='fresh',
                            configuration=slot.configuration, repetition=slot.repetition,
                            attempt_id=slot.reconciliation_attempt_id, reconciliation=audit)
    assert result.reconciliation is not None
    audit = result.reconciliation
    if packet is None:
        if attempt is not None or slot.reconciliation_attempt_id is not None:
            raise ValueError('Ineligible Condition has a reconciliation attempt')
        failure = origin.unavailable[slot.sample_id]
        result.status, result.stage = 'unavailable', 'extraction'
        result.error_type = failure.error_type
        audit.status = 'worker_admission_failure'
        audit.failure_detail = failure.error_type or failure.outcome
        return result
    if attempt is None:
        return None

    request = reconciliation_request(packet, plan.settings, hybrid=plan.is_hybrid_reconciliation)
    if attempt.get('attempt_id') != slot.reconciliation_attempt_id or attempt.get('request') != request.model_dump(mode='json'):
        raise ValueError('Retained reconciliation attempt differs from its frozen packet')
    audit.receipt_sha256 = value_digest(dict(attempt))
    result.provider_seconds = attempt.get('provider_seconds')
    if attempt['status'] == 'uncertain':
        result.status, result.stage = 'uncertain', 'provider'
        audit.status, audit.failure_detail = 'uncertain', 'A reserved attempt has no sealed completion.'
        return result
    if attempt['status'] == 'provider_error':
        result.status, result.stage = 'provider_error', 'provider'
        result.error_type = attempt.get('error_type')
        audit.status, audit.failure_detail = 'provider_error', result.error_type
        return result
    if attempt['status'] != 'completed':
        raise ValueError('Unknown reconciliation receipt status')

    response = ModelResponse.model_validate(attempt['response'])
    result.usage = response.usage
    result.incremental_cost = estimate_cost(response.usage, plan.pricing)
    if ((response.usage.input_tokens or 0) > AGENT_INPUT_LIMIT
            or (response.usage.output_tokens or 0) > AGENT_OUTPUT_LIMIT):
        raise ValueError('Reconciliation usage exceeded the frozen token envelope')
    schema = FinalSupportedResponse if plan.is_hybrid_reconciliation else ReconciliationResult
    try:
        parsed = schema.model_validate(response.payload)
    except ValidationError:
        result.status, result.stage = 'parse_error', 'parse'
        result.error_type = response.error_type or 'InvalidReconciliationResponse'
        audit.status = 'parse_error'
        audit.failure_detail = ('The response does not match the final-supported relationships schema.'
                                if plan.is_hybrid_reconciliation else
                                'The response does not match the reconciliation decision schema.')
        return result

    try:
        result.sourced_extraction = _project(packet, parsed, audit)
    except ValueError as error:
        result.status, result.stage, result.error_type = 'edit_error', 'edits', 'InvalidReconciliationDecision'
        audit.status, audit.failure_detail = 'decision_error', str(error)
        return result
    try:
        result.state = build_canonical_state(result.sourced_extraction.relationships, sources=packet.sources)
    except ValueError as error:
        result.status, result.stage, result.error_type = 'graph_error', 'graph', type(error).__name__
        audit.status, audit.failure_detail = 'graph_error', str(error)
    else:
        result.graph = reconstruct_graph(result.state)
        audit.status = 'completed'
    return result


def _project(packet: ReconciliationPacket, parsed: FinalSupportedResponse | ReconciliationResult,
             audit: ReconciliationAudit) -> SourcedExtractionResult:
    if isinstance(parsed, FinalSupportedResponse):
        audit.final_supported = parsed
        return project_final_supported_relationships(packet, parsed).extraction
    audit.decisions = parsed.decisions
    return project_reconciliation(packet, parsed)
