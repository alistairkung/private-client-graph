"""Host-side authorization of application debugging within one coding job."""
from collections.abc import Callable
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import re
from typing import TYPE_CHECKING

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, locked, put_record, read_record
from private_client_graph.research.live_accounting import authorize_external_invocation, read_task
from private_client_graph.research.provider_funding import funds_for
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.deepseek_relay import DeepSeekRelay, constrained_request, response_usage
from private_client_graph.rsi.live_authority import allowance

from .authority import Budget, CapacityError, ProviderLimits, open_grant, reserve_capacity, settle_capacity, study_ledger

if TYPE_CHECKING:
    from .rsi_implementation import ImplementationJob, ImplementationTransport

PREFIX = 'rsi-development-'


def implementation_key(key: str) -> str:
    return key.removeprefix(PREFIX)


def _purpose(commitment: str) -> str:
    return f'Coordinator RSI development inference {commitment}'


def completion(root: Path, job: 'ImplementationJob', transport: 'ImplementationTransport', protected: Budget,
               providers: ProviderLimits | None, check_dispatch: Callable[[], None]
               ) -> Callable[[dict, float], tuple[str, bytes]] | None:
    from .rsi_implementation import _ImplementationLedger

    policy = job.plan.spec.rsi_study
    campaign = policy.live.campaign if policy and policy.live else None
    if not campaign or not campaign.development_requests or job.kind != 'rsi_implementation':
        return None
    count = campaign.development_requests
    key = PREFIX + job.key
    directory = job.directory / key
    rate = allowance('candidate')
    relay: DeepSeekRelay | None = None
    closed = job.path / 'development-closed.json'

    def check() -> None:
        check_dispatch()
        if closed.exists() or any((job.path / name).exists() for name in ('stop.json', 'result.json')):
            raise CapacityError('The approved coding job is closed')
        if (directory / 'stop.json').is_file():
            raise CapacityError('The previous development request requires reconciliation')

    def complete(packet: dict, deadline: float) -> tuple[str, bytes]:
        nonlocal relay
        with locked(job.path / '.development-dispatch.lock'):
            check()
            constrained_request('candidate', packet)
            if relay is None:
                funds = funds_for(root)
                if funds is None or (directory / 'authority.json').exists():
                    raise JournalIntegrityError('Development inference requires a fresh rolling dispatch binding')
                authority = reserve_capacity(root, key, job.commitment, Budget(attempts=count, usd=rate.reserve_usd * count),
                                             kind='rsi_development', protected=protected, protected_providers=providers)
                grant = authorize_external_invocation(root, purpose=_purpose(job.commitment), task_cap=authority.task_cap,
                                                       invocation_cap=count, approval_reference=authority.approval_reference)
                identity = grant['authorization']
                put_record(directory / 'authority.json', {'authorization': identity})
                ledger = _ImplementationLedger(root, directory, identity, check, None, rate, phase='candidate')
                relay = DeepSeekRelay(transport.client, transport.api_key, ledger, funds)
            reply = relay.send('candidate', packet, deadline=deadline)
            return reply.attempt, reply.payload

    return complete


def verified_charge(root: Path, ledger: Path, key: str, hold: dict) -> Budget:
    directory = ledger / 'coordinator' / key
    authority_file = directory / 'authority.json'
    if not authority_file.is_file():
        return Budget()
    identity = read_record(authority_file)['authorization']
    if not re.fullmatch(r'external-[0-9a-f]{32}', identity):
        raise JournalIntegrityError('Invalid development invocation identity')
    plan, approval = open_grant(root)
    invocation = root / 'external-invocations' / identity
    authority = read_record(ledger / 'authorizations' / f'{identity}.json')
    expected = {'authorization': identity, 'purpose': _purpose(hold['digest']), 'task_cap': plan.spec.attempts,
                'invocation_cap': hold['bound']['attempts'], 'approval_reference': approval, 'kind': 'external',
                'task_id': read_task(root)['task_id']}
    if authority != read_record(invocation / 'authorization.json') or any(authority.get(k) != v for k, v in expected.items()):
        raise JournalIntegrityError('Development inference authority differs from its coding job')
    rate = allowance('candidate')
    rows = list((ledger / 'reservations').glob(f'{identity}-*.json'))
    attempts = set()
    usd = Decimal(0)
    for file in rows:
        row = read_record(file)
        attempt = row['attempt_id']
        if (not re.fullmatch(r'[0-9a-f]{32}', attempt) or file.name != f'{identity}-{attempt}.json'
                or row['authorization'] != identity or row['purpose'] != authority['purpose']):
            raise JournalIntegrityError('Development inference reservation differs from its authority')
        attempts.add(attempt)
        usd += _charge_attempt(invocation, directory, row)
    retained = {path.name.split('.', 1)[0] for path in (invocation / 'attempts').glob('*.json')}
    if retained - attempts or len(attempts) > authority['invocation_cap'] or usd > rate.reserve_usd * len(rows):
        raise JournalIntegrityError('Development requests exceed their retained authority')
    return Budget(attempts=len(rows), usd=usd)


def _charge_attempt(invocation: Path, directory: Path, row: dict) -> Decimal:
    attempt = row['attempt_id']
    rate = allowance('candidate')
    receipt = invocation / 'attempts' / f'{attempt}.finished.json'
    if not receipt.is_file():
        return rate.reserve_usd
    finished = read_record(receipt)
    if (read_record(invocation / 'attempts' / f'{attempt}.started.json') != row
            or any(finished.get(key) != row[key] for key in ('attempt_id', 'authorization', 'task_id'))):
        raise JournalIntegrityError('Development response differs from its dispatch record')
    if finished['outcome'] in ('failed', 'uncertain'):
        return rate.reserve_usd
    request = read_record(directory / 'receipts' / f'{attempt}.request.json')
    response = read_record(directory / 'receipts' / f'{attempt}.response.json')
    body = response['body'].encode()
    if (finished['outcome'] != 'completed' or response['stream'] is not False
            or value_digest(request) != row['request_sha256'] or request != constrained_request('candidate', request)
            or sha256(body).hexdigest() != finished['artifact_sha256']):
        raise JournalIntegrityError('Development inference differs from the retained model exchange')
    usage = response_usage(body, stream=False, model=rate.model)
    if (usage.model_dump() != finished['usage'] or usage.input_tokens is None or usage.output_tokens is None
            or usage.input_tokens > rate.input_limit or usage.output_tokens > rate.output_limit
            or not 0 <= (usage.cached_tokens or 0) <= usage.input_tokens):
        raise JournalIntegrityError('Development inference usage differs from the verified request envelope')
    return rate.usd(usage)


def settle(root: Path, job: 'ImplementationJob') -> None:
    policy = job.plan.spec.rsi_study
    campaign = policy.live.campaign if policy and policy.live else None
    if not campaign or not campaign.development_requests or job.kind != 'rsi_implementation':
        return
    key = PREFIX + job.key
    hold = job.directory / 'capacity' / f'{key}.json'
    with locked(job.path / '.development-dispatch.lock'):
        put_record(job.path / 'development-closed.json', {'commitment': job.commitment})
        if hold.is_file():
            ledger = study_ledger(root)
            settle_capacity(root, key, verified_charge(root, ledger, key, read_record(hold)))
