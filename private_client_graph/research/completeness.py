"""Freeze scoped completeness requests and replay atomic enrichment outcomes."""
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from benchmark_v3.evaluation_protocol import UnavailablePrediction
from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.extraction.evidence_completeness import (
    COMPLETENESS_INPUT_LIMIT, COMPLETENESS_OUTPUT_LIMIT, CompletenessPacket, CompletenessResponse,
    CompletenessSearchResponse, CompletenessSelection,
    build_completeness_packet, completeness_search_packet, build_completeness_selection,
    enrich_evidence, require_searched_quotes, review_completeness_proposals,
)
from private_client_graph.extraction.recovery_search import RecoverySearchRecord

from .agent_designs import completeness_selector_version
from .artifacts import Bundle
from .benchmark_v4_discovery_origin import ReflectionOrigin
from .live_accounting import plan_digest
from .retained_reflector import load_published_reflector
from .metrics import estimate_cost
from .plan import Pricing
from .provider import ModelRequest, ModelResponse, ModelSettings, TokenUsage, json_request_envelope
from .provider import model_request_digest as completeness_request_digest
from .retained_inputs import RetainedCompletenessCondition, RetainedCompletenessLineage, input_digests, value_digest
from .results import CompletenessAudit, ResearchResult
from .retrieval import LITERAL_SOURCE_TOOL, RecordedRetrieval, RetrievalTool
from .run_plan import ObservationSlot, RunPlan

if TYPE_CHECKING:
    from .benchmark_v4 import BenchmarkWorkload
    from .execution import Provider
    from .tracing import ResearchTracing


@dataclass(frozen=True)
class CompletenessOrigin:
    lineage: RetainedCompletenessLineage
    parents: dict[str, ResearchResult]
    packets: dict[str, CompletenessPacket]
    unavailable: dict[str, UnavailablePrediction]
    discovery: ReflectionOrigin
    reflection_attempts: list[dict]
    reflection_pricing: Pricing | None


def load_completeness_origin(root: Path, experiment: str, run: str, workload: 'BenchmarkWorkload',
                             settings: ModelSettings, selected: tuple[str, ...] | None = None,
                             mode: Literal['search', 'full_context'] = 'search') -> CompletenessOrigin:
    bundle, plan, attempts, verified = load_published_reflector(root, experiment, run, workload)
    assert isinstance(verified.origin, ReflectionOrigin)
    receipts = {attempt['attempt_id']: value_digest(attempt) for attempt in attempts}

    parents, packets, unavailable, commitments = {}, {}, {}, {}
    for item, template, slot in zip(workload.roster.inputs, plan.inputs, plan.planned_slots, strict=True):
        result = verified.results[item.id]
        parents[slot.sample_id] = result
        graph_digest = request_digest = None
        if result.state is None:
            failure = verified.predictions[item.id]
            if not isinstance(failure, UnavailablePrediction):
                raise ValueError('Reflector graph availability differs from its retained outcome')
            unavailable[slot.sample_id] = failure
        else:
            if result.state.sources != template.sources or result.reflection is None or result.reflection.status != 'completed':
                raise ValueError('Published Reflector graph differs from the frozen Sources or decisions')
            graph_digest = value_digest(result.state.model_dump(mode='json'))
            if result.state.relationships and (selected is None or template.sample_id in selected):
                packet = build_completeness_packet(result.state, result.reflection.decisions or [])
                request = completeness_request(packet, settings, mode)
                if json_request_envelope(request) > COMPLETENESS_INPUT_LIMIT:
                    raise ValueError(f'Completeness input exceeds its frozen envelope for {template.sample_id}')
                packets[slot.sample_id] = packet
                request_digest = completeness_request_digest(request)
        commitments[template.sample_id] = RetainedCompletenessCondition(
            source_digest=input_digests(template)['source_digest'], parent_graph_digest=graph_digest,
            parent_result_digest=value_digest(result.model_dump(mode='json')),
            parent_receipt_digest=receipts.get(slot.reflection_attempt_id) if slot.reflection_attempt_id else None,
            request_digest=request_digest)
    if selected is not None and selected != tuple(key for key, value in commitments.items() if value.request_digest):
        raise ValueError('Completeness panel must select distinct eligible Conditions in roster order')
    lineage = RetainedCompletenessLineage(experiment_id=experiment, run_id=run, plan_digest=plan_digest(bundle),
        discovery_run_id=verified.origin.lineage.run_id,
        discovery_lineage_digest=value_digest(verified.origin.lineage.model_dump(mode='json')),
        mode=mode, selected_inputs=selected, conditions=commitments)
    return CompletenessOrigin(lineage, parents, packets, unavailable, verified.origin, attempts, plan.pricing)


