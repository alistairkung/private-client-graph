"""Replay a Reflector response into one atomic child observation."""
from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import ValidationError

from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.extraction.reflector import ReflectionPacket, VerifiedReflectionDecision, construct_reflected_graph
from private_client_graph.extraction.reflector_exact_edge import reflection_schema_for_version, verify_reflection_decisions
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.canonical_state import CanonicalState

from .benchmark_v4_discovery_origin import ReflectionOrigin
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .metrics import estimate_cost
from .plan import Pricing
from .provider import ModelRequest, ModelResponse, ModelSettings
from .reconciliation_replay import reconciliation_input_envelope
from .results import ReflectionAudit, ResearchResult
from .retained_inputs import value_digest
from .run_plan import ObservationSlot, RunPlan


def reflection_request(packet: ReflectionPacket, settings: ModelSettings, *, version: int = 1) -> ModelRequest:
    return ModelRequest(stage='reflection', source='', reflection=packet, settings=settings, reflection_version=version)


def require_reflection_envelopes(packets: Iterable[ReflectionPacket], settings: ModelSettings, *, version: int) -> None:
    for packet in packets:
        envelope = reconciliation_input_envelope(reflection_request(packet, settings, version=version))
        if envelope + AGENT_OUTPUT_LIMIT > min(1_000_000, AGENT_INPUT_LIMIT):
            raise ValueError('A frozen reflection packet exceeds its context envelope')


def build_reflection_result(plan: RunPlan, origin: ReflectionOrigin, slot: ObservationSlot,
                            attempt: Mapping[str, Any] | None) -> ResearchResult | None:
    result, _ = evaluate_reflection_slot(plan, origin, slot, attempt)
    return result


def evaluate_reflection_slot(plan: RunPlan, origin: ReflectionOrigin, slot: ObservationSlot,
                             attempt: Mapping[str, Any] | None) -> tuple[ResearchResult | None, ModelRequest | None]:
    """Resolve the legacy Run slot around the shared, versioned Pruning behaviour."""
    packet = origin.packets.get(slot.sample_id)
    parent = origin.parent_results[slot.sample_id]
    attempt_id = slot.reflection_attempt_id
    audit = ReflectionAudit(status='not_attempted', parent_run_id=origin.lineage.run_id, attempt_id=attempt_id)
    result = ResearchResult(sample_id=slot.sample_id, case_id=slot.case_id, cohort='fresh',
                            configuration=slot.configuration, repetition=slot.repetition, attempt_id=attempt_id,
                            reflection=audit)
    if packet is None:
        if attempt is not None or attempt_id is not None:
            raise ValueError('Ineligible Condition has a reflection attempt')
        failure = origin.unavailable[slot.sample_id]
        result.status, result.stage, result.error_type = parent.status, parent.stage, parent.error_type
        audit.status = 'inherited_unavailable'
        graph_detail = parent.parallel_discovery.graph_error_detail if parent.parallel_discovery else None
        audit.failure_detail = graph_detail or failure.error_type or failure.outcome
        return result, None
    version = plan.benchmark_design().label.version
    action = advance_pruning(packet, plan.settings, attempt, result, audit, version=version, pricing=plan.pricing)
    if isinstance(action, ModelRequest):
        return None, action
    if action is None:
        return result, None
    assert parent.state is not None and parent.sourced_extraction is not None
    return publish_pruning(result, audit, parent.state, parent.sourced_extraction, action), None


def publish_pruning(result: ResearchResult, audit: ReflectionAudit, parent: CanonicalState,
                    candidates: SourcedExtractionResult, decisions: list[VerifiedReflectionDecision]) -> ResearchResult:
    """Apply only the verified removals, preserving all other parent attachments."""
    try:
        extraction, state = construct_reflected_graph(parent, candidates, decisions)
        graph = reconstruct_graph(state)
    except ValueError as error:
        result.status, result.stage, result.error_type = 'graph_error', 'graph', type(error).__name__
        audit.status, audit.failure_detail = 'graph_error', str(error)
        return result
    result.sourced_extraction, result.state, result.graph = extraction, state, graph
    audit.status = 'completed'
    return result


def advance_pruning(packet: ReflectionPacket, settings: ModelSettings, attempt: Mapping[str, Any] | None,
                    result: ResearchResult, audit: ReflectionAudit, *, version: int, pricing: Pricing | None
                    ) -> ModelRequest | list[VerifiedReflectionDecision] | None:
    """Request Pruning, interpret its matching receipt, or retain the original failure."""
    request = reflection_request(packet, settings, version=version)
    if attempt is None:
        return request
    if (audit.attempt_id is None or attempt.get('attempt_id') != audit.attempt_id
            or attempt.get('request') != request.model_dump(mode='json')):
        raise ValueError('Retained reflection attempt differs from its frozen packet')
    audit.receipt_sha256 = value_digest(dict(attempt))
    result.provider_seconds = attempt.get('provider_seconds')
    response = _retained_response(pricing, attempt, result, audit)
    if response is None:
        return None

    try:
        parsed = reflection_schema_for_version(version).model_validate(response.payload)
    except ValidationError:
        result.status, result.stage = 'parse_error', 'parse'
        result.error_type = response.error_type or 'InvalidReflectionResponse'
        audit.status, audit.failure_detail = 'parse_error', 'The response does not match the reflection decision schema.'
        return None
    try:
        audit.decisions = verify_reflection_decisions(packet, parsed)
    except ValueError as error:
        result.status, result.stage, result.error_type = 'edit_error', 'edits', 'InvalidReflectionDecision'
        audit.status, audit.failure_detail = 'decision_error', str(error)
        return None
    return audit.decisions


def _retained_response(pricing: Pricing | None, attempt: Mapping[str, Any], result: ResearchResult,
                       audit: ReflectionAudit) -> ModelResponse | None:
    if attempt['status'] == 'uncertain':
        result.status, result.stage = 'uncertain', 'provider'
        audit.status, audit.failure_detail = 'uncertain', 'A reserved attempt has no sealed completion.'
        return None
    if attempt['status'] == 'provider_error':
        result.status, result.stage, result.error_type = 'provider_error', 'provider', attempt.get('error_type')
        audit.status, audit.failure_detail = 'provider_error', result.error_type
        return None
    if attempt['status'] != 'completed':
        raise ValueError('Unknown reflection receipt status')
    response = ModelResponse.model_validate(attempt['response'])
    result.usage = response.usage
    result.incremental_cost = estimate_cost(response.usage, pricing)
    audit.returned_model = response.returned_model
    metadata = response.raw_response.get('response_metadata', {})
    audit.system_fingerprint = metadata.get('system_fingerprint')
    if ((response.usage.input_tokens or 0) > AGENT_INPUT_LIMIT
            or (response.usage.output_tokens or 0) > AGENT_OUTPUT_LIMIT):
        result.status, result.stage, result.error_type = 'provider_error', 'provider', 'ReflectionEnvelopeExceeded'
        audit.status, audit.failure_detail = 'provider_error', 'Usage exceeded the frozen reflection envelope.'
        return None
    return response
