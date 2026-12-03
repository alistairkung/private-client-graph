"""Compose reconciliation over a verified Discovery worker context."""
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from time import perf_counter

from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket
from private_client_graph.models.source import Source

from . import tracing as trace
from .agent_designs import HYBRID_RECONCILIATION, REASONED_RECONCILIATION
from .artifacts import Bundle
from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .execution import Execution, Provider
from .provider import ModelRequest, ModelSettings, request_messages
from .reconciliation_replay import build_reconciliation_result, reconciliation_input_envelope, reconciliation_request
from .results import ResearchResult
from .retained_review import execute_retained_conditions, retained_review_verification
from .run_plan import ObservationSlot, RunPlan


@dataclass(frozen=True)
class ReconciliationContextStrategy:
    version: str
    select_sources: Callable[[ReconciliationPacket], list[Source]]


FULL_SOURCE_CONTEXT = ReconciliationContextStrategy('full-source-v1', lambda packet: packet.sources)


@dataclass(frozen=True)
class PreparedReconciliation:
    context_version: str
    request: ModelRequest
    authoritative_sources: tuple[Source, ...]


@dataclass(frozen=True)
class ReconciliationBehaviour:
    design_id: str
    request: Callable[[ReconciliationPacket, ModelSettings], ModelRequest]

    def prepare(self, packet: ReconciliationPacket, settings: ModelSettings, *,
                context: ReconciliationContextStrategy = FULL_SOURCE_CONTEXT) -> PreparedReconciliation:
        selected = context.select_sources(packet.model_copy(deep=True))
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
    if plan.is_hybrid_reconciliation and plan.agent_design != plan.benchmark_design().commit():
        raise ValueError('Live Hybrid execution requires the current prompt commitment')
    if context is not FULL_SOURCE_CONTEXT:
        raise ValueError('Reconciliation context differs from the frozen full-Source strategy')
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

    verify = retained_review_verification(bundle, lambda: trusted.require_envelopes(origin.packets.values()))
    return execute_retained_conditions(bundle, plan, provider=provider, max_new_attempts=max_new_attempts,
                                       should_stop=should_stop, review=review, verify=verify)