def verify_completeness_origin(bundle: Bundle, workload: 'BenchmarkWorkload') -> CompletenessOrigin:
    plan = bundle.plan
    assert isinstance(plan, RunPlan) and plan.retained_completeness_lineage is not None
    frozen = plan.retained_completeness_lineage
    origin = load_completeness_origin(bundle.path.parent, frozen.experiment_id, frozen.run_id, workload,
                                      plan.settings, frozen.selected_inputs, frozen.mode)
    if origin.lineage != frozen:
        raise ValueError('Retained Reflector graph, Sources or requests differ from the frozen lineage')
    return origin


def completeness_request(packet: CompletenessPacket, settings: ModelSettings,
                         mode: Literal['search', 'full_context']) -> ModelRequest:
    if mode == 'search':
        return ModelRequest(stage='completeness_search', source='', settings=settings,
                            completeness_search=completeness_search_packet(packet))
    return ModelRequest(stage='completeness', source='', settings=settings, completeness=packet)


def execute_completeness(bundle: Bundle, *, provider: 'Provider', origin: object,
                         max_new_attempts: int | None, should_stop: Callable[[], bool],
                         tracing: 'ResearchTracing | None') -> dict:
    from .execution import Execution
    from .retained_review import execute_retained_conditions, retained_review_verification

    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or not plan.is_completeness or not isinstance(origin, CompletenessOrigin)
            or plan.retained_completeness_lineage != origin.lineage):
        raise ValueError('Completeness requires a verified frozen Reflector origin')

    def review(slot: ObservationSlot, execution: Execution) -> ResearchResult:
        attempt = None
        if slot.completeness_attempt_id is not None:
            request = completeness_request(origin.packets[slot.sample_id], plan.settings, origin.lineage.mode)
            attempt = execution.observe(slot.completeness_attempt_id, request)
        selection_id = slot.completeness_selection_attempt_id
        selection = bundle.attempt(selection_id) if selection_id is not None else None
        started = perf_counter()
        result, follow_up = _evaluate_completeness_slot(plan, origin, slot, attempt, selection)
        if follow_up is not None:
            if selection_id is None:
                raise ValueError('Completeness selection has no frozen model slot')
            selection = execution.observe(selection_id, follow_up)
            started = perf_counter()
            result, _ = _evaluate_completeness_slot(plan, origin, slot, attempt, selection)
        assert result is not None
        if result.sourced_extraction is not None:
            result.graph_seconds = result.downstream_seconds = perf_counter() - started
        return result

    return execute_retained_conditions(bundle, plan, provider=provider, max_new_attempts=max_new_attempts,
        should_stop=should_stop, verify=retained_review_verification(bundle), review=review)


def build_completeness_result(plan: RunPlan, origin: CompletenessOrigin, slot: ObservationSlot,
                              attempt: Mapping[str, Any] | None,
                              selection: Mapping[str, Any] | None = None) -> ResearchResult | None:
    result, _ = _evaluate_completeness_slot(plan, origin, slot, attempt, selection)
    return result


def _evaluate_completeness_slot(plan: RunPlan, origin: CompletenessOrigin, slot: ObservationSlot,
                                attempt: Mapping[str, Any] | None, selection: Mapping[str, Any] | None
                                ) -> tuple[ResearchResult | None, ModelRequest | None]:
    packet, parent = origin.packets.get(slot.sample_id), origin.parents[slot.sample_id]
    attempt_id = slot.completeness_attempt_id
    if ((packet is None) != (attempt_id is None) or (attempt_id is None and attempt is not None)
            or (slot.completeness_selection_attempt_id is None and selection is not None)):
        raise ValueError('Completeness attempt does not match eligibility')
    if packet is not None and attempt is None:
        if selection is not None:
            raise ValueError('Completeness selection has no planning receipt')
        return None, None
    decisions = parent.reflection.decisions if parent.reflection else None
    audit = CompletenessAudit(parent_run_id=origin.lineage.run_id, status='not_selected', attempt_id=attempt_id,
                              unresolved=[decision for decision in decisions or [] if decision.status == 'unresolved'])
    result = ResearchResult(sample_id=slot.sample_id, case_id=slot.case_id, cohort='fresh',
        configuration=slot.configuration, repetition=slot.repetition, attempt_id=attempt_id,
        status=parent.status, stage=parent.stage, error_type=parent.error_type,
        graph=parent.graph, state=parent.state, sourced_extraction=parent.sourced_extraction, completeness=audit)
    if parent.state is None:
        audit.status = 'inherited_unavailable'
    elif not parent.state.relationships:
        audit.status = 'empty_graph'
    elif packet is not None and attempt is not None:
        follow_up = _apply_attempt(result, audit, plan, origin.lineage, slot, packet, attempt, selection)
        if follow_up is not None:
            return None, follow_up
    return result, None


