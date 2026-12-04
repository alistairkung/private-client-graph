"""Compose reconciliation over a verified Discovery worker context."""
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from time import perf_counter
from typing import TYPE_CHECKING

from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket
from private_client_graph.extraction.retrieved_reconciliation import RetrievedDocumentaryContext
from private_client_graph.models.source import Source

from . import tracing as trace
from .agent_designs import HYBRID_RECONCILIATION, REASONED_RECONCILIATION, RETRIEVED_HYBRID_RECONCILIATION
from .artifacts import Bundle
from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .execution import Execution, Provider
from .provider import ModelRequest, ModelSettings, request_messages
from .reconciliation_replay import build_reconciliation_result, reconciliation_input_envelope, reconciliation_request
from .results import ResearchResult
from .retained_review import execute_retained_conditions, retained_review_verification
from .run_plan import ObservationSlot, RunPlan


if TYPE_CHECKING:
    from .retrieved_context_strategy import ContextTimings


@dataclass(frozen=True)
class ReconciliationContextStrategy:
    version: str
    select_sources: Callable[[ReconciliationPacket], list[Source] | RetrievedDocumentaryContext]


FULL_SOURCE_CONTEXT = ReconciliationContextStrategy('full-source-v1', lambda packet: packet.sources)


@dataclass(frozen=True)
class PreparedReconciliation:
    context_version: str
    request: ModelRequest
    authoritative_sources: tuple[Source, ...]
    retrieval_timings: 'ContextTimings | None' = None


@dataclass(frozen=True)
class ReconciliationBehaviour:
    design_id: str
    request: Callable[[ReconciliationPacket, ModelSettings], ModelRequest]

    def prepare(self, packet: ReconciliationPacket, settings: ModelSettings, *,
                context: ReconciliationContextStrategy = FULL_SOURCE_CONTEXT) -> PreparedReconciliation:
        selected = context.select_sources(packet.model_copy(deep=True))
        retrieved = self.design_id == RETRIEVED_HYBRID_RECONCILIATION
        if retrieved != isinstance(selected, RetrievedDocumentaryContext):
            raise ValueError('Reconciliation behaviour and context projection differ')
        if isinstance(selected, RetrievedDocumentaryContext):
            from .reconciliation_context import verify_selected_context
            from .retrieved_context_strategy import retrieved_request

            verify_selected_context(selected, packet.sources)
            return PreparedReconciliation(context.version,
                retrieved_request(packet.model_copy(deep=True), selected, settings.model_copy(deep=True)),
                tuple(source.model_copy(deep=True) for source in packet.sources))
        by_id = {source.id: source for source in packet.sources}
        if (len({source.id for source in selected}) != len(selected)
                or any(by_id.get(source.id) != source for source in selected)):
            raise ValueError('Reconciliation context must use exact Sources from the verified parent packet')
        projected = packet.model_copy(deep=True)
        projected.sources = [source.model_copy(deep=True) for source in selected]
        return PreparedReconciliation(context.version, self.request(projected, settings.model_copy(deep=True)),
                                      tuple(source.model_copy(deep=True) for source in packet.sources))

    def require_envelopes(self, packets: Iterable[ReconciliationPacket]) -> None:
        for packet in packets:
            envelope = reconciliation_input_envelope(self.prepare(packet, ModelSettings()).request)
            if envelope + AGENT_OUTPUT_LIMIT > min(1_000_000, AGENT_INPUT_LIMIT):
                raise ValueError('A frozen reconciliation packet exceeds its context envelope')


REASONED = ReconciliationBehaviour(REASONED_RECONCILIATION, reconciliation_request)
HYBRID = ReconciliationBehaviour(HYBRID_RECONCILIATION, partial(reconciliation_request, hybrid=True))
RETRIEVED_HYBRID = ReconciliationBehaviour(RETRIEVED_HYBRID_RECONCILIATION, HYBRID.request)


def require_packet_envelopes(packets: Iterable[ReconciliationPacket], *, hybrid: bool = False) -> None:
    (HYBRID if hybrid else REASONED).require_envelopes(packets)


def execute_retained_reconciliation(bundle: Bundle, *, hybrid: bool, provider: Provider, origin: DiscoveryOrigin,
                                   max_new_attempts: int | None, should_stop: Callable[[], bool],
                                   tracing: trace.ResearchTracing | None) -> dict:
    return execute_reconciliation(bundle, behaviour=HYBRID if hybrid else REASONED, provider=provider,
        origin=origin, max_new_attempts=max_new_attempts, should_stop=should_stop, tracing=tracing)


