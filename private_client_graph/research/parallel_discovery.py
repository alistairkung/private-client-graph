"""Execute one frozen Parallel Discovery worker pair per Benchmark Condition."""
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
import time
from typing import Any

from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerRole

from . import tracing as trace
from .artifacts import Bundle
from .benchmark_v4_origin import ExtractionOrigin
from .execution import Execution, run_execution
from .inputs import ResearchInput
from .parallel_discovery_replay import build_parallel_result, worker_request
from .provider import ModelRequest
from .run_plan import ObservationSlot, RunPlan
from .runner import Provider, _invoke_provider, _trace_result

def execute_parallel_discovery(bundle: Bundle, *, provider: Provider, origin: ExtractionOrigin | None,
                               max_new_attempts: int | None, should_stop: Callable[[], bool],
                               tracing: trace.ResearchTracing | None) -> dict[str, Any]:
    """Dispatch one worker pair per Condition and save one replayable observation."""
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not plan.is_parallel_discovery or origin is not None:
        raise ValueError('Parallel Discovery requires a frozen Run with original Sources')

    def perform(execution: Execution) -> None:
        verified_invocations: set[str] = set()
        for template, slot in zip(plan.inputs, plan.planned_slots, strict=True):
            execution.checkpoint()
            if bundle.has_result(slot.observation_id):
                continue
            with trace.observation(bundle, tracing, slot.observation_id,
                                   sample_id=slot.sample_id, template_id=template.sample_id):
                _observe_condition(execution, template, slot, verified_invocations)

    return run_execution(bundle, provider=provider, max_new_attempts=max_new_attempts,
                         should_stop=should_stop, perform=perform)


def _observe_condition(execution: Execution, template: ResearchInput, slot: ObservationSlot,
                       verified_invocations: set[str]) -> None:
    bundle = execution.bundle
    assert slot.worker_attempt_ids is not None
    requests = {role: worker_request(role, template, bundle.plan.settings) for role in WORKER_ROLES}
    attempts = _worker_attempts(bundle, slot.worker_attempt_ids)
    if not attempts:
        pair = {slot.worker_attempt_ids[role]: request for role, request in requests.items()}
        if execution.reserve_pair(pair):
            _dispatch_workers(bundle, pair, execution.provider)
        attempts = _worker_attempts(bundle, slot.worker_attempt_ids)

    _verify_worker_attempts(bundle, requests, attempts, verified_invocations)
    with trace.span('Deterministic Merge and Graph Construction'):
        started = time.perf_counter()
        result = build_parallel_result(template, slot, attempts, pricing=bundle.plan.pricing)
        if result.sourced_extraction is not None:
            result.graph_seconds = result.downstream_seconds = time.perf_counter() - started
    bundle.save_result(slot.observation_id, result.model_dump(mode='json'))
    _trace_result(result)


def _worker_attempts(bundle: Bundle, ids: Mapping[WorkerRole, str]) -> dict[WorkerRole, dict[str, Any]]:
    by_id = {attempt['attempt_id']: attempt for attempt in bundle.attempts()}
    return {role: by_id[identity] for role, identity in ids.items() if identity in by_id}


def _verify_worker_attempts(bundle: Bundle, requests: Mapping[WorkerRole, ModelRequest],
                            attempts: Mapping[WorkerRole, Mapping[str, Any]],
                            verified_invocations: set[str]) -> None:
    from .live_accounting import verify_retained_attempt

    for role, attempt in attempts.items():
        if attempt.get('request') != requests[role].model_dump(mode='json'):
            raise ValueError('Retained worker request differs from its frozen inputs')
        if bundle.plan.kind == 'live_experiment':
            verify_retained_attempt(bundle, attempt['attempt_id'], attempt, verified_invocations)


def _dispatch_workers(bundle: Bundle, requests: Mapping[str, ModelRequest], provider: Provider) -> None:
    with ThreadPoolExecutor(max_workers=len(WORKER_ROLES)) as executor:
        started = time.perf_counter()
        futures = {executor.submit(copy_context().run, _invoke_provider, request, identity, provider): identity
                   for identity, request in requests.items()}
        latest_finished = started
        for index, future in enumerate(as_completed(futures), start=1):
            observation, finished = future.result()
            latest_finished = max(latest_finished, finished)
            if index == len(futures):
                observation['parallel_pair_seconds'] = latest_finished - started
            bundle.complete(futures[future], observation)