def _check_receipt(attempt: Mapping[str, Any], identity: str | None, request: ModelRequest) -> str:
    if attempt.get('attempt_id') != identity or attempt.get('request') != request.model_dump(mode='json'):
        raise ValueError('Retained completeness receipt differs from the frozen request')
    return value_digest(dict(attempt))


def parse_completeness_response(attempt: Mapping[str, Any]) -> ModelResponse:
    if attempt['status'] in ('uncertain', 'provider_error'):
        raise ValueError(attempt.get('error_type') or attempt['status'])
    if attempt['status'] != 'completed':
        raise ValueError('Unknown completeness receipt status')
    model = ModelResponse.model_validate(attempt['response'])
    if ((model.usage.input_tokens or 0) > COMPLETENESS_INPUT_LIMIT
            or (model.usage.output_tokens or 0) > COMPLETENESS_OUTPUT_LIMIT):
        raise ValueError('Provider usage exceeded the frozen completeness envelope')
    return model


def search_completeness(packet: CompletenessPacket, planned: CompletenessSearchResponse, *,
                        retrieval: RetrievalTool | RecordedRetrieval = LITERAL_SOURCE_TOOL) -> list[RecoverySearchRecord]:
    """Project admitted search intents onto the versioned retrieval tool."""
    return build_completeness_selection(planned, packet.sources, {edge.id for edge in packet.relationships},
                                        search=retrieval.search)


def selection_after_planning(packet: CompletenessPacket, settings: ModelSettings, model: ModelResponse, *,
                             version: int) -> ModelRequest | None:
    planned = CompletenessSearchResponse.model_validate(model.payload)
    searches = search_completeness(packet, planned)
    return completeness_selection_request(packet, settings, planned, searches, version=version)


def completeness_selection_request(packet: CompletenessPacket, settings: ModelSettings,
                                   planned: CompletenessSearchResponse, searches: list[RecoverySearchRecord],
                                   *, version: int) -> ModelRequest | None:
    if not any(record.passages for record in searches):
        return None
    request = ModelRequest(stage='completeness_selection', source='', settings=settings,
        completeness_selection_version=version,
        completeness_selection=CompletenessSelection(
            plan=completeness_search_packet(packet), queries=planned.searches, searches=searches))
    if json_request_envelope(request) > COMPLETENESS_INPUT_LIMIT:
        raise ValueError('Selection exceeds the frozen input envelope')
    return request


def _record_usage(result: ResearchResult, audit: CompletenessAudit, pricing: Pricing | None,
                  attempt: Mapping[str, Any]) -> None:
    seconds = attempt.get('provider_seconds')
    if seconds is not None:
        result.provider_seconds = (result.provider_seconds or 0) + seconds
    if attempt['status'] != 'completed':
        return
    model = ModelResponse.model_validate(attempt['response'])
    audit.returned_model = model.returned_model
    current = result.usage.model_dump() if result.usage else {}
    result.usage = TokenUsage.model_validate({
        field: ((current.get(field) or 0) + usage if usage is not None else current.get(field))
        for field, usage in model.usage.model_dump().items()
    })
    cost = estimate_cost(model.usage, pricing)
    if cost is not None:
        result.incremental_cost = (result.incremental_cost or 0) + cost


def _apply_attempt(result: ResearchResult, audit: CompletenessAudit, plan: RunPlan,
                   lineage: RetainedCompletenessLineage, slot: ObservationSlot, packet: CompletenessPacket,
                   attempt: Mapping[str, Any], selection: Mapping[str, Any] | None) -> ModelRequest | None:
    assert result.state is not None and result.sourced_extraction is not None
    request = completeness_request(packet, plan.settings, lineage.mode)
    frozen = lineage.conditions[slot.sample_id.removesuffix('_fresh_01')]
    audit.request_sha256 = completeness_request_digest(request)
    if audit.request_sha256 != frozen.request_digest:
        raise ValueError('Retained completeness request differs from the frozen lineage')
    audit.receipt_sha256 = _check_receipt(attempt, audit.attempt_id, request)
    progress = review_completeness(result, packet, plan.settings, attempt, selection,
        design_version=plan.benchmark_design().label.version, pricing=plan.pricing, mode=lineage.mode,
        selection_id=slot.completeness_selection_attempt_id,
        search=lambda planned: search_completeness(packet, planned))
    if progress.request is not None:
        return progress.request
    if progress.indices is not None:
        publish_completeness_additions(result, audit, packet, CompletenessResponse(additions=audit.proposed),
                                       list(progress.indices))
    return None


