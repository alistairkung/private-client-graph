"""Execute the retained-only reconciliation matrix under existing Run authority."""
from collections.abc import Callable, Iterable

from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket

from . import tracing as trace
from .artifacts import Bundle
from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .provider import ModelSettings
from .reconciliation_replay import build_reconciliation_result, reconciliation_input_envelope, reconciliation_request
from .retained_review import execute_retained_review
from .run_plan import RunPlan
from .runner import Provider


def require_packet_envelopes(packets: Iterable[ReconciliationPacket], *, hybrid: bool = False) -> None:
    for packet in packets:
        request = reconciliation_request(packet, ModelSettings(), hybrid=hybrid)
        if reconciliation_input_envelope(request) + AGENT_OUTPUT_LIMIT > min(1_000_000, AGENT_INPUT_LIMIT):
            raise ValueError('A frozen reconciliation packet exceeds its context envelope')


def execute_retained_reconciliation(bundle: Bundle, *, hybrid: bool, provider: Provider, origin: DiscoveryOrigin,
                                   max_new_attempts: int | None, should_stop: Callable[[], bool],
                                   tracing: trace.ResearchTracing | None) -> dict:
    plan = bundle.plan
    assert isinstance(plan, RunPlan) and isinstance(origin, DiscoveryOrigin)
    if not plan.is_reconciliation or plan.is_hybrid_reconciliation != hybrid:
        raise ValueError('Reconciliation entry point does not match the frozen Agent Design')
    if hybrid and plan.agent_design != plan.benchmark_design().commit():
        raise ValueError('Live Hybrid execution requires the current prompt commitment')
    return execute_retained_review(
        bundle, provider=provider, max_new_attempts=max_new_attempts, should_stop=should_stop,
        validate_packets=lambda: require_packet_envelopes(origin.packets.values(), hybrid=hybrid),
        request_for=lambda sample_id: reconciliation_request(origin.packets[sample_id], plan.settings, hybrid=hybrid),
        build_result=lambda slot, attempt: build_reconciliation_result(plan, origin, slot, attempt),
    )
