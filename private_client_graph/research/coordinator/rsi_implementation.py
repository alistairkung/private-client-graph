"""Dispatch a committed RSI implementation against the study ledger."""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import re
from subprocess import CalledProcessError
from typing import Any, Literal
from uuid import uuid4

import httpx

from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, locked, put_record, read_record
from private_client_graph.research.live_accounting import (
    authorize_external_invocation, finish_external_attempt, read_task, reserve_external_attempt,
)
from private_client_graph.research.provider import TokenUsage
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.provider_funding import funds_for
from private_client_graph.rsi import openrouter_coding
from private_client_graph.rsi.coding_progress import EnforcedCodingProgress
from private_client_graph.rsi.contracts import (
    CodingProfile, Digest, FRONTIER_CODING_MODEL, ImplementationRequest, ImplementationResult, ImplementationRfi, RfiDecision,
)
from private_client_graph.rsi.deepseek_relay import ProviderRelay, CodingContextOverflow, constrained_request, response_usage
from private_client_graph.rsi.execution import Admission
from private_client_graph.rsi.git_store import _changes, git
from private_client_graph.rsi.implementation import implement
from private_client_graph.rsi.live_authority import Allowance, allowance
from private_client_graph.rsi.rfi import reported_architecture_findings, reported_rfis
from private_client_graph.rsi.opencode import NativeCodingAuthority, coding_progress
from private_client_graph.rsi.opencode_delivery import enforce_tools
from private_client_graph.rsi.live_authority import Phase, runtime_commitments
from private_client_graph.rsi.sandbox import resolve_image
from private_client_graph.rsi.scope import scope_problems
from private_client_graph.rsi.test_authority import AcceptanceScenario, TrustedTestReceipt, check_baseline, run_trusted_tests

from .authority import (
    REPOSITORY, RSI_IMPLEMENTATION, Budget, ProviderLimits, StudyPlan, implementation_budget, open_grant, reserve_capacity, settle_capacity,
)
from .rsi_contracts import ArchitectureReport, ImplementationAdmission, Intervention, RsiImplementationGrant, RsiImplementationOutcome


RfiHandler = Callable[[ImplementationRfi, str], RfiDecision | None]


@dataclass(frozen=True, repr=False)
class ImplementationTransport:
    client: httpx.Client
    api_key: str
    acceptance: Callable[[Intervention], dict[str, AcceptanceScenario]] | None = None
    openrouter_key: str = ''


@dataclass(frozen=True)
class ImplementationJob:
    directory: Path
    plan: StudyPlan
    key: str
    grant: RsiImplementationGrant

    @property
    def path(self) -> Path:
        return self.directory / self.key

    @property
    def commitment(self) -> str:
        if self.key == RSI_IMPLEMENTATION:
            return value_digest([self.plan.digest, self.key])
        return value_digest([self.plan.digest, self.key, self.grant.model_dump(mode='json')])

    @property
    def dollar_hold(self) -> Decimal | None:
        study = self.plan.spec.rsi_study
        terms = study.collaboration if study else None
        if terms is None:
            return None
        return terms.investigation_usd if self.grant.request.investigation else terms.coding_usd

    @property
    def hold(self) -> Budget:
        if self.dollar_hold is not None:
            return Budget(attempts=self.grant.attempts, usd=self.dollar_hold)
        return implementation_budget(self.grant.attempts, self.grant.request.coding_profile)

    @property
    def kind(self) -> Literal['rsi_implementation', 'rsi_investigation']:
        return 'rsi_investigation' if self.grant.request.investigation else 'rsi_implementation'

    @property
    def purpose(self) -> str:
        name = 'investigation' if self.grant.request.investigation else 'implementation'
        return f'Coordinator RSI {name} {self.commitment}'

    @property
    def request_record(self) -> dict:
        stage = 'investigation' if self.grant.request.investigation else 'implementation'
        return {'stage': stage, 'commitment': self.commitment}


