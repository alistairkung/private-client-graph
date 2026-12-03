"""Compose retained Condition reviews with the existing Run format."""
from collections.abc import Callable
from time import perf_counter

from .artifacts import Bundle
from .benchmark_v4_run import evaluate_retained_run
from .execution import Execution, run_execution
from .provider import ModelRequest
from .results import ResearchResult
from .run_plan import ObservationSlot, RunPlan
from .runner import Provider


def execute_retained_conditions(bundle: Bundle, plan: RunPlan, *, provider: Provider,
                                max_new_attempts: int | None, should_stop: Callable[[], bool],
                                verify: Callable[[], object],
                                review: Callable[[ObservationSlot, Execution], ResearchResult]) -> dict:
    def perform(execution: Execution) -> None:
        for slot in plan.planned_slots:
            execution.checkpoint()
            if not bundle.has_result(slot.observation_id):
                result = review(slot, execution)
                bundle.save_result(slot.observation_id, result.model_dump(mode='json'))

    return run_execution(bundle, provider=provider, max_new_attempts=max_new_attempts, should_stop=should_stop,
                         perform=perform, verify=verify)


def retained_review_verification(bundle: Bundle, validate_packets: Callable[[], None] = lambda: None
                                 ) -> Callable[[], None]:
    from .benchmark_v4 import configured_custody, load_workload

    custody = configured_custody()
    if custody is None:
        raise ValueError('Benchmark v4 private custody is unavailable')

    def verify() -> None:
        validate_packets()
        evaluate_retained_run(bundle, load_workload(custody), attempts=bundle.attempts())

    return verify


def execute_retained_review(bundle: Bundle, *, provider: Provider, max_new_attempts: int | None,
                            should_stop: Callable[[], bool], validate_packets: Callable[[], None],
                            request_for: Callable[[str], ModelRequest],
                            build_result: Callable[[ObservationSlot, dict | None], ResearchResult | None]) -> dict:
    plan = bundle.plan
    assert isinstance(plan, RunPlan)

    def review(slot: ObservationSlot, execution: Execution) -> ResearchResult:
        identity = slot.reconciliation_attempt_id
        attempt = execution.observe(identity, request_for(slot.sample_id)) if identity is not None else None
        started = perf_counter()
        result = build_result(slot, attempt)
        assert result is not None
        if result.sourced_extraction is not None:
            result.graph_seconds = result.downstream_seconds = perf_counter() - started
        return result

    return execute_retained_conditions(bundle, plan, provider=provider, max_new_attempts=max_new_attempts,
        should_stop=should_stop, review=review, verify=retained_review_verification(bundle, validate_packets))
