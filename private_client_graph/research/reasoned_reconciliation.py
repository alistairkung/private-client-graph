"""Execute the retained-only reconciliation matrix under existing Run authority."""
from collections.abc import Callable, Iterable
from time import perf_counter
from uuid import uuid4

from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket

from . import tracing as trace
from .artifacts import BudgetExceeded, Bundle, utc_now, write_json_once
from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .live_accounting import recover_reservations
from .provider import ModelSettings
from .reconciliation_replay import build_reconciliation_result, reconciliation_input_envelope, reconciliation_request
from .run_plan import RunPlan
from .runner import Provider, _checkpoint, _observe


def require_packet_envelopes(packets: Iterable[ReconciliationPacket], *, hybrid: bool = False) -> None:
    for packet in packets:
        request = reconciliation_request(packet, ModelSettings(), hybrid=hybrid)
        if reconciliation_input_envelope(request) + AGENT_OUTPUT_LIMIT > min(1_000_000, AGENT_INPUT_LIMIT):
            raise ValueError('A frozen reconciliation packet exceeds its context envelope')


def execute_retained_reconciliation(bundle: Bundle, *, hybrid: bool, provider: Provider, origin: DiscoveryOrigin,
                                   max_new_attempts: int | None, should_stop: Callable[[], bool],
                                   tracing: trace.ResearchTracing | None) -> dict:
    from .benchmark_v4 import configured_custody, load_workload
    from .benchmark_v4_run import evaluate_retained_run

    plan = bundle.plan
    assert isinstance(plan, RunPlan) and isinstance(origin, DiscoveryOrigin)
    if not plan.is_reconciliation or plan.is_hybrid_reconciliation != hybrid:
        raise ValueError('Reconciliation entry point does not match the frozen Agent Design')
    if hybrid and plan.agent_design != plan.benchmark_design().commit():
        raise ValueError('Live Hybrid execution requires the current prompt commitment')
    custody = configured_custody()
    if custody is None:
        raise ValueError('Benchmark v4 private custody is unavailable')
    stop_reason = 'matrix_complete'
    with bundle.execution_lock():
        recover_reservations(bundle)
        initial_count = bundle.attempt_count
        require_packet_envelopes(origin.packets.values(), hybrid=hybrid)
        # Validate existing reservations, sealed receipts and derived results before new spending.
        evaluate_retained_run(bundle, load_workload(custody), attempts=bundle.attempts())
        try:
            for slot in plan.planned_slots:
                _checkpoint(should_stop)
                if bundle.has_result(slot.observation_id):
                    continue
                attempt_id = slot.reconciliation_attempt_id
                if attempt_id is not None:
                    request = reconciliation_request(origin.packets[slot.sample_id], plan.settings,
                                                     hybrid=hybrid)
                    _observe(bundle, attempt_id, request, provider, initial_count, max_new_attempts, should_stop)
                started = perf_counter()
                result = build_reconciliation_result(plan, origin, slot,
                                                     bundle.attempt(attempt_id) if attempt_id else None)
                assert result is not None
                if result.sourced_extraction is not None:
                    result.graph_seconds = result.downstream_seconds = perf_counter() - started
                bundle.save_result(slot.observation_id, result.model_dump(mode='json'))
        except BudgetExceeded as error:
            stop_reason = str(error)
        session = {'finished_at': utc_now(), 'stop_reason': stop_reason,
                   'new_attempts': bundle.attempt_count - initial_count,
                   'attempts_total': bundle.attempt_count,
                   'task_attempts_total': bundle.task_attempt_count}
        write_json_once(bundle.path / 'sessions' / f'{uuid4().hex}.json', session)
    return session
