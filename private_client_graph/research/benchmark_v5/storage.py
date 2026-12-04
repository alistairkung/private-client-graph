"""Filesystem authority and retained case provider attempts."""
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

import fcntl
import httpx2
from pydantic import TypeAdapter

from private_client_graph.research.artifacts import BudgetExceeded, checksum, write_json_once
from private_client_graph.research.live_accounting import read_task, task_lock, task_state
from private_client_graph.research.retained_inputs import value_digest

from .contracts import Contract, Key, Limits, ModelRoute
from .provider_errors import http_error_diagnostics
from .providers import (CaseProvider, OpenRouter, Packet, ProviderResponse, RouteObservationError,
                        context_routes, input_wire_bytes, packet_wire_input, wire_limit)


class AttemptFailure(ValueError):
    pass


class DefinitiveConnectionFailure(AttemptFailure):
    pass


class UncertainAttempt(AttemptFailure):
    pass


class RouteCommitmentFailure(AttemptFailure):
    pass


class ProviderAuthorityFailure(AttemptFailure):
    pass


class JournalIntegrityError(ValueError):
    pass


class SharedIntegrityStop(JournalIntegrityError):
    def __init__(self, commitment: str):
        super().__init__('Shared execution authority stopped after a provider authorization or route violation')
        self.commitment = commitment


def retry_slot(slot: str) -> str:
    return f'retry-{slot}'


class Cancelled(ValueError):
    pass


class InputEnvelopeExceeded(BudgetExceeded):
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


def bind_live_authority(root: Path, identity: str, authority: LiveAuthority, *, kind: str) -> None:
    task = read_task(root)
    ledger = Path(task['ledger'])
    with task_lock(ledger):
        put_record(ledger / 'authorizations' / f'v5-{identity}.json',
                   {**authority.model_dump(mode='json'), 'task_id': task['task_id'], 'kind': kind})