def implementation_job(directory: Path, plan: StudyPlan, key: str = RSI_IMPLEMENTATION) -> ImplementationJob:
    if key == RSI_IMPLEMENTATION:
        grant = plan.spec.rsi_implementation
        if grant is None or 'rsi_live_implementation' not in plan.operations:
            raise ValueError('The owner grant does not authorize live RSI implementation')
    else:
        if plan.spec.rsi_study is None or not key.startswith((f'{RSI_IMPLEMENTATION}-', 'rsi-investigation-')):
            raise ValueError('The owner grant does not authorize this RSI operation')
        grant = RsiImplementationGrant.model_validate(read_record(directory / key / 'grant.json'))
        if grant.request.investigation != key.startswith('rsi-investigation-'):
            raise JournalIntegrityError('Architecture inquiry and treatment authority are distinct')
    return ImplementationJob(directory, plan, key, grant)


def dispatch_implementation(root: Path, directory: Path, plan: StudyPlan, transport: ImplementationTransport,
                            *, protected: Budget, check_dispatch: Callable[[], None],
                            key: str = RSI_IMPLEMENTATION,
                            protected_providers: ProviderLimits | None = None,
                            research_feedback: RfiHandler | None = None) -> RsiImplementationOutcome:
    job = implementation_job(directory, plan, key)
    with locked(directory / '.rsi-implementation.lock'):
        if (job.path / 'result.json').exists():
            return verify_implementation(root, directory, plan, key=key)
        if not (job.path / 'request.json').exists():
            _launch(root, job, transport, protected, check_dispatch, protected_providers, research_feedback)
        return _settle(root, job)


def implementation_active(directory: Path, key: str = RSI_IMPLEMENTATION) -> bool:
    job = directory / key
    return (job / 'request.json').exists() and not (job / 'result.json').exists()


def reconcile_implementation(root: Path, directory: Path, plan: StudyPlan, *, key: str = RSI_IMPLEMENTATION) -> None:
    with locked(directory / '.rsi-implementation.lock'):
        if implementation_active(directory, key):
            _settle(root, implementation_job(directory, plan, key))


def verify_implementation(root: Path, directory: Path, plan: StudyPlan, *,
                          key: str = RSI_IMPLEMENTATION) -> RsiImplementationOutcome:
    job = implementation_job(directory, plan, key)
    outcome = _verified_outcome(root, job)
    charge = _outcome_charge(outcome).model_dump(mode='json')
    if (read_record(directory / 'settled' / f'{job.key}.json') != charge
            or read_record(job.path / 'result.json') != outcome.model_dump(mode='json')):
        raise JournalIntegrityError('RSI implementation result or settlement differs from its reservations')
    return outcome


def coding_status(root: Path, directory: Path, plan: StudyPlan, key: str) -> dict:
    job = implementation_job(directory, plan, key)
    binding = job.path / 'authority.json'
    attempts: list[dict] = []
    settled = {'completed': 0, 'failed': 0, 'uncertain': 0}
    if binding.exists():
        identity, invocation = _verified_authority(root, job)
        attempts = sorted(
            (read_record(path) for path in (directory.parent / 'reservations').glob(f'{identity}-*.json')),
            key=lambda row: (row['created_at'], row['attempt_id']),
        )
        for row in attempts:
            finished = invocation / 'attempts' / f"{row['attempt_id']}.finished.json"
            if finished.exists():
                settled[read_record(finished)['outcome']] += 1
    record = job.path / 'result.json'
    active = implementation_active(directory, key)
    status: dict[str, Any] = {'operation': key, 'profile': job.grant.request.coding_profile,
              'state': 'settled' if record.exists() else 'running' if active else 'prepared',
              'requests': {'limit': job.grant.attempts, 'reserved': len(attempts), **settled,
                           'unsettled': len(attempts) - sum(settled.values()),
                           'remaining': job.grant.attempts - len(attempts)}}
    if _frontier_model(job.grant.request):
        status['model'] = _frontier_model(job.grant.request)
    if job.dollar_hold is not None and (job.path / 'request.json').exists():
        charge, _ = _verified_reservations(root, job)
        status['financial_authority'] = {'hold_usd': str(job.dollar_hold),
            'charged_or_in_flight_usd': str(charge.usd),
            'remaining_usd': str(job.dollar_hold - charge.usd)}
    if job.grant.request.harness == 'deep-agents':
        status['harness'] = 'deep-agents'
        seal = job.path / 'seal.json'
        if seal.exists():
            coding = job.path / 'implementation' / read_record(seal)['attempt'] / 'coding.json'
            requests = read_record(coding)['requests']
            status['progress'] = {
                'last_workspace_revision': next((row.get('workspace_revision') for row in reversed(requests)
                                                 if row['permitted']), None),
                'compactions': sum(row.get('sdk_phase') == 'compact' and row['permitted'] for row in requests),
            }
    elif job.grant.request.coding_profile == 'progress-v2':
        status['progress'] = _coding_progress_status(job, attempts)
    return status


