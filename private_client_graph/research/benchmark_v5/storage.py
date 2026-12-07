"""Filesystem authority and retained case provider attempts."""
import json
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from random import uniform
from typing import Any

import fcntl
import httpx2
from pydantic import Field, TypeAdapter

from private_client_graph.research.artifacts import BudgetExceeded, checksum, write_json_once
from private_client_graph.research.live_accounting import read_task, task_lock, task_state
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.provider_funding import funds_for

from .contracts import Contract, Key, Limits, ModelRoute
from .provider_errors import MAX_RATE_LIMIT_DELAY, http_error_diagnostics, rate_limit_retry_delay
from .providers import (CaseProvider, OpenRouter, Packet, ProviderResponse, RouteObservationError,
                        _verify_observation, context_routes, input_wire_bytes, packet_wire_input, resolve_route, wire_limit)


class AttemptFailure(ValueError):
    pass


class DefinitiveConnectionFailure(AttemptFailure):
    pass


class RateLimitRejection(AttemptFailure):
    def __init__(self, retry_not_before: float):
        super().__init__('Provider HTTP 429')
        self.retry_not_before = retry_not_before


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
def locked(path: Path, *, blocking: bool = True) -> Iterator[None]:
    with path.open('a') as stream:
        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(stream, flags)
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


class CaseCapacity(Contract):
    operation: Key
    attempts: int = Field(gt=0)
    usd: Decimal = Field(ge=0)


class LiveAuthority(Contract):
    plan_digest: str
    task_cap: int
    approval_reference: str
    staged_completion: bool = Field(default=False, exclude_if=lambda value: not value)
    case_capacity: CaseCapacity | None = Field(default=None, exclude_if=lambda value: value is None)


def bind_live_authority(root: Path, identity: str, authority: LiveAuthority, *, kind: str) -> None:
    task = read_task(root)
    ledger = Path(task['ledger'])
    with task_lock(ledger):
        put_record(ledger / 'authorizations' / f'v5-{identity}.json',
                   {**authority.model_dump(mode='json'), 'task_id': task['task_id'], 'kind': kind})