class Journal:
    def __init__(self, directory: Path, limits: Limits, provider: CaseProvider | None, *,
                 replay: bool = False, kind: str = 'v5-case'):
        self.directory = directory
        self.limits = limits
        self.provider = provider
        self.replay = replay
        self.kind = kind
        start = directory / 'execution-start.json'
        if not self.replay and self.provider is not None and not start.exists():
            put_record(start, {'started': time.time()})
        self.started = read_record(start)['started'] if start.exists() else None

    def has_attempt(self, slot: str) -> bool:
        return (self.directory / "attempts" / f"{slot}.start.json").is_file()

    def maximum_input_route(self, route: ModelRoute) -> ModelRoute:
        policy = self.limits.input_context
        return context_routes(route, policy)[-1] if policy else route

    def _context_packet(self, slot: str, packet: Packet) -> Packet:
        policy = self.limits.input_context
        routes = context_routes(packet.route, policy) if policy else (packet.route,)
        size = input_wire_bytes(packet, *packet_wire_input(packet))
        selected = next((route for route in routes if size <= wire_limit(route)), None)
        if policy or selected is None:
            self.retain(f'{slot}.context.json', {
                'request_digest': value_digest(packet.model_dump(mode='json')),
                'measured_wire_bytes': size, 'maximum_wire_bytes': wire_limit(routes[-1]),
                'selected': selected.model_dump(mode='json') if selected else None,
            })
        if selected is None:
            raise InputEnvelopeExceeded(f'{packet.stage} request requires {size} conservative wire bytes; '
                                        f'the authorized ceiling is {wire_limit(routes[-1])}')
        return packet.model_copy(update={'route': selected}) if selected != packet.route else packet


    def retain(self, name: str, value: dict) -> None:
        path = self.directory / 'attempts' / name
        if self.replay:
            if not path.exists() or read_record(path) != value:
                raise JournalIntegrityError('Retained task trajectory differs from replay')
        else:
            put_record(path, value)

    def require_capacity(self, count: int, amount: Decimal, *, input_tokens: int = 0, output_tokens: int = 0) -> None:
        attempts, reserved, _ = self.usage()
        if attempts + count > self.limits.attempts or reserved + amount > self.limits.max_usd:
            raise BudgetExceeded('Insufficient authorization to complete the planned qualification')
        if self.limits.total_input_tokens or self.limits.total_output_tokens:
            reserved_inputs, reserved_outputs = self.reserved_tokens()
            for ceiling, planned in ((self.limits.total_input_tokens, reserved_inputs + input_tokens),
                                     (self.limits.total_output_tokens, reserved_outputs + output_tokens)):
                if ceiling is not None and planned > ceiling:
                    raise BudgetExceeded('Insufficient token authorization for the committed work')

    def reserved_tokens(self) -> tuple[int, int]:
        routes = [read_record(path)['request']['route']
                  for path in (self.directory / 'attempts').glob('*.start.json')]
        return (sum(route['input_limit'] for route in routes), sum(route['output_limit'] for route in routes))

    def commit_qualification_path(self, count: int) -> None:
        record_path = self.directory / 'readiness.json'
        if record_path.exists():
            record = read_record(record_path)
            if record['calls'] != count:
                raise ValueError('Qualification path differs from its retained capacity check')
            if record['failure']:
                raise BudgetExceeded(record['failure'])
        if self.replay or not isinstance(self.provider, OpenRouter):
            return
        root = self.directory.parent.parent
        binding = read_record(self.directory / 'submission.json')
        authority = binding['authority']
        ledger = Path(read_task(root)['ledger'])
        identity = f'v5-{self.directory.name}'
        with task_lock(ledger):
            task = task_state(ledger)
            reservations = [read_record(path) for path in (ledger / 'reservations').glob('*.json')]
            outstanding = 0
            for path in (ledger / 'v5-readiness').glob('*.json'):
                entry = read_record(path)
                if entry['case_id'] == self.directory.name:
                    continue
                other = root / 'v5-cases' / TypeAdapter(Key).validate_python(entry['case_id'])
                if (other / 'result.json').exists():
                    continue
                used = sum(row['authorization'] == f'v5-{entry["case_id"]}' for row in reservations)
                outstanding += max(0, entry['calls'] - used)
            failure = ('Shared task allowance cannot cover this case and in-flight qualification'
                       if task['used'] + outstanding + count > authority['task_cap'] else None)
            put_record(record_path, {'calls': count, 'failure': failure})
            if failure:
                raise BudgetExceeded(failure)
            put_record(ledger / 'v5-readiness' / f'{identity}.json',
                       {'case_id': self.directory.name, 'calls': count})

    def attempt(self, slot: str, packet: Packet) -> ProviderResponse:
        directory = self.directory / 'attempts'
        start_path = directory / f'{slot}.start.json'
        outcome = directory / f'{slot}.result.json'
        stopped = directory / f'{slot}.stop.json'
        with locked(self.directory / '.dispatch.lock'):
            packet = self._context_packet(slot, packet)
            request = packet.model_dump(mode='json')
            if start_path.is_file():
                start = read_record(start_path)
                if start['request'] != request or start['request_digest'] != value_digest(request):
                    raise JournalIntegrityError('Retained case request differs from its execution commitment')
                if outcome.is_file():
                    return self._retained_response(outcome)
                raise UncertainAttempt('Provider attempt is uncertain and cannot be reissued')
            if stopped.exists():
                reason = read_record(stopped)
                if reason['request_digest'] != value_digest(request):
                    raise JournalIntegrityError('Stopped request differs from retained plan')
                if reason['kind'] == 'cancelled':
                    if not (self.directory / 'cancel.json').exists():
                        raise JournalIntegrityError('Stopped request is missing its cancellation')
                    raise Cancelled(reason['reason'])
                if reason['kind'] == 'integrity':
                    halt = self._shared_halt()
                    if not halt.is_file() or checksum(halt.read_bytes()) != reason['halt_digest']:
                        raise JournalIntegrityError('Shared integrity stop differs from retained custody')
                    raise SharedIntegrityStop(reason['halt_digest'])
                raise BudgetExceeded(reason['reason'])
            if self.replay:
                raise JournalIntegrityError('Required provider attempt is missing')
            try:
                if (self.directory / 'cancel.json').exists():
                    raise Cancelled('Case execution was cancelled')
                if self.started is not None and time.time() - self.started >= self.limits.seconds:
                    raise BudgetExceeded('Case execution time limit reached')
                self.require_capacity(1, packet.route.reservation, input_tokens=packet.route.input_limit,
                                      output_tokens=packet.route.output_limit)
            except (Cancelled, BudgetExceeded) as error:
                put_record(stopped, {'kind': 'cancelled' if isinstance(error, Cancelled) else 'limits',
                                     'reason': str(error), 'request_digest': value_digest(request)})
                raise
            start = {'request': request, 'request_digest': value_digest(request),
                     'reserved_usd': str(packet.route.reservation)}
            try:
                self._reserve_live(slot, start)
            except SharedIntegrityStop as error:
                put_record(stopped, {'kind': 'integrity', 'reason': str(error),
                                     'request_digest': value_digest(request), 'halt_digest': error.commitment})
                raise
            except BudgetExceeded as error:
                put_record(stopped, {'kind': 'limits', 'reason': str(error),
                                     'request_digest': value_digest(request)})
                raise
            write_json_once(start_path, start)
        started = time.perf_counter()
        record: dict[str, Any]
        try:
            assert self.provider is not None
            response = self.provider(packet)
            record = {'response': response.model_dump(mode='json'), 'failure': None}
        except RouteObservationError as error:
            record = {'response': error.response.model_dump(mode='json'), 'failure': str(error)}
        except (httpx2.ConnectError, httpx2.ConnectTimeout) as error:
            record = {'response': None, 'failure': type(error).__name__, 'definitive_connection_failure': True}
        except httpx2.HTTPStatusError as error:
            status = error.response.status_code
            record = {'response': None, 'failure': f'Provider HTTP {status}', 'authorization_failure': status in {401, 403},
                      'provider_error': http_error_diagnostics(error)}
        except Exception as error:
            record = {'response': None, 'failure': type(error).__name__}
        record['latency_seconds'] = time.perf_counter() - started
        write_json_once(outcome, record)
        return self._retained_response(outcome)

    def _shared_halt(self) -> Path:
        return Path(read_task(self.directory.parent.parent)['ledger']) / 'v5-tool-integrity-stop.json'

    def _retained_response(self, outcome: Path) -> ProviderResponse:
        try:
            return self._response(read_record(outcome))
        except (ProviderAuthorityFailure, RouteCommitmentFailure):
            if self.limits.tool_execution and isinstance(self.provider, OpenRouter):
                halt = self._shared_halt()
                with task_lock(halt.parent):
                    if not halt.exists():
                        put_record(halt, {'case_id': self.directory.name, 'receipt': outcome.name,
                                          'receipt_sha256': checksum(outcome.read_bytes())})
            raise

    def _reserve_live(self, slot: str, start: dict) -> None:
        if not isinstance(self.provider, OpenRouter):
            return
        binding = read_record(self.directory / 'submission.json')
        authority = binding.get('authority')
        if authority is None or authority['plan_digest'] != binding['plan_digest']:
            raise JournalIntegrityError('Live case requires authority for its exact resolved plan')
        root = self.directory.parent.parent
        ledger = Path(read_task(root)['ledger'])
        identity = f'v5-{self.directory.name}'
        with task_lock(ledger):
            state = task_state(ledger)
            approval = read_record(ledger / 'authorizations' / f'{identity}.json')
            if approval != {**authority, 'task_id': state['task_id'], 'kind': self.kind}:
                raise JournalIntegrityError('Case authority differs from the task ledger')
            halt = self._shared_halt()
            if halt.exists():
                raise SharedIntegrityStop(checksum(halt.read_bytes()))
            path = ledger / 'reservations' / f'{identity}-{slot}.json'
            if path.exists():
                raise UncertainAttempt('Paid reservation is uncertain and cannot be reissued')
            if state['used'] >= authority['task_cap']:
                raise BudgetExceeded('Shared task cap reached')
            write_json_once(path, {**start, 'authorization': identity, 'attempt_id': slot,
                                   'task_id': state['task_id']})

    @staticmethod
    def _response(record: dict) -> ProviderResponse:
        if record.get('definitive_connection_failure') is True:
            raise DefinitiveConnectionFailure(record['failure'])
        if record.get('authorization_failure') is True:
            raise ProviderAuthorityFailure(record['failure'])
        if record['failure']:
            failure = RouteCommitmentFailure if record['response'] is not None else AttemptFailure
            raise failure(record['failure'])
        return ProviderResponse.model_validate(record['response'])

    def reconcile_live(self) -> None:
        binding = read_record(self.directory / 'submission.json')
        authority = binding.get('authority')
        if not authority:
            return
        root = self.directory.parent.parent
        ledger = Path(read_task(root)['ledger'])
        identity = f'v5-{self.directory.name}'
        with task_lock(ledger):
            paths = sorted((ledger / 'reservations').glob(f'{identity}-*.json'))
            shared = {}
            for path in paths:
                record = read_record(path)
                slot = record['attempt_id']
                if (record['authorization'] != identity or path.name != f'{identity}-{slot}.json'
                        or '/' in slot or record['request_digest'] != value_digest(record['request'])):
                    raise ValueError('Live case reservation integrity differs')
                shared[slot] = {key: record[key] for key in ('request', 'request_digest', 'reserved_usd')}
            directory = self.directory / 'attempts'
            for path in directory.glob('*.start.json'):
                slot = path.name.removesuffix('.start.json')
                if shared.get(slot) != read_record(path):
                    raise ValueError('Case reservation differs from the task ledger')
            for slot, record in shared.items():
                target = directory / f'{slot}.start.json'
                if self.replay and not target.exists():
                    raise ValueError('Missing case reservation in retained artifacts')
                if not self.replay:
                    put_record(target, record)

    def usage(self) -> tuple[int, Decimal, Decimal | None]:
        starts = list((self.directory / 'attempts').glob('*.start.json'))
        reserved = sum((Decimal(read_record(path)['reserved_usd']) for path in starts), Decimal(0))
        prices = []
        for path in starts:
            outcome = path.with_name(path.name.replace('.start.json', '.result.json'))
            response = (read_record(outcome).get('response') or {}) if outcome.is_file() else {}
            prices.append(response.get('usd'))
        return len(starts), reserved, (sum((Decimal(price) for price in prices if price is not None), Decimal(0)) if all(p is not None for p in prices)
                                      else None)

    def digests(self) -> dict[str, str]:
        return {path.name: checksum(path.read_bytes()) for path in sorted((self.directory / 'attempts').glob('*.json'))}
