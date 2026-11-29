"""Execute one frozen Parallel Discovery worker pair per Benchmark Condition."""
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
import time
from typing import Any
from uuid import uuid4

from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerRole

from . import tracing as trace
from .artifacts import BudgetExceeded, Bundle, utc_now, write_json_once
from .benchmark_v4_origin import ExtractionOrigin
from .inputs import ResearchInput
from .parallel_discovery_replay import build_parallel_result
from .provider import ModelRequest, ModelSettings
from .run_plan import ObservationSlot, RunPlan
from .runner import Provider, _checkpoint, _invoke_provider, _trace_result

def execute_parallel_discovery(bundle: Bundle, *, provider: Provider, origin: ExtractionOrigin | None,
                               max_new_attempts: int | None, should_stop: Callable[[], bool],
                               tracing: trace.ResearchTracing | None) -> dict[str, Any]:
    """Dispatch one worker pair per Condition and save one replayable observation."""
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not plan.is_parallel_discovery or origin is not None:
        raise ValueError('Parallel Discovery requires a frozen Run with original Sources')

    with bundle.execution_lock():
        if plan.kind == 'live_experiment':
            from .live_accounting import recover_reservations
            recover_reservations(bundle)
        initial_count = bundle.attempt_count
        verified_invocations: set[str] = set()
        stop_reason = 'matrix_complete'
        try:
            for template, slot in zip(plan.inputs, plan.planned_slots, strict=True):
                _checkpoint(should_stop)
                if bundle.has_result(slot.observation_id):
                    continue
                with trace.observation(bundle, tracing, slot.observation_id,
                                       sample_id=slot.sample_id, template_id=template.sample_id):
                    _observe_condition(bundle, template, slot, provider, initial_count, max_new_attempts,
                                       verified_invocations)
        except BudgetExceeded as error:
            stop_reason = str(error)
        session = {'finished_at': utc_now(), 'stop_reason': stop_reason,
                   'new_attempts': bundle.attempt_count - initial_count,
                   'attempts_total': bundle.attempt_count,
                   'task_attempts_total': bundle.task_attempt_count}
        write_json_once(bundle.path / 'sessions' / f'{uuid4().hex}.json', session)
    return session


def worker_request(role: WorkerRole, template: ResearchInput, settings: ModelSettings) -> ModelRequest:
    """Both requests see the same frozen Sources, in their original order."""
    return ModelRequest(stage=role, source='', sources=template.sources, settings=settings)


def _observe_condition(bundle: Bundle, template: ResearchInput, slot: ObservationSlot, provider: Provider,
                       initial_count: int, max_new_attempts: int | None,
                       verified_invocations: set[str]) -> None:
    assert slot.worker_attempt_ids is not None
    attempts = _worker_attempts(bundle, slot.worker_attempt_ids)
    if not attempts:
        if max_new_attempts is not None and bundle.attempt_count - initial_count + len(WORKER_ROLES) > max_new_attempts:
            raise BudgetExceeded('Requested checkpoint reached; inspect artifacts before continuing')
        requests = {slot.worker_attempt_ids[role]: worker_request(role, template, bundle.plan.settings)
                    for role in WORKER_ROLES}
        if bundle.reserve_pair({key: request.model_dump(mode='json') for key, request in requests.items()}):
            _dispatch_workers(bundle, requests, provider)
        attempts = _worker_attempts(bundle, slot.worker_attempt_ids)

    _verify_worker_attempts(bundle, template, attempts, verified_invocations)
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


def _verify_worker_attempts(bundle: Bundle, template: ResearchInput,
                            attempts: Mapping[WorkerRole, Mapping[str, Any]],
                            verified_invocations: set[str]) -> None:
    from .benchmark_v4_run import _verify_live_attempt

    for role, attempt in attempts.items():
        request = worker_request(role, template, bundle.plan.settings)
        if attempt.get('request') != request.model_dump(mode='json'):
            raise ValueError('Retained worker request differs from its frozen inputs')
        if bundle.plan.kind == 'live_experiment':
            _verify_live_attempt(bundle, attempt['attempt_id'], attempt, verified_invocations)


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
