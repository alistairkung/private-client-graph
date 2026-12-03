"""Shared execution lock, attempt admission, checkpoints and session accounting."""
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from . import tracing as trace
from .artifacts import BudgetExceeded, Bundle, utc_now, write_json_once
from .live_accounting import is_graph_attempt, recover_reservations, require_graph_usage_within_approval
from .run_plan import RunPlan
from .retained_graph_plan import RetainedGraphPlan
from .provider import ModelRequest, ModelResponse

Provider = Callable[[ModelRequest], ModelResponse]


@dataclass(frozen=True)
class Execution:
    bundle: Bundle
    provider: Provider
    initial_count: int
    max_new_attempts: int | None
    should_stop: Callable[[], bool]

    def checkpoint(self) -> None:
        if self.should_stop():
            raise BudgetExceeded('Stopped after the current attempt; explicit continuation required')

    def require_allowance(self, attempts: int) -> None:
        if (self.max_new_attempts is not None
                and self.bundle.attempt_count - self.initial_count + attempts > self.max_new_attempts):
            raise BudgetExceeded('Requested checkpoint reached; inspect artifacts before continuing')

    def reserve_pair(self, requests: Mapping[str, ModelRequest]) -> bool:
        self.require_allowance(len(requests))
        return self.bundle.reserve_pair({identity: request.model_dump(mode='json') for identity, request in requests.items()})

    def observe(self, identity: str, request: ModelRequest, *, commitment: dict[str, Any] | None = None) -> dict:
        existing = self.bundle.attempt(identity)
        if existing is not None:
            return existing
        self.checkpoint()
        self.require_allowance(1)
        if self.bundle.reserve(identity, request.model_dump(mode='json'), commitment=commitment):
            observation, _ = invoke_provider(request, identity, self.provider)
            if commitment is not None:
                observation['commitment'] = commitment
            self.bundle.complete(identity, observation)
        recorded = self.bundle.attempt(identity)
        if recorded is None:
            raise ValueError('Dispatched attempt has no retained reservation')
        return recorded


def run_execution(bundle: Bundle, *, provider: Provider, max_new_attempts: int | None,
                  should_stop: Callable[[], bool], perform: Callable[[Execution], None],
                  verify: Callable[[], object] | None = None,
                  finish: Callable[[], None] | None = None) -> dict[str, Any]:
    with bundle.execution_lock():
        if bundle.plan.kind == 'live_experiment':
            recover_reservations(bundle)
        execution = Execution(bundle, provider, bundle.attempt_count, max_new_attempts, should_stop)
        if verify is not None:
            verify()
        stop_reason = 'matrix_complete'
        try:
            if isinstance(bundle.plan, (RunPlan, RetainedGraphPlan)) and bundle.plan.evidence_stage and (
                    bundle.plan.evidence_stage.derivation_version):
                for row in bundle.attempts():
                    if is_graph_attempt(row):
                        require_graph_usage_within_approval(bundle.plan, row)
            perform(execution)
        except BudgetExceeded as error:
            stop_reason = str(error)
        if finish is not None:
            finish()
        session = {'finished_at': utc_now(), 'stop_reason': stop_reason,
                   'new_attempts': bundle.attempt_count - execution.initial_count,
                   'attempts_total': bundle.attempt_count, 'task_attempts_total': bundle.task_attempt_count}
        write_json_once(bundle.path / 'sessions' / f'{uuid4().hex}.json', session)
    return session


def invoke_provider(request: ModelRequest, attempt_id: str, provider: Provider) -> tuple[dict[str, Any], float]:
    """Capture one reserved provider call without exposing exception messages."""
    with trace.generation(request, attempt_id) as generation:
        started = time.perf_counter()
        try:
            response = provider(request)
        except Exception as error:
            finished = time.perf_counter()
            provider_seconds = finished - started
            # Provider exception strings may contain request headers or credentials.
            observation: dict[str, Any] = {'status': 'provider_error', 'error_type': type(error).__name__}
            trace.generation_result(generation, None, provider_seconds, type(error).__name__)
        else:
            finished = time.perf_counter()
            provider_seconds = finished - started
            observation = {'status': 'completed', 'response': response.model_dump(mode='json')}
            trace.generation_result(generation, response, provider_seconds, None)
    return {**observation, 'provider_seconds': provider_seconds}, finished