def execute_reconciliation(bundle: Bundle, *, behaviour: ReconciliationBehaviour, provider: Provider,
                           origin: DiscoveryOrigin, max_new_attempts: int | None,
                           should_stop: Callable[[], bool], tracing: trace.ResearchTracing | None,
                           context: ReconciliationContextStrategy = FULL_SOURCE_CONTEXT) -> dict:
    plan = bundle.plan
    assert isinstance(plan, RunPlan) and isinstance(origin, DiscoveryOrigin)
    if not plan.is_reconciliation or plan.benchmark_design().label.id != behaviour.design_id:
        raise ValueError('Reconciliation entry point does not match the frozen Agent Design')
    if plan.uses_final_supported_response and plan.agent_design != plan.benchmark_design().commit():
        raise ValueError('Live Hybrid execution requires the current prompt commitment')
    if context is not FULL_SOURCE_CONTEXT:
        raise ValueError('Reconciliation context differs from the frozen full-Source strategy')
    if plan.retrieval is not None:
        if behaviour is not RETRIEVED_HYBRID:
            raise ValueError('Retrieved reconciliation must use the registered Hybrid behaviour')
        retrieved_review = _retrieved_review(bundle, plan, origin)
        verify = retained_review_verification(bundle)
        return execute_retained_conditions(bundle, plan, provider=provider, max_new_attempts=max_new_attempts,
                                           should_stop=should_stop, review=retrieved_review, verify=verify)
    trusted = HYBRID if plan.is_hybrid_reconciliation else REASONED

    def review(slot: ObservationSlot, execution: Execution) -> ResearchResult:
        attempt = None
        if slot.reconciliation_attempt_id is not None:
            packet = origin.packets[slot.sample_id]
            expected = trusted.prepare(packet, plan.settings).request
            request = behaviour.prepare(packet.model_copy(deep=True), plan.settings.model_copy(deep=True),
                                        context=context).request
            if (request.model_dump(mode='json') != expected.model_dump(mode='json')
                    or request_messages(request) != request_messages(expected)):
                raise ValueError('Model request differs from the frozen reconciliation request')
            attempt = execution.observe(slot.reconciliation_attempt_id, expected)
        started = perf_counter()
        result = build_reconciliation_result(plan, origin, slot, attempt)
        assert result is not None
        if result.sourced_extraction is not None:
            result.graph_seconds = result.downstream_seconds = perf_counter() - started
        return result

    verify = retained_review_verification(bundle, lambda: trusted.require_envelopes(origin.packets.values()),
                                         build_result=lambda slot, attempt: build_reconciliation_result(
                                             plan, origin, slot, attempt))
    return execute_retained_conditions(bundle, plan, provider=provider, max_new_attempts=max_new_attempts,
                                       should_stop=should_stop, review=review, verify=verify)



def _retrieved_review(bundle: Bundle, plan: RunPlan, origin: DiscoveryOrigin
                      ) -> Callable[[ObservationSlot, Execution], ResearchResult]:
    from dataclasses import asdict

    from .artifacts import write_json_once
    from .retrieval_run import attempt_commitment, verify_treatment_attempt, verify_treatment_condition

    assert plan.retrieval is not None and plan.run_id is not None
    frozen = plan.retrieval
    run_id = plan.run_id

    def review(slot: ObservationSlot, execution: Execution) -> ResearchResult:
        condition_id = slot.sample_id.removesuffix('_fresh_01')
        packet = origin.packets.get(slot.sample_id)
        verified = verify_treatment_condition(frozen, run_id, condition_id, origin.lineage.conditions[condition_id],
                                              packet, plan.settings)
        attempt = None
        request = verified.request if verified is not None else None
        if slot.reconciliation_attempt_id is not None:
            assert packet is not None and verified is not None and request is not None
            assert request.retrieved_reconciliation is not None
            context = request.retrieved_reconciliation.documentary_context
            proposed = RETRIEVED_HYBRID.prepare(packet, plan.settings,
                context=ReconciliationContextStrategy(verified.context_version, lambda _: context)).request
            if (proposed.model_dump(mode='json') != request.model_dump(mode='json')
                    or request_messages(proposed) != request_messages(request)):
                raise ValueError('Retrieved Hybrid model request differs from the frozen wire commitment')
            commitment = attempt_commitment(frozen.conditions[condition_id])
            timing = bundle.path / 'retrieval-timings' / f'{slot.sample_id}.json'
            if not timing.exists() and verified.retrieval_timings is not None:
                write_json_once(timing, asdict(verified.retrieval_timings))
            attempt = execution.observe(slot.reconciliation_attempt_id, request, commitment=commitment)
            verify_treatment_attempt(bundle, slot.reconciliation_attempt_id, attempt, request, commitment)
        started = perf_counter()
        result = build_reconciliation_result(plan, origin, slot, attempt, verified_request=request)
        assert result is not None
        if result.sourced_extraction is not None:
            result.graph_seconds = result.downstream_seconds = perf_counter() - started
        return result

    return review