@dataclass(frozen=True)
class CompletenessProgress:
    request: ModelRequest | None = None
    needs_search: bool = False
    indices: tuple[int, ...] | None = None


def review_completeness(result: ResearchResult, packet: CompletenessPacket, settings: ModelSettings,
                        attempt: Mapping[str, Any], selection: Mapping[str, Any] | None, *,
                        design_version: int, selection_id: str | None, pricing: Pricing | None,
                        mode: Literal['search', 'full_context'], searches: list[RecoverySearchRecord] | None = None,
                        search: Callable[[CompletenessSearchResponse], list[RecoverySearchRecord]] | None = None,
                        search_error: str | None = None) -> CompletenessProgress:
    """Advance planning, selection and validation using retained inputs and attempt outcomes."""
    audit = result.completeness
    assert audit is not None
    audit.eligible_relationship_ids = [row.id for row in packet.relationships]
    audit.status = 'fallback'
    follow_up = None
    try:
        _record_usage(result, audit, pricing, attempt)
        model = parse_completeness_response(attempt)
        if mode == 'search':
            planned = CompletenessSearchResponse.model_validate(model.payload)
            audit.search_plan = planned.searches
            if search_error is not None:
                raise ValueError(search_error)
            if searches is None and search is not None:
                searches = search(planned)
            if searches is None and planned.searches:
                return CompletenessProgress(needs_search=True)
            audit.searches = searches or []
            follow_up = completeness_selection_request(packet, settings, planned, audit.searches,
                version=completeness_selector_version(design_version))
    except ValidationError:
        audit.failure_detail = 'Invalid structured provider response'
    except ValueError as error:
        audit.failure_detail = str(error)

    if selection is not None:
        if follow_up is None:
            raise ValueError('Unexpected completeness selection receipt')
        audit.selection_request_sha256 = completeness_request_digest(follow_up)
        audit.selection_receipt_sha256 = _check_receipt(selection, selection_id, follow_up)
    elif follow_up is not None:
        return CompletenessProgress(request=follow_up)
    if audit.failure_detail is not None:
        return CompletenessProgress()
    if selection is None and mode == 'search':
        audit.status = 'completed'
        return CompletenessProgress()

    try:
        if selection is not None:
            _record_usage(result, audit, pricing, selection)
            model = parse_completeness_response(selection)
        response = CompletenessResponse.model_validate(model.payload)
        audit.proposed = response.additions
        if design_version < 3 and mode == 'search':
            require_searched_quotes(response, audit.searches)
    except ValidationError:
        audit.failure_detail = 'Invalid structured provider response'
        return CompletenessProgress()
    except ValueError as error:
        audit.failure_detail = str(error)
        return CompletenessProgress()

    indices = list(range(len(response.additions)))
    if design_version >= 3:
        indices, audit.rejections = review_completeness_proposals(
            packet, response, audit.searches if mode == 'search' else None)
        if not indices and audit.rejections:
            audit.failure_detail = 'All Evidence proposals failed independent validation.'
            return CompletenessProgress()
    return CompletenessProgress(indices=tuple(indices))


def publish_completeness_additions(result: ResearchResult, audit: CompletenessAudit, packet: CompletenessPacket,
                                   response: CompletenessResponse, indices: list[int]) -> None:
    assert result.state is not None and result.sourced_extraction is not None
    try:
        admitted = CompletenessResponse(additions=[response.additions[index] for index in indices])
        enriched = enrich_evidence(result.state, result.sourced_extraction, packet, admitted)
        graph = reconstruct_graph(enriched.state)
    except ValueError as error:
        audit.failure_detail = str(error)
    except Exception as error:
        # Construction is optional; retain the already verified parent on unexpected errors as well.
        audit.failure_detail = f'Additive graph construction failed ({type(error).__name__})'
    else:
        result.state, result.graph, result.sourced_extraction = enriched.state, graph, enriched.candidates
        audit.published_indices = [indices[index] for index in enriched.added]
        audit.duplicate_indices = [indices[index] for index in enriched.duplicates]
        audit.status = 'completed'
