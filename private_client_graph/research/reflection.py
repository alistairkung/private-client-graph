"""Run one retained-parent reflection stage under the existing task ledger."""
from collections.abc import Callable
from time import perf_counter
from uuid import uuid4

from . import tracing as trace
from .artifacts import BudgetExceeded, Bundle, utc_now, write_json_once
from .benchmark_v4_discovery_origin import ReflectionOrigin
from .benchmark_v4_run import evaluate_retained_run
from .live_accounting import recover_reservations
from .reflection_replay import build_reflection_result, reflection_request, require_reflection_envelopes
from .run_plan import RunPlan
from .runner import Provider, _checkpoint, _observe


def execute_reflection(bundle: Bundle, *, provider: Provider, origin: ReflectionOrigin | None,
                       max_new_attempts: int | None, should_stop: Callable[[], bool],
                       tracing: trace.ResearchTracing | None) -> dict:
    from .benchmark_v4 import configured_custody, load_workload

    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not plan.is_reflection or not isinstance(origin, ReflectionOrigin):
        raise ValueError('Reflection requires a frozen published-graph origin')
    custody = configured_custody()
    if custody is None:
        raise ValueError('Benchmark v4 private custody is unavailable')
    stop_reason = 'matrix_complete'
    with bundle.execution_lock():
        recover_reservations(bundle)
        initial_count = bundle.attempt_count
        require_reflection_envelopes(origin.packets.values(), plan.settings)
        evaluate_retained_run(bundle, load_workload(custody), attempts=bundle.attempts())
        try:
            for slot in plan.planned_slots:
                _checkpoint(should_stop)
                if bundle.has_result(slot.observation_id):
                    continue
                attempt_id = slot.reflection_attempt_id
                if attempt_id is not None:
                    request = reflection_request(origin.packets[slot.sample_id], plan.settings)
                    _observe(bundle, attempt_id, request, provider, initial_count, max_new_attempts, should_stop)
                started = perf_counter()
                result = build_reflection_result(plan, origin, slot, bundle.attempt(attempt_id) if attempt_id else None)
                assert result is not None
                if result.state is not None:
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