def _coding_progress_status(job: ImplementationJob, attempts: list[dict]) -> dict:
    seal = job.path / 'seal.json'
    if seal.exists():
        coding = job.path / 'implementation' / read_record(seal)['attempt'] / 'coding.json'
        observations = [row['progress'] for row in read_record(coding)['requests'] if 'progress' in row]
        return {'last_observation': observations[-1] if observations else None,
                'off_menu_responses_denied': sum(row.get('tool_action_blocked', False) for row in observations),
                'local_compactions': sum(row['phase'] == 'local_compact' for row in observations)}
    for row in reversed(attempts):
        receipt = job.path / 'receipts' / f"{row['attempt_id']}.request.json"
        if not receipt.exists():
            continue
        packet = read_record(receipt)
        if row.get('request_sha256') != value_digest(packet):
            raise JournalIntegrityError('Coding status request differs from the reserved packet')
        match = re.search(
            r'\n\nCoding phase (compact|close|explore|edit|verify|correct)\. '
            r'Authorized coding requests after this request: (\d+)\. '
            r'An edit attempt was observed: (True|False)\. Workspace changed: (True|False)\.',
            packet['messages'][0]['content'],
        )
        if match is not None:
            return {'last_observation': {'phase': match[1], 'requests_remaining_after': int(match[2]),
                                        'edit_attempt_observed': match[3] == 'True',
                                        'workspace_changed': match[4] == 'True'}}
    return {'last_observation': None}


def _launch(root: Path, job: ImplementationJob, transport: ImplementationTransport,
            protected: Budget, check_dispatch: Callable[[], None],
            protected_providers: ProviderLimits | None, research_feedback: RfiHandler | None) -> None:
    check_dispatch()
    if (job.directory / 'terminal.json').exists():
        raise ValueError('This RSI implementation can no longer be dispatched')
    grant = job.grant
    check_implementation_inputs(grant, job.plan)
    authority = reserve_capacity(root, job.key, job.commitment, job.hold,
                                 protected=protected, kind=job.kind, protected_providers=protected_providers)
    if not (job.path / 'authority.json').exists():
        binding = authorize_external_invocation(root, purpose=job.purpose, task_cap=authority.task_cap,
            invocation_cap=grant.attempts, approval_reference=authority.approval_reference)
        put_record(job.path / 'authority.json', {'authorization': binding['authorization']})
    authorization, _ = _verified_authority(root, job)
    model = _frontier_model(grant.request)
    credential = transport.openrouter_key if model else transport.api_key
    ledger = _ImplementationLedger(root, job.path, authorization, check_dispatch, grant.request.coding_profile,
                                   rate=_coding_rate(grant.request), dollar_hold=job.dollar_hold)
    relay = ProviderRelay(transport.client, credential, ledger, funds=funds_for(root), coding_model=model)
    put_record(job.path / 'request.json', job.request_record)

    latest_attempt: str | None = None

    def complete(body: dict, deadline: float) -> tuple[str, bytes]:
        nonlocal latest_attempt
        reply = relay.send('coding', body, deadline=deadline)
        latest_attempt = reply.attempt
        return reply.attempt, reply.payload

    def ask(rfi: ImplementationRfi) -> RfiDecision | None:
        if latest_attempt is None or research_feedback is None:
            raise JournalIntegrityError('An implementation RFI requires a settled coding response')
        return research_feedback(rfi, latest_attempt)

    check_dispatch()
    from .rsi_development import completion

    development = completion(root, job, transport, protected, protected_providers, check_dispatch)
    result = implement(grant.repository, job.path / 'implementation', f'sha256:{grant.image}', grant.request, [],
                       live=complete, ask_research=ask if research_feedback is not None else None,
                       **({'development': development} if development is not None else {}))
    _retain_seal(job, result)


