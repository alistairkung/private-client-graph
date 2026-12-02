"""Filesystem authority and retained case provider attempts."""
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import fcntl
from pydantic import TypeAdapter

from private_client_graph.research.artifacts import BudgetExceeded, checksum, write_json_once
from private_client_graph.research.live_accounting import read_task, task_lock, task_state
from private_client_graph.research.retained_inputs import value_digest

from .contracts import Contract, Key, Limits
from .providers import CaseProvider, OpenRouter, Packet, ProviderResponse


class AttemptFailure(ValueError):
    pass


class Cancelled(ValueError):
    pass


@contextmanager
def locked(path: Path) -> Iterator[None]:
    with path.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def private_root(root: Path) -> Path:
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise ValueError('Benchmark v5 requires an owner-only artifact root')
    return root.resolve()


def case_dir(root: Path, identity: str) -> Path:
    return private_root(root) / 'v5-cases' / TypeAdapter(Key).validate_python(identity)


def read_record(path: Path) -> dict:
    return json.loads(path.read_text())


def put_record(path: Path, value: dict) -> None:
    if path.exists():
        if read_record(path) != value:
            raise ValueError(f'Retained record no longer matches {path.name}')
        return
    write_json_once(path, value)


class LiveAuthority(Contract):
    plan_digest: str
    task_cap: int
    approval_reference: str


class Journal:
    def __init__(self, directory: Path, limits: Limits, provider: CaseProvider | None, *, replay: bool = False):
        self.directory = directory
        self.limits = limits
        self.provider = provider
        self.replay = replay
        self.started = time.monotonic()

    def has_attempt(self, slot: str) -> bool:
        return (self.directory / "attempts" / f"{slot}.start.json").is_file()


    def require_capacity(self, count: int, amount: Decimal) -> None:
        attempts, reserved, _ = self.usage()
        if attempts + count > self.limits.attempts or reserved + amount > self.limits.max_usd:
            raise BudgetExceeded('Insufficient authorization to complete the planned qualification')

    def attempt(self, slot: str, packet: Packet) -> ProviderResponse:
        directory = self.directory / 'attempts'
        start_path = directory / f'{slot}.start.json'
        outcome = directory / f'{slot}.result.json'
        request = packet.model_dump(mode='json')
        with locked(self.directory / '.dispatch.lock'):
            if start_path.is_file():
                start = read_record(start_path)
                if start['request'] != request or start['request_digest'] != value_digest(request):
                    raise ValueError('Retained case request differs from its execution commitment')
                if outcome.is_file():
                    return self._response(read_record(outcome))
                raise AttemptFailure('Provider attempt is uncertain and cannot be reissued')
            if self.replay:
                raise ValueError('Required provider attempt is missing')
            if (self.directory / 'cancel.json').exists():
                raise Cancelled('Case execution was cancelled')
            if time.monotonic() - self.started >= self.limits.seconds:
                raise BudgetExceeded('Case execution time limit reached')
            self.require_capacity(1, packet.route.reservation)
            start = {'request': request, 'request_digest': value_digest(request),
                     'reserved_usd': str(packet.route.reservation)}
            self._reserve_live(slot, start)
            write_json_once(start_path, start)
        started = time.perf_counter()
        try:
            assert self.provider is not None
            response = self.provider(packet)
            record = {'response': response.model_dump(mode='json'), 'failure': None}
        except Exception as error:
            record = {'response': None, 'failure': type(error).__name__}
        record['latency_seconds'] = time.perf_counter() - started
        write_json_once(outcome, record)
        return self._response(record)

    def _reserve_live(self, slot: str, start: dict) -> None:
        if not isinstance(self.provider, OpenRouter):
            return
        binding = read_record(self.directory / 'submission.json')
        authority = binding.get('authority')
        if authority is None or authority['plan_digest'] != binding['plan_digest']:
            raise ValueError('Live case requires authority for its exact resolved plan')
        root = self.directory.parent.parent
        ledger = Path(read_task(root)['ledger'])
        identity = f'v5-{self.directory.name}'
        with task_lock(ledger):
            state = task_state(ledger)
            approval = read_record(ledger / 'authorizations' / f'{identity}.json')
            if approval != {**authority, 'task_id': state['task_id'], 'kind': 'v5-case'}:
                raise ValueError('Case authority differs from the task ledger')
            path = ledger / 'reservations' / f'{identity}-{slot}.json'
            if path.exists():
                raise AttemptFailure('Paid reservation is uncertain and cannot be reissued')
            if state['used'] >= authority['task_cap']:
                raise BudgetExceeded('Shared task cap reached')
            write_json_once(path, {**start, 'authorization': identity, 'attempt_id': slot,
                                   'task_id': state['task_id']})

    @staticmethod
    def _response(record: dict) -> ProviderResponse:
        if record['failure']:
            raise AttemptFailure(record['failure'])
        return ProviderResponse.model_validate(record['response'])

    def usage(self) -> tuple[int, Decimal, Decimal | None]:
        starts = list((self.directory / 'attempts').glob('*.start.json'))
        reserved = sum((Decimal(read_record(path)['reserved_usd']) for path in starts), Decimal(0))
        prices = []
        for path in starts:
            outcome = path.with_name(path.name.replace('.start.json', '.result.json'))
            response = (read_record(outcome).get('response') or {}) if outcome.is_file() else {}
            prices.append(response.get('usd'))
        return len(starts), reserved, (sum(map(Decimal, prices), Decimal(0)) if all(p is not None for p in prices)
                                      else None)

    def digests(self) -> dict[str, str]:
        return {path.name: checksum(path.read_bytes()) for path in sorted((self.directory / 'attempts').glob('*.json'))}
