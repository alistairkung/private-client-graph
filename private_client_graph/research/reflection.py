"""Run one retained-parent reflection stage under the existing task ledger."""
from collections.abc import Callable
from time import perf_counter

from . import tracing as trace
from .agent_designs import executable_reflector_contract
from .artifacts import Bundle
from .benchmark_v4_discovery_origin import ReflectionOrigin
from .execution import Execution, Provider
from .reflection_replay import build_reflection_result, evaluate_reflection_slot, require_reflection_envelopes
from .results import ResearchResult
from .retained_review import execute_retained_conditions, retained_review_verification
from .run_plan import ObservationSlot, RunPlan


def execute_reflection(bundle: Bundle, *, provider: Provider, origin: ReflectionOrigin | None,
                       max_new_attempts: int | None, should_stop: Callable[[], bool],
                       tracing: trace.ResearchTracing | None) -> dict:
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not plan.is_reflection or not isinstance(origin, ReflectionOrigin):
        raise ValueError('Reflection requires a frozen published-graph origin')
    if not executable_reflector_contract(plan.agent_design):
        raise ValueError('Live Reflector execution requires the current contract')
    version = plan.benchmark_design().label.version

    def review(slot: ObservationSlot, execution: Execution) -> ResearchResult:
        started = perf_counter()
        result, request = evaluate_reflection_slot(plan, origin, slot, None)
        if request is not None:
            if slot.reflection_attempt_id is None:
                raise ValueError('Pruning request has no frozen model slot')
            attempt = execution.observe(slot.reflection_attempt_id, request)
            started = perf_counter()
            result, _ = evaluate_reflection_slot(plan, origin, slot, attempt)
        assert result is not None
        if result.sourced_extraction is not None:
            result.graph_seconds = result.downstream_seconds = perf_counter() - started
        return result

    verify = retained_review_verification(bundle, lambda: require_reflection_envelopes(
        origin.packets.values(), plan.settings, version=version),
        build_result=lambda slot, attempt: build_reflection_result(plan, origin, slot, attempt))
    return execute_retained_conditions(bundle, plan, provider=provider, max_new_attempts=max_new_attempts,
                                       should_stop=should_stop, review=review, verify=verify)