def _settle(root: Path, job: ImplementationJob) -> RsiImplementationOutcome:
    from .rsi_development import settle

    settle(root, job)
    # A sandbox can exit before its owner-side HTTP worker has joined. Wait for
    # that worker's receipt before freezing the immutable operation settlement.
    with locked(job.path / '.relay.lock'):
        outcome = _verified_outcome(root, job)
        settle_capacity(root, job.key, _outcome_charge(outcome))
        put_record(job.path / 'result.json', outcome.model_dump(mode='json'))
    return outcome


def check_implementation_inputs(grant: RsiImplementationGrant, plan: StudyPlan) -> None:
    if plan.rsi_runtime != runtime_commitments():
        raise ValueError('The approved RSI runtime differs from the active implementation code')
    if grant.test_authority is None and not grant.request.investigation:
        raise ValueError('Native RSI implementation requires precommitted trusted test authority')
    if grant.request.harness == 'deep-agents':
        try:
            sdk = version('deepagents')
        except PackageNotFoundError:
            sdk = None
        if sdk != '0.7.20':
            raise ValueError('Install the locked rsi-sdk extra to use Deep Agents 0.7.20')
    if plan.spec.coding_only_root and resolve_image(f'sha256:{grant.image}') != f'sha256:{grant.image}':
        raise ValueError('The coding-only worker image differs from the frozen digest')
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
        if grant.test_authority is not None:
            check_baseline(repository, grant.test_authority)
    except CalledProcessError:
        raise ValueError('The owner-approved candidate checkout or parent is unavailable') from None
    if checkout != location or git_directory != location / '.git' or (location / '.git').is_symlink() or remotes:
        raise ValueError('Live RSI requires an independent candidate checkout without remotes')
    if tree != grant.parent_tree:
        raise ValueError('The candidate repository differs from the approved parent tree')


def _verified_outcome(root: Path, job: ImplementationJob) -> RsiImplementationOutcome:
    expected = {'grant': job.plan.digest, 'digest': job.commitment, 'kind': job.kind,
                'bound': job.hold.model_dump(mode='json')}
    hold = read_record(job.directory / 'capacity' / f'{job.key}.json')
    if read_record(job.path / 'request.json') != job.request_record or any(hold.get(k) != v for k, v in expected.items()):
        raise JournalIntegrityError('RSI implementation request differs from the shared grant commitment')
    charge, completed = _verified_reservations(root, job)
    seal = job.path / 'seal.json'
    admission = _verified_seal(job, completed) if seal.exists() else None
    return RsiImplementationOutcome(state='sealed' if admission else 'interrupted', implementation=admission,
        reserved_attempts=charge.attempts,
        maximum_reserved_usd=(min(job.hold.usd, charge.attempts * _coding_rate(job.grant.request).reserve_usd)),
        settled_usd=charge.usd if job.dollar_hold is not None else None)


def _outcome_charge(outcome: RsiImplementationOutcome) -> Budget:
    usd = outcome.settled_usd if outcome.settled_usd is not None else outcome.maximum_reserved_usd
    return Budget(attempts=outcome.reserved_attempts, usd=usd)


def verified_coding_charge(root: Path, directory: Path, plan: StudyPlan, key: str) -> Budget:
    charge, _ = _verified_reservations(root, implementation_job(directory, plan, key))
    return charge


def _frontier_model(request: ImplementationRequest) -> str | None:
    return FRONTIER_CODING_MODEL if request.model == f'rsi/{FRONTIER_CODING_MODEL}' else None


def _coding_rate(request: ImplementationRequest) -> Allowance:
    return allowance('coding', request.coding_profile, expanded_context=request.expanded_context,
                     coding_model=_frontier_model(request))


