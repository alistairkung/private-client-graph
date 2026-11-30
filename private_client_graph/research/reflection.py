"""Run one retained-parent reflection stage under the existing task ledger."""
from collections.abc import Callable

from . import tracing as trace
from .agent_designs import PARALLEL_DISCOVERY_REFLECTOR, get_agent_design
from .artifacts import Bundle
from .benchmark_v4_discovery_origin import ReflectionOrigin
from .reflection_replay import build_reflection_result, reflection_request, require_reflection_envelopes
from .retained_review import execute_retained_review
from .run_plan import RunPlan
from .runner import Provider


def execute_reflection(bundle: Bundle, *, provider: Provider, origin: ReflectionOrigin | None,
                       max_new_attempts: int | None, should_stop: Callable[[], bool],
                       tracing: trace.ResearchTracing | None) -> dict:
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not plan.is_reflection or not isinstance(origin, ReflectionOrigin):
        raise ValueError('Reflection requires a frozen published-graph origin')
    design = get_agent_design(PARALLEL_DISCOVERY_REFLECTOR)
    if plan.agent_design != design.commit():
        raise ValueError('Live Reflector execution requires the current contract')
    version = design.label.version
    return execute_retained_review(
        bundle, provider=provider, max_new_attempts=max_new_attempts, should_stop=should_stop,
        validate_packets=lambda: require_reflection_envelopes(origin.packets.values(), plan.settings, version=version),
        request_for=lambda sample_id: reflection_request(origin.packets[sample_id], plan.settings, version=version),
        build_result=lambda slot, attempt: build_reflection_result(plan, origin, slot, attempt),
    )
