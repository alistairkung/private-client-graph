"""Dispatch one owner-committed RSI implementation against the study ledger."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import re
from subprocess import CalledProcessError
from typing import Literal
from uuid import uuid4

import httpx

from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, locked, put_record, read_record
from private_client_graph.research.live_accounting import (
    authorize_external_invocation, finish_external_attempt, read_task, reserve_external_attempt,
)
from private_client_graph.research.provider import TokenUsage
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.contracts import Digest, ImplementationResult
from private_client_graph.rsi.deepseek_relay import DeepSeekRelay, constrained_request, response_usage
from private_client_graph.rsi.execution import Admission
from private_client_graph.rsi.git_store import _changes, git
from private_client_graph.rsi.implementation import implement
from private_client_graph.rsi.live_authority import Phase, runtime_commitments
from private_client_graph.rsi.scope import scope_problems
from private_client_graph.rsi.test_authority import TrustedTestReceipt, check_baseline, run_trusted_tests

from .authority import (
    REPOSITORY, RSI_IMPLEMENTATION, Budget, StudyPlan, implementation_budget, open_grant, reserve_capacity, settle_capacity,
)
from .rsi_contracts import ImplementationAdmission, RsiImplementationGrant, RsiImplementationOutcome


@dataclass(frozen=True, repr=False)
class ImplementationTransport:
    client: httpx.Client
    api_key: str


def dispatch_implementation(root: Path, directory: Path, plan: StudyPlan, transport: ImplementationTransport,
                            *, protected: Budget, check_dispatch: Callable[[], None]) -> RsiImplementationOutcome:
    grant = plan.spec.rsi_implementation
    if grant is None or 'rsi_live_implementation' not in plan.operations:
        raise ValueError('The owner grant does not authorize live RSI implementation')
    job = directory / RSI_IMPLEMENTATION
    with locked(directory / '.rsi-implementation.lock'):
        if (job / 'result.json').exists():
            return verify_implementation(root, directory, plan)
        if not (job / 'request.json').exists():
            _launch(root, directory, plan, grant, job, transport, protected, check_dispatch)
        return _settle(root, directory, plan)


def implementation_active(directory: Path) -> bool:
    job = directory / RSI_IMPLEMENTATION
    return (job / 'request.json').exists() and not (job / 'result.json').exists()


def reconcile_implementation(root: Path, directory: Path, plan: StudyPlan) -> None:
    with locked(directory / '.rsi-implementation.lock'):
        if implementation_active(directory):
            _settle(root, directory, plan)


def verify_implementation(root: Path, directory: Path, plan: StudyPlan) -> RsiImplementationOutcome:
    job = directory / RSI_IMPLEMENTATION
    outcome = _verified_outcome(root, directory, plan)
    charge = implementation_budget(outcome.reserved_attempts).model_dump(mode='json')
    if (read_record(directory / 'settled' / f'{RSI_IMPLEMENTATION}.json') != charge
            or read_record(job / 'result.json') != outcome.model_dump(mode='json')):
        raise JournalIntegrityError('RSI implementation result or settlement differs from its reservations')
    return outcome


def _launch(root: Path, directory: Path, plan: StudyPlan, grant: RsiImplementationGrant, job: Path,
            transport: ImplementationTransport, protected: Budget, check_dispatch: Callable[[], None]) -> None:
    check_dispatch()
    if (directory / 'terminal.json').exists():
        raise ValueError('This RSI implementation can no longer be dispatched')
    _check_inputs(grant, plan)
    authority = reserve_capacity(root, RSI_IMPLEMENTATION, _commitment(plan), implementation_budget(grant.attempts),
                                 protected=protected, kind='rsi_implementation')
    if not (job / 'authority.json').exists():
        binding = authorize_external_invocation(root, purpose=_purpose(plan), task_cap=authority.task_cap,
            invocation_cap=grant.attempts, approval_reference=authority.approval_reference)
        put_record(job / 'authority.json', {'authorization': binding['authorization']})
    authorization, _ = _verified_authority(root, directory, plan, grant, job)
    relay = DeepSeekRelay(transport.client, transport.api_key,
                         _ImplementationLedger(root, job, authorization, check_dispatch))
    put_record(job / 'request.json', _request_record(plan))

    def complete(body: dict, deadline: float) -> tuple[str, bytes]:
        reply = relay.send('coding', body, deadline=deadline)
        return reply.attempt, reply.payload

    check_dispatch()
    result = implement(grant.repository, job / 'implementation', f'sha256:{grant.image}', grant.request, [], live=complete)
    _retain_seal(plan, grant, job, result)


def _settle(root: Path, directory: Path, plan: StudyPlan) -> RsiImplementationOutcome:
    outcome = _verified_outcome(root, directory, plan)
    settle_capacity(root, RSI_IMPLEMENTATION, implementation_budget(outcome.reserved_attempts))
    put_record(directory / RSI_IMPLEMENTATION / 'result.json', outcome.model_dump(mode='json'))
    return outcome


def _check_inputs(grant: RsiImplementationGrant, plan: StudyPlan) -> None:
    if plan.rsi_runtime != runtime_commitments():
        raise ValueError('The approved RSI runtime differs from the active implementation code')
    if grant.test_authority is None:
        raise ValueError('Native RSI implementation requires precommitted trusted test authority')
    repository = grant.repository
    location = repository.resolve()
    trusted = REPOSITORY.resolve()
    if repository.is_symlink() or location.is_relative_to(trusted) or trusted.is_relative_to(location):
        raise ValueError('Live RSI requires a separate owner-approved candidate repository')
    try:
        checkout = Path(git(repository, 'rev-parse', '--show-toplevel').decode().strip())
        git_directory = Path(git(repository, 'rev-parse', '--path-format=absolute', '--git-common-dir').decode().strip())
        tree = git(repository, 'rev-parse', f'{grant.request.parent}^{{tree}}').decode().strip()
        remotes = git(repository, 'remote')
        check_baseline(repository, grant.test_authority)
    except CalledProcessError:
        raise ValueError('The owner-approved candidate checkout or parent is unavailable') from None
    if checkout != location or git_directory != location / '.git' or (location / '.git').is_symlink() or remotes:
        raise ValueError('Live RSI requires an independent candidate checkout without remotes')
    if tree != grant.parent_tree:
        raise ValueError('The candidate repository differs from the approved parent tree')


def _commitment(plan: StudyPlan) -> str:
    return value_digest([plan.digest, RSI_IMPLEMENTATION])


def _purpose(plan: StudyPlan) -> str:
    return f'Coordinator RSI implementation {_commitment(plan)}'


def _request_record(plan: StudyPlan) -> dict:
    return {'stage': 'implementation', 'commitment': _commitment(plan)}


def _verified_outcome(root: Path, directory: Path, plan: StudyPlan) -> RsiImplementationOutcome:
    grant = plan.spec.rsi_implementation
    if grant is None or 'rsi_live_implementation' not in plan.operations:
        raise JournalIntegrityError('RSI implementation receipts require the original owner grant')
    job = directory / RSI_IMPLEMENTATION
    expected = {'grant': plan.digest, 'digest': _commitment(plan), 'kind': 'rsi_implementation',
                'bound': implementation_budget(grant.attempts).model_dump(mode='json')}
    hold = read_record(directory / 'capacity' / f'{RSI_IMPLEMENTATION}.json')
    if read_record(job / 'request.json') != _request_record(plan) or any(hold.get(k) != v for k, v in expected.items()):
        raise JournalIntegrityError('RSI implementation request differs from the shared grant commitment')
    attempts, completed = _verified_reservations(root, directory, plan, grant, job)
    seal = job / 'seal.json'
    admission = _verified_seal(grant, job, completed, _commitment(plan)) if seal.exists() else None
    return RsiImplementationOutcome(state='sealed' if admission else 'interrupted', implementation=admission,
        reserved_attempts=attempts, maximum_reserved_usd=implementation_budget(attempts).usd)


def _verified_reservations(root: Path, directory: Path, plan: StudyPlan, grant: RsiImplementationGrant,
                           job: Path) -> tuple[int, dict[str, dict]]:
    authorization, invocation = _verified_authority(root, directory, plan, grant, job)
    paths = tuple((directory.parent / 'reservations').glob(f'{authorization}-*.json'))
    if len(paths) > grant.attempts:
        raise JournalIntegrityError('RSI coding reservations exceed the approved invocation')
    completed = {}
    reserved_ids = set()
    for path in paths:
        reservation = read_record(path)
        attempt = reservation['attempt_id']
        if (not isinstance(attempt, str) or re.fullmatch(r'[0-9a-f]{32}', attempt) is None
                or path.name != f'{authorization}-{attempt}.json' or reservation['authorization'] != authorization
                or reservation['purpose'] != _purpose(plan)):
            raise JournalIntegrityError('RSI reservation differs from the authorized invocation')
        reserved_ids.add(attempt)
        finished = invocation / 'attempts' / f'{attempt}.finished.json'
        if finished.exists():
            packet = _verify_completion(job, invocation, reservation, read_record(finished))
            if packet is not None:
                completed[attempt] = packet
    local_ids = {path.name.split('.', 1)[0] for path in (invocation / 'attempts').glob('*.json')}
    if local_ids - reserved_ids:
        raise JournalIntegrityError('An RSI coding receipt has no shared reservation')
    return len(paths), completed


def _verified_authority(root: Path, directory: Path, plan: StudyPlan, grant: RsiImplementationGrant,
                        job: Path) -> tuple[str, Path]:
    authorization = read_record(job / 'authority.json')['authorization']
    if not isinstance(authorization, str) or re.fullmatch(r'external-[0-9a-f]{32}', authorization) is None:
        raise JournalIntegrityError('Invalid RSI implementation authorization identity')
    _, approval = open_grant(root)
    invocation = root / 'external-invocations' / authorization
    expected = {'authorization': authorization, 'purpose': _purpose(plan), 'task_cap': plan.spec.attempts,
                'invocation_cap': grant.attempts, 'approval_reference': approval, 'kind': 'external',
                'task_id': read_task(root)['task_id']}
    authority = read_record(directory.parent / 'authorizations' / f'{authorization}.json')
    if (read_record(invocation / 'authorization.json') != authority
            or any(authority.get(key) != value for key, value in expected.items())):
        raise JournalIntegrityError('RSI implementation authority differs from the owner grant')
    return authorization, invocation


def _verify_completion(job: Path, invocation: Path, reservation: dict, finished: dict) -> dict | None:
    attempt = reservation['attempt_id']
    started = read_record(invocation / 'attempts' / f'{attempt}.started.json')
    identity = ('attempt_id', 'authorization', 'task_id')
    if started != reservation or any(finished.get(key) != reservation[key] for key in identity):
        raise JournalIntegrityError('RSI provider completion differs from its shared attempt')
    if finished['outcome'] != 'completed':
        if finished['outcome'] not in ('failed', 'uncertain'):
            raise JournalIntegrityError('Unknown RSI provider completion outcome')
        return None
    packet = read_record(job / 'receipts' / f'{attempt}.request.json')
    response = read_record(job / 'receipts' / f'{attempt}.response.json')
    payload = response['body'].encode()
    if (response['stream'] is not True or finished.get('artifact_sha256') != checksum(payload)
            or reservation.get('request_sha256') != value_digest(packet)
            or not packet.get('stream') or constrained_request('coding', packet) != packet
            or finished.get('usage') != response_usage(payload, stream=True, model=packet['model']).model_dump()):
        raise JournalIntegrityError('RSI provider completion differs from its retained request or response')
    return packet


def _retain_seal(plan: StudyPlan, grant: RsiImplementationGrant, job: Path,
                 result: ImplementationResult) -> None:
    authority = grant.test_authority
    assert authority is not None
    seal = {'attempt': result.attempt}
    if _eligible_for_trusted_tests(result):
        commitment = _commitment(plan)
        target = _test_target(grant.repository, result)
        tests = run_trusted_tests(grant.repository, authority, commitment, target)
        tests.admitted(authority, commitment, target)
        document = tests.model_dump(mode='json')
        put_record(job / 'trusted-tests.json', document)
        seal['trusted_tests'] = value_digest(document)
    put_record(job / 'seal.json', seal)


def _eligible_for_trusted_tests(outcome: ImplementationResult) -> bool:
    return outcome.tests is not None and outcome.disposition in ('passed', 'tests_failed', 'timed_out')


def _test_target(repository: Path, outcome: ImplementationResult) -> Admission:
    tree = git(repository, 'rev-parse', f'{outcome.candidate}^{{tree}}').decode().strip()
    return Admission(candidate=outcome.candidate, parent=outcome.parent, tree=tree,
                     image=outcome.image, implementation_attempt=outcome.attempt)


def _verified_seal(grant: RsiImplementationGrant, job: Path, completed: dict[str, dict],
                   commitment: Digest) -> ImplementationAdmission:
    seal = read_record(job / 'seal.json')
    attempt = seal['attempt']
    if not isinstance(attempt, str) or re.fullmatch(r'[0-9a-f]{32}', attempt) is None:
        raise JournalIntegrityError('Invalid implementation attempt identity')
    receipts = job / 'implementation' / attempt
    request = read_record(receipts / 'request.json')
    outcome = ImplementationResult.model_validate(read_record(receipts / 'result.json'))
    repository = grant.repository
    candidate = git(repository, 'rev-parse', f'refs/rsi/attempts/{attempt}').decode().strip()
    parents = git(repository, 'rev-list', '--parents', '-n', '1', candidate).decode().split()
    changes = _changes(repository, grant.request.parent, candidate)
    if (request != grant.request.model_dump(mode='json') or outcome.attempt != attempt
            or outcome.candidate != candidate or outcome.parent != grant.request.parent
            or parents != [candidate, grant.request.parent] or outcome.changed_files != changes
            or outcome.image != grant.image or outcome.substituted_calls or outcome.expenditure_usd is not None):
        raise JournalIntegrityError('RSI implementation differs from its authorized request or Git seal')
    eligible = _eligible_for_trusted_tests(outcome)
    require_complete = eligible if grant.test_authority else outcome.disposition == 'passed'
    _verify_coding_exchanges(outcome, read_record(receipts / 'coding.json')['requests'], completed,
                             require_complete=require_complete)
    target = _test_target(repository, outcome)
    if grant.test_authority is None:
        return _historical_admission(grant, outcome, request, target, seal)
    if eligible and scope_problems(repository, grant.request, candidate, changes):
        raise JournalIntegrityError('RSI trusted tests require the approved modification scope')
    trusted_tests, passed = _verify_tests(grant, job, seal, commitment, target, eligible)
    disposition = outcome.disposition
    if eligible:
        disposition = 'passed' if passed else 'tests_failed'
    return ImplementationAdmission(
        commitment=value_digest([request, outcome.model_dump(mode='json'), trusted_tests]),
        candidate=candidate, parent=outcome.parent, tree=target.tree, disposition=disposition,
        development_disposition=outcome.disposition, trusted_tests=trusted_tests,
    )


def _historical_admission(grant: RsiImplementationGrant, outcome: ImplementationResult, request: dict,
                          target: Admission, seal: dict) -> ImplementationAdmission:
    if (set(seal) != {'attempt'} or (outcome.disposition == 'passed'
            and (scope_problems(grant.repository, grant.request, target.candidate, outcome.changed_files)
                 or outcome.tests is None or outcome.tests.exit_code != 0))):
        raise JournalIntegrityError('Historical RSI implementation differs from its retained admission')
    return ImplementationAdmission(commitment=value_digest([request, outcome.model_dump(mode='json')]),
        candidate=target.candidate, parent=outcome.parent, tree=target.tree, disposition=outcome.disposition)


def _verify_tests(grant: RsiImplementationGrant, job: Path, seal: dict, commitment: Digest,
                  target: Admission, eligible: bool) -> tuple[Digest | None, bool]:
    path = job / 'trusted-tests.json'
    if not eligible:
        if set(seal) != {'attempt'} or path.exists():
            raise JournalIntegrityError('Ineligible RSI implementation carries trusted tests')
        return None, False
    if set(seal) != {'attempt', 'trusted_tests'} or path.is_symlink() or not path.is_file():
        raise JournalIntegrityError('RSI implementation is missing committed trusted tests')
    authority = grant.test_authority
    assert authority is not None
    try:
        document = read_record(path)
        tests = TrustedTestReceipt.model_validate(document)
    except (ValueError, OSError) as error:
        raise JournalIntegrityError('Retained trusted tests could not be read') from error
    digest = value_digest(document)
    if seal['trusted_tests'] != digest:
        raise JournalIntegrityError('Retained trusted tests differ from the RSI seal')
    try:
        check_baseline(grant.repository, authority)
        return digest, tests.admitted(authority, commitment, target)
    except (ValueError, CalledProcessError) as error:
        raise JournalIntegrityError('Retained trusted tests differ from the committed authority') from error


def _verify_coding_exchanges(outcome: ImplementationResult, requests: list[dict],
                             completed: dict[str, dict], *, require_complete: bool) -> None:
    coding = {row['attempt']: constrained_request('coding', row['body']) for row in requests if row['permitted']}
    if (sum(row['permitted'] for row in requests) != len(coding) or outcome.paid_calls != len(coding)
            or any(completed.get(key) != packet for key, packet in coding.items())):
        raise JournalIntegrityError('RSI coding exchanges differ from authorized delivery')
    if require_complete and (len(outcome.sessions) != 1 or not coding or coding != completed
                             or any(not row['permitted'] for row in requests)):
        raise JournalIntegrityError('Passing RSI implementation lacks verified coding exchanges')


@dataclass(frozen=True)
class _ImplementationLedger:
    study: Path
    root: Path
    authorization: str
    check_dispatch: Callable[[], None]

    def serial_dispatch(self):
        return locked(self.root / '.relay.lock')

    def reserve(self, phase: Phase, request: dict) -> str:
        self.check_dispatch()
        if phase != 'coding' or (self.root / 'stop.json').exists():
            raise BudgetExceeded('The approved RSI implementation is closed')
        attempt = uuid4().hex
        if not reserve_external_attempt(self.study, authorization=self.authorization, attempt_id=attempt,
                                        request_sha256=value_digest(request)):
            raise JournalIntegrityError('An RSI coding attempt cannot be reissued')
        put_record(self.root / 'receipts' / f'{attempt}.request.json', request)
        self.check_dispatch()
        return attempt

    def finish(self, phase: Phase, attempt: str, *, outcome: Literal['completed', 'failed', 'uncertain'],
               usage: TokenUsage | None = None, response_sha256: str | None = None) -> None:
        finish_external_attempt(self.study, authorization=self.authorization, attempt_id=attempt,
                                outcome=outcome, usage=usage, artifact_sha256=response_sha256)

    def stop(self, reason: str) -> None:
        put_record(self.root / 'stop.json', {'reason': reason})