def _verified_reservations(root: Path, job: ImplementationJob) -> tuple[Budget, dict[str, dict]]:
    authorization, invocation = _verified_authority(root, job)
    paths = tuple((job.directory.parent / 'reservations').glob(f'{authorization}-*.json'))
    if len(paths) > job.grant.attempts:
        raise JournalIntegrityError('RSI coding reservations exceed the approved invocation')
    completed = {}
    reserved_ids = set()
    rate = _coding_rate(job.grant.request)
    usd = Decimal(0)
    # The in-flight check uses the same chronology and conservative tariff as replay.
    reservations = sorted(((read_record(path), path) for path in paths),
                          key=lambda item: (item[0]['created_at'], item[0]['attempt_id']))
    for reservation, path in reservations:
        attempt = reservation['attempt_id']
        if (not isinstance(attempt, str) or re.fullmatch(r'[0-9a-f]{32}', attempt) is None
                or path.name != f'{authorization}-{attempt}.json' or reservation['authorization'] != authorization
                or reservation['purpose'] != job.purpose):
            raise JournalIntegrityError('RSI reservation differs from the authorized invocation')
        reserved_ids.add(attempt)
        amount = rate.reserve_usd
        if job.dollar_hold is not None and usd + amount > job.dollar_hold:
            raise JournalIntegrityError('A coding dispatch could not have fit its conservative hold')
        finished = invocation / 'attempts' / f'{attempt}.finished.json'
        if finished.exists():
            receipt = read_record(finished)
            verified = _verify_completion(job.path, invocation, reservation, receipt, job.grant.request, rate)
            if verified is not None:
                packet, charge = verified
                completed[attempt] = packet
                if job.dollar_hold is not None:
                    amount = charge if charge is not None else _receipt_charge(TokenUsage.model_validate(receipt['usage']), rate=rate)
        usd += amount
    local_ids = {path.name.split('.', 1)[0] for path in (invocation / 'attempts').glob('*.json')}
    if local_ids - reserved_ids:
        raise JournalIntegrityError('An RSI coding receipt has no shared reservation')
    return Budget(attempts=len(paths), usd=usd), completed


def _verified_authority(root: Path, job: ImplementationJob) -> tuple[str, Path]:
    authorization = read_record(job.path / 'authority.json')['authorization']
    if not isinstance(authorization, str) or re.fullmatch(r'external-[a-f0-9]{32}', authorization) is None:
        raise JournalIntegrityError('Invalid RSI implementation authorization identity')
    _, approval = open_grant(root)
    invocation = root / 'external-invocations' / authorization
    expected = {'authorization': authorization, 'purpose': job.purpose, 'task_cap': job.plan.spec.attempts,
                'invocation_cap': job.grant.attempts, 'approval_reference': approval, 'kind': 'external',
                'task_id': read_task(root)['task_id']}
    authority = read_record(job.directory.parent / 'authorizations' / f'{authorization}.json')
    if (read_record(invocation / 'authorization.json') != authority
            or any(authority.get(key) != value for key, value in expected.items())):
        raise JournalIntegrityError('RSI implementation authority differs from the owner grant')
    return authorization, invocation


def _verify_completion(job: Path, invocation: Path, reservation: dict, finished: dict,
                       request: ImplementationRequest, rate: Allowance) -> tuple[dict, Decimal | None] | None:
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
            or not packet.get('stream') or constrained_request('coding', packet, request.coding_profile,
                                                                expanded_context=request.expanded_context,
                                                                coding_model=_frontier_model(request)) != packet):
        raise JournalIntegrityError('RSI provider completion differs from its retained request or response')
    if _frontier_model(request):
        usage, charge = openrouter_coding.routed_usage(payload, rate, packet['max_tokens'])
    else:
        usage, charge = response_usage(payload, stream=True, model=packet['model']), None
    if finished.get('usage') != usage.model_dump():
        raise JournalIntegrityError('RSI usage differs from its sealed provider response')
    return packet, charge


def _retain_seal(job: ImplementationJob, result: ImplementationResult) -> None:
    grant = job.grant
    authority = grant.test_authority
    seal = {'attempt': result.attempt}
    if _records_trusted_tests(job, result):
        assert authority is not None
        commitment = job.commitment
        target = _test_target(grant.repository, result)
        tests = run_trusted_tests(grant.repository, authority, commitment, target)
        tests.verify_scope(authority, commitment, target)
        document = tests.model_dump(mode='json')
        put_record(job.path / 'trusted-tests.json', document)
        seal['trusted_tests'] = value_digest(document)
    put_record(job.path / 'seal.json', seal)


