"""Execution and recovery for one review attempt per retained Condition."""
from collections.abc import Callable
from time import perf_counter
from uuid import uuid4

from .artifacts import BudgetExceeded, Bundle, utc_now, write_json_once
from .benchmark_v4_run import _verify_live_attempt, evaluate_retained_run
from .live_accounting import recover_reservations, retained_run_attempts
from .provider import ModelRequest
from .results import ResearchResult
from .run_plan import ObservationSlot, RunPlan
from .runner import Provider, _checkpoint, _observe


def execute_retained_review(bundle: Bundle, *, provider: Provider, max_new_attempts: int | None,
                            should_stop: Callable[[], bool], validate_packets: Callable[[], None],
                            request_for: Callable[[str], ModelRequest],
                            build_result: Callable[[ObservationSlot, dict | None], ResearchResult | None]) -> dict:
    from .benchmark_v4 import configured_custody, load_workload

    plan = bundle.plan
    assert isinstance(plan, RunPlan)
    stop_reason = 'matrix_complete'
    with bundle.execution_lock():
        recover_reservations(bundle)
        initial_count = bundle.attempt_count
        validate_packets()
        # Validate existing reservations, sealed receipts and derived results before new spending.
        if plan.benchmark_v5_sha256:
            verify_retained_review(bundle, build_result)
        else:
            custody = configured_custody()
            if custody is None:
                raise ValueError('Benchmark v4 private custody is unavailable')
            evaluate_retained_run(bundle, load_workload(custody), attempts=bundle.attempts())
        try:
            for slot in plan.planned_slots:
                _checkpoint(should_stop)
                if bundle.has_result(slot.observation_id):
                    continue
                attempt_id = slot.reflection_attempt_id or slot.reconciliation_attempt_id
                if attempt_id is not None:
                    _observe(bundle, attempt_id, request_for(slot.sample_id), provider,
                             initial_count, max_new_attempts, should_stop)
                started = perf_counter()
                result = build_result(slot, bundle.attempt(attempt_id) if attempt_id else None)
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


def verify_retained_review(
    bundle: Bundle, build_result: Callable[[ObservationSlot, dict | None], ResearchResult | None],
) -> dict[str, ResearchResult]:
    """Verify the native matrix while leaving unpublished responses for continuation."""
    plan = bundle.plan
    assert isinstance(plan, RunPlan)
    attempts, reasons = retained_run_attempts(bundle)
    by_id = {row['attempt_id']: row for row in attempts}
    rows = bundle.results()
    published = {row['sample_id']: ResearchResult.model_validate(row) for row in rows}
    if reasons or len(by_id) != len(attempts) or len(published) != len(rows):
        raise ValueError('Retained review attempt or result authority is incomplete')
    invocations: set[str] = set()
    verified = {}
    for slot in plan.planned_slots:
        attempt_id = slot.reflection_attempt_id or slot.reconciliation_attempt_id
        attempt = by_id.pop(attempt_id, None) if attempt_id else None
        if attempt is not None:
            assert attempt_id is not None
            _verify_live_attempt(bundle, attempt_id, attempt, invocations)
        expected = build_result(slot, attempt)
        result = published.pop(slot.sample_id, None)
        if result is not None:
            timing = {'graph_seconds', 'downstream_seconds'}
            if (not bundle.has_result(slot.observation_id) or expected is None
                    or expected.model_dump(exclude=timing) != result.model_dump(exclude=timing)):
                raise ValueError('Retained review publication differs from its sealed attempt')
            verified[slot.sample_id] = result
    if by_id or published:
        raise ValueError('Retained review artifacts are outside its frozen matrix')
    return verified