class Journal:
    def __init__(self, directory: Path, limits: Limits, provider: CaseProvider | None, *,
                 replay: bool = False, kind: str = 'v5-case', staged_completion: bool = False):
        self.directory = directory
        self.limits = limits
        self.provider = provider
        self.replay = replay
        self.kind = kind
        self.staged_completion = staged_completion
        self.completion_routes: tuple[ModelRoute, ...] = ()
        self.draft_completion_routes: tuple[ModelRoute, ...] = ()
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

    def require_time(self, seconds: int) -> None:
        if self.started is not None and time.time() - self.started + seconds > self.limits.seconds:
            raise BudgetExceeded('Insufficient time for protected Case completion')

    def attempt(self, slot: str, packet: Packet) -> ProviderResponse:
        return self.attempt_preserving(slot, packet, ())

    def attempt_preserving(self, slot: str, packet: Packet, preserve: tuple[ModelRoute, ...]) -> ProviderResponse:
        try:
            return self._attempt_once(slot, packet, preserve)
        except RateLimitRejection as rejection:
            # The rejected request remains in custody. Reserve a distinct attempt on the same route.
            retry = f'rate-retry-{slot}'
            if not self.replay and not self.has_attempt(retry) and not (self.directory / 'cancel.json').exists():
                delay = rejection.retry_not_before - time.time()
                if delay > 0:
                    time.sleep(min(delay, MAX_RATE_LIMIT_DELAY + 1))
            return self._attempt_once(retry, packet, preserve)

    def _attempt_once(self, slot: str, packet: Packet, preserve: tuple[ModelRoute, ...]) -> ProviderResponse:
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
            def check() -> None:
                if (self.directory / 'cancel.json').exists():
                    raise Cancelled('Case execution was cancelled')
                if self.started is not None and time.time() - self.started >= self.limits.seconds:
                    raise BudgetExceeded('Case execution time limit reached')

            funds = funds_for(self.directory.parent.parent)
            wallet_hold = None
            try:
                check()
                self._require_attempt_capacity(packet, preserve)
                digest = value_digest(request)
                if funds:
                    wallet_hold = funds.reserve('openrouter', value_digest([self.directory.name, slot, digest]),
                                                packet.route.reservation, check=check)
                start = {'request': request, 'request_digest': digest, 'reserved_usd': str(packet.route.reservation)}
                self._reserve_live(slot, start)
            except SharedIntegrityStop as error:
                put_record(stopped, {'kind': 'integrity', 'reason': str(error),
                                     'request_digest': value_digest(request), 'halt_digest': error.commitment})
                if funds and wallet_hold is not None:
                    funds.release_unsent(wallet_hold, checksum(stopped.read_bytes()))
                raise
            except (Cancelled, BudgetExceeded) as error:
                put_record(stopped, {'kind': 'cancelled' if isinstance(error, Cancelled) else 'limits',
                                     'reason': str(error), 'request_digest': value_digest(request)})
                if funds and wallet_hold is not None:
                    funds.release_unsent(wallet_hold, checksum(stopped.read_bytes()))
                raise
            except JournalIntegrityError as error:
                if funds and wallet_hold is not None:
                    funds.release_unsent(wallet_hold, str(error))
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
            observed_at = time.time()
            diagnostics = http_error_diagnostics(error, observed_at=observed_at)
            record = {'response': None, 'failure': f'Provider HTTP {status}', 'authorization_failure': status in {401, 403},
                      'provider_error': diagnostics}
            delay = rate_limit_retry_delay(diagnostics)
            # Tool-managed corrections have a tighter per-stage allowance.
            initial_design = slot == 'design'
            native_reflection = packet.stage == 'reflect' and self.limits.native_construction
            if (initial_design or native_reflection) and delay is not None:
                record['retry_not_before'] = observed_at + max(1, delay) + uniform(0, 1)
        except Exception as error:
            record = {'response': None, 'failure': type(error).__name__}
        record['latency_seconds'] = time.perf_counter() - started
        write_json_once(outcome, record)
        self._retain_live_completion(slot, start, outcome)
        observed = self._retained_response(outcome)
        if funds and wallet_hold is not None and (priced := _priced_response(outcome, packet.route)) is not None:
            assert priced.usd is not None
            funds.settle(wallet_hold, priced.usd, evidence_sha256=checksum(outcome.read_bytes()))
        return observed

    def _require_attempt_capacity(self, packet: Packet, preserve: tuple[ModelRoute, ...]) -> None:
        # Drafting and extension may only use the capacity left after independent qualification.
        protected = self.completion_routes if packet.stage in {'design', 'author', 'reflect', 'extension'} else ()
        pre_freeze = self.draft_completion_routes and not (self.directory / 'sources-0.json').exists()
        draft = self.draft_completion_routes if pre_freeze and packet.stage in {'design', 'author'} else ()
        routes = (packet.route, *protected, *draft, *preserve)
        self.require_capacity(len(routes), sum((route.reservation for route in routes), Decimal(0)),
                              input_tokens=sum(route.input_limit for route in routes),
                              output_tokens=sum(route.output_limit for route in routes))
        if pre_freeze and protected:
            self.require_time(sum(route.timeout_seconds for route in routes))

    def _shared_halt(self) -> Path:
        return Path(read_task(self.directory.parent.parent)['ledger']) / 'v5-tool-integrity-stop.json'

    def _retained_response(self, outcome: Path) -> ProviderResponse:
        try:
            return self._response(read_record(outcome))
        except (ProviderAuthorityFailure, RouteCommitmentFailure):
            if isinstance(self.provider, OpenRouter) and (self.limits.tool_execution or self._metered_case()):
                halt = self._shared_halt()
                with task_lock(halt.parent):
                    if not halt.exists():
                        put_record(halt, {'case_id': self.directory.name, 'receipt': outcome.name,
                                          'receipt_sha256': checksum(outcome.read_bytes())})
            raise

    def _metered_case(self) -> bool:
        return bool(read_record(self.directory / 'submission.json')['authority'].get('case_capacity'))

    def _retain_live_completion(self, slot: str, start: dict, outcome: Path) -> None:
        if not isinstance(self.provider, OpenRouter) or not self._metered_case():
            return
        root = self.directory.parent.parent
        ledger = Path(read_task(root)['ledger'])
        identity = f'v5-{self.directory.name}'
        with task_lock(ledger):
            put_record(ledger / 'v5-case-completions' / f'{identity}-{slot}.json', {
                'request_digest': start['request_digest'], 'receipt_digest': checksum(outcome.read_bytes()),
            })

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
            self._verify_coordinator_hold(ledger, authority)
            if slot.startswith('rate-retry-'):
                self._check_retry_owner(ledger)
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

    def _check_retry_owner(self, ledger: Path) -> None:
        coordinator = ledger / 'coordinator'
        grant_path = coordinator / 'grant.json'
        if not grant_path.is_file():
            return
        grant = read_record(grant_path)
        if (coordinator / 'cancel.json').is_file():
            raise BudgetExceeded('Study cancelled before Case retry dispatch')
        deadline = grant.get('dispatch_deadline')
        if deadline and time.time() >= datetime.fromisoformat(deadline).timestamp():
            raise BudgetExceeded('Study deadline passed before Case retry dispatch')

    def _verify_coordinator_hold(self, ledger: Path, authority: dict) -> None:
        base = ledger / 'coordinator'
        grant_file = base / 'grant.json'
        grant = read_record(grant_file) if grant_file.exists() else None
        if not grant or grant['plan']['spec'].get('provider_limits') is None:
            return
        if not authority.get('case_capacity'):
            raise JournalIntegrityError('Provider-capped Case dispatch requires a Coordinator hold')
        capacity = CaseCapacity.model_validate(authority['case_capacity'])
        hold_file = base / 'capacity' / f'{capacity.operation}.json'
        hold = read_record(hold_file) if hold_file.exists() else {}
        identity = value_digest(['pcg-v5-case', capacity.operation])[:32]
        if (identity != self.directory.name or hold.get('grant') != grant['digest']
                or hold.get('kind') != 'case' or hold.get('provider') != 'openrouter'
                or hold.get('digest') != authority['plan_digest']
                or hold.get('bound') != capacity.model_dump(mode='json', exclude={'operation'})
                or self.limits.attempts > capacity.attempts or self.limits.max_usd > capacity.usd
                or (base / 'settled' / hold_file.name).exists()):
            raise JournalIntegrityError('Case dispatch differs from its active Coordinator hold')

    @staticmethod
    def _response(record: dict) -> ProviderResponse:
        if record.get('definitive_connection_failure') is True:
            raise DefinitiveConnectionFailure(record['failure'])
        if record.get('authorization_failure') is True:
            raise ProviderAuthorityFailure(record['failure'])
        if (record.get('retry_not_before') is not None and record['response'] is None
                and record.get('provider_error', {}).get('rate_limit_rejection') == 'eligible_with_retry_after'):
            raise RateLimitRejection(record['retry_not_before'])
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
        with task_lock(ledger):
            shared = self.live_reservations(ledger)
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

    def live_reservations(self, ledger: Path) -> dict[str, dict]:
        """Read the Case portion of the shared ledger while its caller holds the task lock."""
        identity = f'v5-{self.directory.name}'
        shared = {}
        for path in sorted((ledger / 'reservations').glob(f'{identity}-*.json')):
            record = read_record(path)
            slot = record['attempt_id']
            if ('/' in slot or record['authorization'] != identity or path.name != f'{identity}-{slot}.json'
                    or record['request_digest'] != value_digest(record['request'])):
                raise JournalIntegrityError('Live case reservation integrity differs')
            shared[slot] = {key: record[key] for key in ('request', 'request_digest', 'reserved_usd')}
        return shared

    def verified_provider_usage(self, ledger: Path) -> tuple[int, Decimal, Decimal]:
        """Return attempts, worst-case reservations and verified charges for a terminal live Case."""
        from .evidence_resources import EvidencePacket

        shared = self.live_reservations(ledger)
        directory = self.directory / 'attempts'
        starts = {path.name.removesuffix('.start.json'): read_record(path)
                  for path in directory.glob('*.start.json')}
        if starts != shared:
            raise JournalIntegrityError('Case cost reconciliation requires every shared reservation')
        ceilings = {}
        observations = {}
        identity = f'v5-{self.directory.name}'
        for slot, start in starts.items():
            request = start['request']
            native_evidence = request['stage'] in {'adjudicate', 'triage'} and 'reasoning_effort' in request
            packet_type = EvidencePacket if native_evidence else Packet
            route = packet_type.model_validate(request).route
            if resolve_route(route) != route or route.reservation != Decimal(start['reserved_usd']):
                raise JournalIntegrityError('Case reservation differs from the approved route envelope')
            ceilings[slot] = route.reservation
            confirmation = ledger / 'v5-case-completions' / f'{identity}-{slot}.json'
            if confirmation.exists():
                receipt = directory / f'{slot}.result.json'
                if not receipt.exists() or read_record(confirmation) != {
                        'request_digest': start['request_digest'], 'receipt_digest': checksum(receipt.read_bytes())}:
                    raise JournalIntegrityError('Case billing receipt differs from shared custody')
                observation = _priced_response(receipt, route)
                if observation is not None:
                    observations[slot] = observation
        generation_ids = Counter(response.generation_id for response in observations.values())
        for slot, response in observations.items():
            if generation_ids[response.generation_id] == 1:
                assert response.usd is not None
                ceilings[slot] = response.usd
        reserved = sum((Decimal(start['reserved_usd']) for start in starts.values()), Decimal(0))
        return len(starts), reserved, sum(ceilings.values(), Decimal(0))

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


def _priced_response(path: Path, route: ModelRoute) -> ProviderResponse | None:
    record = read_record(path)
    if record['failure'] or record['response'] is None:
        return None
    response = ProviderResponse.model_validate(record['response'])
    if (not response.generation_id or response.usd is None
            or response.prompt_tokens is None or response.completion_tokens is None):
        return None
    _verify_observation(route, response)
    return response
