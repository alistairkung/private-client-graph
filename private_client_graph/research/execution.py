"""Shared execution lock, attempt admission, checkpoints and session accounting."""
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from .artifacts import BudgetExceeded, Bundle, utc_now, write_json_once
from .live_accounting import recover_reservations
from .provider import ModelRequest
from .runner import Provider, _checkpoint, _observe


@dataclass(frozen=True)
class Execution:
    bundle: Bundle
    provider: Provider
    initial_count: int
    max_new_attempts: int | None
    should_stop: Callable[[], bool]

    def checkpoint(self) -> None:
        _checkpoint(self.should_stop)

    def reserve_pair(self, requests: Mapping[str, ModelRequest]) -> bool:
        if (self.max_new_attempts is not None
                and self.bundle.attempt_count - self.initial_count + len(requests) > self.max_new_attempts):
            raise BudgetExceeded('Requested checkpoint reached; inspect artifacts before continuing')
        return self.bundle.reserve_pair({identity: request.model_dump(mode='json') for identity, request in requests.items()})

    def observe(self, identity: str, request: ModelRequest, *, commitment: dict[str, Any] | None = None) -> dict:
        _observe(self.bundle, identity, request, self.provider, self.initial_count,
                 self.max_new_attempts, self.should_stop, commitment=commitment)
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