def _eligible_for_trusted_tests(outcome: ImplementationResult) -> bool:
    return outcome.tests is not None and outcome.disposition in ('passed', 'tests_failed', 'timed_out')


def _records_trusted_tests(job: ImplementationJob, outcome: ImplementationResult) -> bool:
    if _eligible_for_trusted_tests(outcome):
        return True
    policy = job.plan.spec.rsi_study
    return bool(job.grant.test_authority and policy and policy.live and policy.live.measures_failed_diagnostics
                and outcome.changed_files and outcome.disposition in (
                    'timed_out', 'harness_failed', 'specification_unresolved'))


def _test_target(repository: Path, outcome: ImplementationResult) -> Admission:
    tree = git(repository, 'rev-parse', f'{outcome.candidate}^{{tree}}').decode().strip()
    return Admission(candidate=outcome.candidate, parent=outcome.parent, tree=tree,
                     image=outcome.image, implementation_attempt=outcome.attempt)


def _verified_seal(operation: ImplementationJob, completed: dict[str, dict]) -> ImplementationAdmission:
    grant, job, commitment = operation.grant, operation.path, operation.commitment
    seal = read_record(job / 'seal.json')
    attempt = seal['attempt']
    if not isinstance(attempt, str) or re.fullmatch(r'[0-9a-f]{32}', attempt) is None:
        raise JournalIntegrityError('Invalid implementation attempt identity')
    receipts = job / 'implementation' / attempt
    request = read_record(receipts / 'request.json')
    outcome = ImplementationResult.model_validate(read_record(receipts / 'result.json'))
    repository = grant.repository
    if grant.request.investigation:
        return _verified_investigation_report(grant, job, completed, commitment, seal, receipts, outcome, request)
    if outcome.architecture_finding is not None or outcome.disposition == 'findings_reported':
        raise JournalIntegrityError('Architecture findings cannot serve as candidate admission')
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
    exchanges = read_record(receipts / 'coding.json')['requests']
    _verify_coding_exchanges(outcome, exchanges, completed,
                             require_complete=require_complete, request=grant.request, receipt_dir=job / 'receipts')
    target = _test_target(repository, outcome)
    if grant.test_authority is None:
        return _historical_admission(grant, outcome, request, target, seal)
    diagnostics = _records_trusted_tests(operation, outcome)
    if diagnostics and scope_problems(repository, grant.request, candidate, changes):
        raise JournalIntegrityError('RSI trusted tests require the approved modification scope')
    trusted_tests, passed = _verify_tests(grant, job, seal, commitment, target, diagnostics)
    disposition = outcome.disposition
    if eligible:
        disposition = 'passed' if passed else 'tests_failed'
    return ImplementationAdmission(
        commitment=value_digest([request, outcome.model_dump(mode='json'), trusted_tests]),
        candidate=candidate, parent=outcome.parent, tree=target.tree, disposition=disposition,
        development_disposition=outcome.disposition, trusted_tests=trusted_tests,
        context_feedback=_context_feedback(grant, exchanges), blocker=outcome.blocker, rfi=outcome.rfi,
    )


def _verified_investigation_report(grant: RsiImplementationGrant, job: Path, completed: dict[str, dict],
                                   commitment: Digest, seal: dict, receipts: Path, result: ImplementationResult,
                                   request: dict) -> ImplementationAdmission:
    parent = grant.request.parent
    if (set(seal) != {'attempt'} or result.attempt != seal['attempt'] or result.parent != parent
            or result.candidate != parent or result.changed_files or result.tests is not None
            or result.image != grant.image or result.substituted_calls or result.expenditure_usd is not None
            or request != grant.request.model_dump(mode='json')):
        raise JournalIntegrityError('Read-only architecture report differs from its sealed scope')
    receipt_dir = job / 'receipts'
    reportable = result.disposition == 'findings_reported'
    _verify_coding_exchanges(result, read_record(receipts / 'coding.json')['requests'], completed,
                             require_complete=reportable or result.rfi is not None,
                             request=grant.request, receipt_dir=receipt_dir)
    report = _architecture_report(grant, result, completed, receipt_dir) if reportable else None
    if result.rfi is not None and not any(
            result.rfi in reported_rfis(read_record(receipt_dir / f'{attempt}.response.json')['body'], grant.request.harness)
            for attempt in completed):
        raise JournalIntegrityError('Architecture observations must be bound to the verified worker response')
    return ImplementationAdmission(commitment=value_digest([request, result.model_dump(mode='json'), commitment]),
                                   candidate=parent, parent=parent, tree=grant.parent_tree,
                                   disposition=result.disposition, rfi=result.rfi, architecture_report=report)


