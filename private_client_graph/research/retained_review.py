"""Execution and recovery for one review attempt per retained Condition."""
from collections.abc import Callable
from time import perf_counter
from uuid import uuid4

from .artifacts import BudgetExceeded, Bundle, utc_now, write_json_once
from .benchmark_v4_run import evaluate_retained_run
from .live_accounting import recover_reservations
from .provider import ModelRequest
from .results import ResearchResult
from .run_plan import ObservationSlot, RunPlan
from .runner import Provider, _checkpoint, _observe


def execute_retained_review(bundle: Bundle, *, provider: Provider, max_new_attempts: int | None,
                            should_stop: Callable[[], bool], validate_packets: Callable[[], None],
                            request_for: Callable[[str], ModelRequest],
                            build_result: Callable[[ObservationSlot, dict | None], ResearchResult | None],
                            conditional_request: Callable[[ObservationSlot, dict], tuple[str, ModelRequest] | None]
                            | None = None) -> dict:
    from .benchmark_v4 import configured_custody, load_workload

    plan = bundle.plan
    assert isinstance(plan, RunPlan)
    custody = configured_custody()
    if custody is None:
        raise ValueError('Benchmark v4 private custody is unavailable')
    stop_reason = 'matrix_complete'
    with bundle.execution_lock():
        recover_reservations(bundle)
        initial_count = bundle.attempt_count
        validate_packets()
        # Validate existing reservations, sealed receipts and derived results before new spending.
        evaluate_retained_run(bundle, load_workload(custody), attempts=bundle.attempts())
        try:
            for slot in plan.planned_slots:
                _checkpoint(should_stop)
                if bundle.has_result(slot.observation_id):
                    continue
                attempt_id = slot.reflection_attempt_id or slot.reconciliation_attempt_id or slot.completeness_attempt_id
                attempt = None
                if attempt_id is not None:
                    _observe(bundle, attempt_id, request_for(slot.sample_id), provider,
                             initial_count, max_new_attempts, should_stop)
                    attempt = bundle.attempt(attempt_id)
                if conditional_request is not None and attempt is not None:
                    follow_up = conditional_request(slot, attempt)
                    if follow_up is not None:
                        _observe(bundle, *follow_up, provider, initial_count, max_new_attempts, should_stop)
                started = perf_counter()
                result = build_result(slot, attempt)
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
