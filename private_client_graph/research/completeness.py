"""Freeze scoped completeness requests and replay atomic enrichment outcomes."""
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from benchmark_v3.evaluation_protocol import UnavailablePrediction
from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.extraction.evidence_completeness import (
    COMPLETENESS_INPUT_LIMIT, COMPLETENESS_OUTPUT_LIMIT, CompletenessPacket, CompletenessResponse,
    build_completeness_packet, enrich_evidence,
)

from .artifacts import Bundle
from .benchmark_v4_discovery_origin import ReflectionOrigin
from .live_accounting import plan_digest, retained_run_attempts
from .metrics import estimate_cost
from .plan import Pricing
from .provider import ModelRequest, ModelResponse, ModelSettings, request_messages
from .retained_inputs import RetainedCompletenessCondition, RetainedCompletenessLineage, input_digests, value_digest
from .results import CompletenessAudit, ResearchResult
from .run_plan import ObservationSlot, RunPlan

if TYPE_CHECKING:
    from .benchmark_v4 import BenchmarkWorkload
    from .runner import Provider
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
                             settings: ModelSettings, selected: tuple[str, ...] | None = None) -> CompletenessOrigin:
    from .benchmark_v4_run import evaluate_retained_run, graph_stage_complete

    if not re.fullmatch(r'[a-f0-9]{32}', run):
        raise ValueError('Invalid retained Reflector Run identity')
    directory = root / run
    if directory.is_symlink() or any(item.is_symlink() for item in directory.rglob('*')):
        raise ValueError('A retained Reflector Run cannot contain symlinks')
    bundle = Bundle.open(directory)
    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or not plan.is_reflection or plan.benchmark_design().label.version != 2
            or plan.experiment_id != experiment or plan.run_id != run or plan.execution_mode != 'live'
            or not graph_stage_complete(bundle)):
        raise ValueError('Completeness requires a published Exact-Edge v2 Reflector Run in this Experiment')
    attempts, problems = retained_run_attempts(bundle)
    if problems:
        raise ValueError('Reflector receipt authority could not be verified')
    verified = evaluate_retained_run(bundle, workload, attempts=attempts)
    if (not isinstance(verified.origin, ReflectionOrigin) or verified.evaluation.summary.state != 'complete'
            or len(verified.results) != len(plan.planned_slots)):
        raise ValueError('Completeness requires all frozen Reflector outcomes')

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
                request = completeness_request(packet, settings)
                if completeness_envelope(request) > COMPLETENESS_INPUT_LIMIT:
                    raise ValueError(f'Completeness input exceeds its frozen envelope for {template.sample_id}')
                packets[slot.sample_id] = packet
                request_digest = completeness_request_digest(request)
        commitments[template.sample_id] = RetainedCompletenessCondition(
            source_digest=input_digests(template)['source_digest'], parent_graph_digest=graph_digest,
            parent_result_digest=value_digest(result.model_dump(mode='json')), request_digest=request_digest)
    if selected is not None and selected != tuple(key for key, value in commitments.items() if value.request_digest):
        raise ValueError('Completeness panel must select distinct eligible Conditions in roster order')
    lineage = RetainedCompletenessLineage(experiment_id=experiment, run_id=run, plan_digest=plan_digest(bundle),
        discovery_run_id=verified.origin.lineage.run_id, selected_inputs=selected, conditions=commitments)
    return CompletenessOrigin(lineage, parents, packets, unavailable, verified.origin, attempts, plan.pricing)


def verify_completeness_origin(bundle: Bundle, workload: 'BenchmarkWorkload') -> CompletenessOrigin:
    plan = bundle.plan
    assert isinstance(plan, RunPlan) and plan.retained_completeness_lineage is not None
    frozen = plan.retained_completeness_lineage
    origin = load_completeness_origin(bundle.path.parent, frozen.experiment_id, frozen.run_id, workload,
                                      plan.settings, frozen.selected_inputs)
    if origin.lineage != frozen:
        raise ValueError('Retained Reflector graph, Sources or requests differ from the frozen lineage')
    return origin


def completeness_request(packet: CompletenessPacket, settings: ModelSettings) -> ModelRequest:
    return ModelRequest(stage='completeness', source='', settings=settings, completeness=packet)


