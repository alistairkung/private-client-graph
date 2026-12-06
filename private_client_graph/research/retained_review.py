"""Compose retained Condition reviews with the existing Run format."""
from collections.abc import Callable

from .artifacts import BudgetExceeded, Bundle
from .benchmark_v4_run import evaluate_retained_run
from .execution import Execution, Provider, run_execution
from .live_accounting import retained_run_attempts, verify_retained_attempt
from .results import ResearchResult
from .run_plan import ObservationSlot, RunPlan

UNAVAILABLE_REFLECTOR_STOP = 'The precommitted Reflector stopping rule ended dispatch after an unavailable Condition'


def execute_retained_conditions(bundle: Bundle, plan: RunPlan, *, provider: Provider,
                                max_new_attempts: int | None, should_stop: Callable[[], bool],
                                verify: Callable[[], object],
                                review: Callable[[ObservationSlot, Execution], ResearchResult]) -> dict:
    def perform(execution: Execution) -> None:
        unavailable = ({row['sample_id'] for row in bundle.results() if row['state'] is None}
                       if plan.stop_on_unavailable else set())
        for slot in plan.planned_slots:
            execution.checkpoint()
            if not bundle.has_result(slot.observation_id):
                result = review(slot, execution)
                bundle.save_result(slot.observation_id, result.model_dump(mode='json'))
                if plan.stop_on_unavailable and result.state is None:
                    unavailable.add(slot.sample_id)
            if slot.sample_id in unavailable:
                raise BudgetExceeded(UNAVAILABLE_REFLECTOR_STOP)

    return run_execution(bundle, provider=provider, max_new_attempts=max_new_attempts, should_stop=should_stop,
                         perform=perform, verify=verify)


def retained_review_verification(
    bundle: Bundle, validate_packets: Callable[[], None] = lambda: None, *,
    build_result: Callable[[ObservationSlot, dict | None], ResearchResult | None] | None = None,
) -> Callable[[], None]:
    if isinstance(bundle.plan, RunPlan) and bundle.plan.benchmark_v5_sha256:
        if build_result is None:
            raise ValueError('Snapshot review requires the frozen result projection')

        def verify_snapshot() -> None:
            validate_packets()
            verify_retained_review(bundle, build_result)

        return verify_snapshot

    from .benchmark_v4 import configured_custody, load_workload

    custody = configured_custody()
    if custody is None:
        raise ValueError('Benchmark v4 private custody is unavailable')

    def verify() -> None:
        validate_packets()
        evaluate_retained_run(bundle, load_workload(custody), attempts=bundle.attempts(), execution_locked=True)

    return verify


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
    stopped = False
    for slot in plan.planned_slots:
        attempt_id = slot.reflection_attempt_id or slot.reconciliation_attempt_id
        attempt = by_id.pop(attempt_id, None) if attempt_id else None
        if attempt is not None:
            assert attempt_id is not None
            verify_retained_attempt(bundle, attempt_id, attempt, invocations)
        expected = build_result(slot, attempt)
        result = published.pop(slot.sample_id, None)
        if stopped and (attempt is not None or result is not None):
            raise ValueError('A retained Reflector Condition follows the frozen unavailability stop')
        if plan.stop_on_unavailable and expected is not None and expected.state is None:
            stopped = True
        if result is not None:
            timing = {'graph_seconds', 'downstream_seconds'}
            if (not bundle.has_result(slot.observation_id) or expected is None
                    or expected.model_dump(exclude=timing) != result.model_dump(exclude=timing)):
                raise ValueError('Retained review publication differs from its sealed attempt')
            verified[slot.sample_id] = result
    if by_id or published:
        raise ValueError('Retained review artifacts are outside its frozen matrix')
    return verified