def _architecture_report(grant: RsiImplementationGrant, result: ImplementationResult,
                         completed: dict[str, dict], receipt_dir: Path) -> ArchitectureReport:
    finding = result.architecture_finding
    if finding is None or result.rfi is not None:
        raise JournalIntegrityError('Architecture result is missing its distinct advisory finding')
    harness = grant.request.harness
    candidates = tuple(reversed(completed))
    if harness == 'opencode':
        candidates = candidates[:1]
    for attempt in candidates:
        body = read_record(receipt_dir / f'{attempt}.response.json')['body']
        if finding in reported_architecture_findings(body, harness):
            return ArchitectureReport(finding=finding, provider_attempt=attempt, response_sha256=checksum(body.encode()))
    raise JournalIntegrityError('Architecture finding does not match a verified worker response')


def _context_feedback(grant: RsiImplementationGrant, exchanges: list[dict]) -> str | None:
    profile = grant.request.coding_profile
    if profile is not None:
        for row in exchanges:
            if not row['permitted'] and row.get('denial', '').startswith('Coding context exceeds'):
                try:
                    constrained_request('coding', row['body'], profile)
                except BudgetExceeded as error:
                    if str(error) == row['denial']:
                        return str(error)
    if profile == 'progress-v2' and any(row.get('progress', {}).get('tool_action_blocked') for row in exchanges):
        return ('The coding execution gate refused off-phase tool actions. Use the permitted tools for one '
                'focused edit to the original commitment, then verify the diff.')
    return None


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
                             completed: dict[str, dict], *, require_complete: bool,
                             request: ImplementationRequest, receipt_dir: Path) -> None:
    profile = request.coding_profile
    progress = coding_progress(request) if request.harness == 'opencode' else None
    coding = {}
    recovering = False
    for row in requests:
        native = progress if isinstance(progress, NativeCodingAuthority) else None
        if native and request.expanded_context:
            native.research_note = row.get('research_note', '')
        byte_recovery = row.get('byte_recovery', False)
        if byte_recovery is not False and (byte_recovery is not True or not native or not recovering
                                          or _frontier_model(request) is None):
            raise JournalIntegrityError('Coding byte recovery has no preceding transport overflow')
        if request.expanded_context and row.get('context_overflow') and not row['permitted']:
            body = native.prepare(row['body'], byte_recovery=byte_recovery) if native else row['body']
            _verify_overflow(row, body, profile, _frontier_model(request))
            if native:
                native.remaining += 1
                recovering = True
            continue
        if native and not row['permitted']:
            break
        if isinstance(progress, EnforcedCodingProgress):
            if not row['permitted']:
                break
            observed = row.get('progress', {})
            if 'workspace_revision' not in observed:
                raise JournalIntegrityError('Coding exchange lacks its workspace observation')
            revision = observed['workspace_revision']
            if revision is not None and (not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{64}', revision)):
                raise JournalIntegrityError('Coding exchange has an invalid workspace observation')
            body, expected = progress.prepare(row['body'], revision)
            if any(observed.get(key) != value for key, value in expected.items()):
                raise JournalIntegrityError('Coding phase differs from its retained request and workspace observation')
            if expected['phase'] == 'local_compact':
                if 'attempt' in row:
                    raise JournalIntegrityError('Local coding compaction cannot carry a paid receipt')
                continue
            if row['attempt'] not in completed:
                raise JournalIntegrityError('Coding delivery has no verified provider completion')
            payload = read_record(receipt_dir / f"{row['attempt']}.response.json")['body'].encode()
            try:
                _, blocked = enforce_tools(payload, body['tools'], expected['phase'])
            except (ValueError, KeyError, TypeError) as error:
                if not observed.get('delivery_failed') or require_complete:
                    raise JournalIntegrityError('Invalid coding response differs from retained delivery') from error
            else:
                if observed.get('delivery_failed') or observed.get('tool_action_blocked') is not blocked:
                    raise JournalIntegrityError('Coding tool enforcement differs from retained delivery')
        elif native:
            body = native.prepare(row['body'], byte_recovery=byte_recovery)
            if body.get('tools'):
                recovering = False
        else:
            body = progress.prepare(row['body']) if progress is not None else row['body']
        if row['permitted']:
            coding[row['attempt']] = constrained_request('coding', body, profile,
                                                           expanded_context=request.expanded_context,
                                                           coding_model=_frontier_model(request))
    if request.harness == 'deep-agents' and any(
            row.get('sdk_phase') != ('coding' if row['body'].get('tools') else 'compact')
            for row in requests if row['permitted']):
        raise JournalIntegrityError('Deep Agents exchanges lack their retained coding or compaction phase')
    delivered = sum(row['permitted'] and (profile != 'progress-v2' or
                    row.get('progress', {}).get('phase') != 'local_compact') for row in requests)
    if (delivered != len(coding) or outcome.paid_calls != len(coding)
            or any(completed.get(key) != packet for key, packet in coding.items())):
        raise JournalIntegrityError('RSI coding exchanges differ from authorized delivery')
    if require_complete and (len(outcome.sessions) != 1 or not coding or coding != completed
                             or any(not row['permitted'] and not row.get('context_overflow') for row in requests)):
        raise JournalIntegrityError('Passing RSI implementation lacks verified coding exchanges')


def _verify_overflow(row: dict, body: dict, profile: CodingProfile | None, model: str | None) -> None:
    try:
        constrained_request('coding', body, profile, expanded_context=True, coding_model=model)
    except CodingContextOverflow as error:
        if str(error) != row['denial'] or 'attempt' in row:
            raise JournalIntegrityError('The coding overflow differs from its retained request') from error
    else:
        raise JournalIntegrityError('Retained coding overflow fits its transport envelope')


def _receipt_charge(usage: TokenUsage | None, *, rate: Allowance | None = None) -> Decimal:
    rate = rate or allowance('coding', 'native-v1', expanded_context=True)
    if usage is None or usage.input_tokens is None or usage.output_tokens is None:
        return rate.reserve_usd
    if usage.input_tokens > rate.input_limit or usage.output_tokens > rate.output_limit:
        raise JournalIntegrityError('Provider usage exceeds its frozen coding envelope')
    return rate.usd(usage)


@dataclass
class _ImplementationLedger:
    study: Path
    root: Path
    authorization: str
    check_dispatch: Callable[[], None]
    coding_profile: CodingProfile | None
    rate: Allowance
    dollar_hold: Decimal | None = None
    spent: Decimal = Decimal(0)
    phase: Phase = 'coding'

    @property
    def expanded_context(self) -> bool:
        return self.dollar_hold is not None

    def serial_dispatch(self):
        return locked(self.root / '.relay.lock')

    def reserve(self, phase: Phase, request: dict) -> str:
        self.check_dispatch()
        if phase != self.phase or any((self.root / name).exists() for name in ('stop.json', 'result.json')):
            raise BudgetExceeded('The approved RSI implementation is closed')
        if self.dollar_hold is not None and self.spent + self.rate.reserve_usd > self.dollar_hold:
            raise BudgetExceeded('The remaining coding dollars cannot protect another request')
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
        if self.dollar_hold is not None:
            if self.rate.model == FRONTIER_CODING_MODEL and outcome == 'completed':
                receipts = self.root / 'receipts'
                payload = read_record(receipts / f'{attempt}.response.json')['body'].encode()
                request = read_record(receipts / f'{attempt}.request.json')
                _, charge = openrouter_coding.routed_usage(payload, self.rate, request['max_tokens'])
            else:
                charge = _receipt_charge(usage if outcome == 'completed' else None, rate=self.rate)
            self.spent += charge

    def stop(self, reason: str) -> None:
        put_record(self.root / 'stop.json', {'reason': reason})