def completeness_request_digest(request: ModelRequest) -> str:
    return value_digest({'request': request.model_dump(mode='json'), 'messages': request_messages(request)})


def completeness_envelope(request: ModelRequest) -> int:
    return sum(len(content.encode()) for _, content in request_messages(request)) + 512


def execute_completeness(bundle: Bundle, *, provider: 'Provider', origin: object,
                         max_new_attempts: int | None, should_stop: Callable[[], bool],
                         tracing: 'ResearchTracing | None') -> dict:
    from .retained_review import execute_retained_review

    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or not plan.is_completeness or not isinstance(origin, CompletenessOrigin)
            or plan.retained_completeness_lineage != origin.lineage):
        raise ValueError('Completeness requires a verified frozen Reflector origin')
    return execute_retained_review(bundle, provider=provider, max_new_attempts=max_new_attempts,
        should_stop=should_stop, validate_packets=lambda: None,
        request_for=lambda sample_id: completeness_request(origin.packets[sample_id], plan.settings),
        build_result=lambda slot, attempt: build_completeness_result(plan, origin, slot, attempt))


def build_completeness_result(plan: RunPlan, origin: CompletenessOrigin, slot: ObservationSlot,
                              attempt: Mapping[str, Any] | None) -> ResearchResult | None:
    packet, parent = origin.packets.get(slot.sample_id), origin.parents[slot.sample_id]
    attempt_id = slot.completeness_attempt_id
    if (packet is None) != (attempt_id is None) or (attempt_id is None and attempt is not None):
        raise ValueError('Completeness attempt does not match eligibility')
    if packet is not None and attempt is None:
        return None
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
        _apply_attempt(result, audit, plan, packet, attempt)
    return result


def _apply_attempt(result: ResearchResult, audit: CompletenessAudit, plan: RunPlan,
                   packet: CompletenessPacket, attempt: Mapping[str, Any]) -> None:
    assert result.state is not None and result.sourced_extraction is not None
    request = completeness_request(packet, plan.settings)
    assert plan.retained_completeness_lineage is not None
    frozen = plan.retained_completeness_lineage.conditions[result.sample_id.removesuffix('_fresh_01')]
    audit.request_sha256 = completeness_request_digest(request)
    if (audit.request_sha256 != frozen.request_digest or attempt.get('attempt_id') != audit.attempt_id
            or attempt.get('request') != request.model_dump(mode='json')):
        raise ValueError('Retained completeness receipt differs from the frozen request')
    audit.eligible_relationship_ids = [item.id for item in packet.relationships]
    audit.receipt_sha256 = value_digest(dict(attempt))
    audit.status = 'fallback'
    result.provider_seconds = attempt.get('provider_seconds')
    if attempt['status'] in ('uncertain', 'provider_error'):
        audit.failure_detail = attempt.get('error_type') or attempt['status']
        return
    if attempt['status'] != 'completed':
        raise ValueError('Unknown completeness receipt status')
    try:
        model = ModelResponse.model_validate(attempt['response'])
        result.usage, result.incremental_cost = model.usage, estimate_cost(model.usage, plan.pricing)
        audit.returned_model = model.returned_model
        if ((model.usage.input_tokens or 0) > COMPLETENESS_INPUT_LIMIT
                or (model.usage.output_tokens or 0) > COMPLETENESS_OUTPUT_LIMIT):
            raise ValueError('Provider usage exceeded the frozen completeness envelope')
        response = CompletenessResponse.model_validate(model.payload)
        audit.proposed = response.additions
    except ValidationError:
        audit.failure_detail = 'Invalid completeness response'
        return
    except ValueError as error:
        audit.failure_detail = str(error)
        return
    try:
        enriched = enrich_evidence(result.state, result.sourced_extraction, packet, response)
        graph = reconstruct_graph(enriched.state)
    except ValueError as error:
        audit.failure_detail = str(error)
        return
    result.graph, result.state, result.sourced_extraction = graph, enriched.state, enriched.candidates
    audit.published_indices, audit.duplicate_indices = enriched.added, enriched.duplicates
    audit.status = 'completed'
