"""Owner grant and resource commitments on the existing research task ledger."""

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import subprocess
from typing import Literal

from pydantic import AwareDatetime, Field

from private_client_graph.research.benchmark_v5.case import preflight_case
from private_client_graph.research.benchmark_v5.contracts import CaseRequest, Contract, Key, Text
from private_client_graph.research.benchmark_v5.providers import ModelRoute, construction_route
from private_client_graph.research.benchmark_v5.storage import (
    JournalIntegrityError, LiveAuthority, private_root, put_record, read_record,
)
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.live_accounting import initialize_task, read_task, task_lock, task_state
from private_client_graph.research.retained_inputs import value_digest


REPOSITORY = Path(__file__).resolve().parents[3]


class Budget(Contract):
    attempts: int = Field(default=0, ge=0)
    usd: Decimal = Field(default=Decimal(0), ge=0)

    def __add__(self, other: 'Budget') -> 'Budget':
        return Budget(attempts=self.attempts + other.attempts, usd=self.usd + other.usd)

    def fits(self, limit: 'Budget') -> bool:
        return self.attempts <= limit.attempts and self.usd <= limit.usd


class Design(Contract):
    id: Text
    version: int = Field(gt=0)


class HistoricalRun(Contract):
    label: Key
    root: Path
    experiment_id: Key
    run_id: Key
    scope: str = Field(pattern=r'^[a-f0-9]{64}$')
    revision: str = Field(pattern=r'^[a-f0-9]{40}$')
    artifact: str = Field(pattern=r'^[a-f0-9]{64}$')


class StudySpec(Contract):
    objective: Text
    desired_cases: int = Field(gt=0, le=100)
    attempts: int = Field(gt=0, le=10_000)
    max_usd: Decimal = Field(gt=0)
    deadline: AwareDatetime
    case_policy: CaseRequest
    approved_history: tuple[HistoricalRun, ...] = ()
    max_active_children: int = Field(default=1, ge=1, le=1)
    interpretation_turns: int = Field(default=2, ge=1)
    require_preservation: bool = False
    permitted_designs: tuple[Design, ...] = (
        Design(id='parallel-discovery', version=1), Design(id='parallel-discovery-reflector', version=2),
        Design(id='hybrid-reconciliation', version=1),
        Design(id='extractor-v1', version=1), Design(id='extractor-v2', version=2),
    )

    @property
    def budget(self) -> Budget:
        return Budget(attempts=self.attempts, usd=self.max_usd)


class StudyPlan(Contract):
    protocol: str = 'pcg-research-coordinator-v1'
    spec: StudySpec
    revision: str
    code: dict[str, str]
    case_policy_digest: str
    route: ModelRoute
    operations: tuple[str, ...] = ('development_commission', 'paired_evaluation', 'coordinator_reasoning')

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))

    @property
    def interpretation(self) -> Budget:
        count = self.spec.interpretation_turns
        return Budget(attempts=count, usd=count * self.route.reservation)


def preview_study(spec: StudySpec) -> StudyPlan:
    if spec.case_policy.visibility != 'development':
        raise ValueError('A Coordinator grant is limited to development Cases and results')
    if any(not run.root.is_absolute() for run in spec.approved_history):
        raise ValueError('Approved historical Run roots must be absolute')
    if len({run.label for run in spec.approved_history}) != len(spec.approved_history):
        raise ValueError('Approved historical Run labels must be unique')
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPOSITORY, text=True).strip()
    files = sorted(Path(__file__).parent.glob('*.py'))
    plan = StudyPlan(spec=spec, revision=revision,
                     code={path.name: checksum(path.read_bytes()) for path in files},
                     case_policy_digest=preflight_case(spec.case_policy).digest,
                     route=construction_route().model_copy(update={'input_limit': 65536}))
    if not plan.interpretation.fits(spec.budget) or spec.attempts <= spec.interpretation_turns:
        raise ValueError('The grant must cover interpretation and at least one research action')
    return plan


def authorize_study(root: Path, spec: StudySpec, *, approved_digest: str, approval_reference: str) -> StudyPlan:
    plan = preview_study(spec)
    if approved_digest != plan.digest or not approval_reference.strip():
        raise ValueError('Owner approval must bind the exact Coordinator plan')
    if spec.deadline <= datetime.now(timezone.utc):
        raise ValueError('The study deadline has passed')
    root = private_root(root)
    if not (root / 'live-task.json').exists():
        initialize_task(root, 'Benchmark v5 Research Coordinator')
    ledger = study_ledger(root)
    with task_lock(ledger):
        grant = ledger / 'coordinator' / 'grant.json'
        if not grant.exists() and (
            any((ledger / 'authorizations').glob('*.json')) or any((ledger / 'reservations').glob('*.json'))
        ):
            raise ValueError('A Coordinator grant requires a fresh task ledger')
        put_record(grant, {'plan': plan.model_dump(mode='json'), 'digest': plan.digest,
                           'approval_reference': approval_reference})
    return plan


def study_ledger(root: Path) -> Path:
    return Path(read_task(private_root(root))['ledger'])


def open_grant(root: Path) -> tuple[StudyPlan, str]:
    record = read_record(study_ledger(root) / 'coordinator' / 'grant.json')
    plan = StudyPlan.model_validate(record['plan'])
    if record['digest'] != plan.digest:
        raise ValueError('Retained study grant differs from its approved commitment')
    return plan, record['approval_reference']


class CapacityError(ValueError):
    """The operation is outside the remaining study envelope."""


def available(root: Path, plan: StudyPlan) -> Budget:
    ledger = study_ledger(root)
    with task_lock(ledger):
        committed = _committed(ledger)
        return Budget(attempts=max(0, plan.spec.attempts - committed.attempts),
                      usd=max(Decimal(0), plan.spec.max_usd - committed.usd))


def reserve_capacity(root: Path, key: str, digest: str, bound: Budget, *,
                     kind: Literal['case', 'evaluation', 'reasoning'],
                     protected: Budget = Budget()) -> LiveAuthority:
    plan, approval = open_grant(root)
    ledger = study_ledger(root)
    with task_lock(ledger):
        if datetime.now(timezone.utc) >= plan.spec.deadline:
            raise CapacityError('The study deadline has passed')
        if (ledger / 'coordinator' / 'cancel.json').exists():
            raise CapacityError('The owner cancelled the study')
        path = ledger / 'coordinator' / 'capacity' / f'{key}.json'
        hold = {'grant': plan.digest, 'digest': digest, 'bound': bound.model_dump(mode='json'), 'kind': kind}
        _check_reserved_authority(ledger, plan)
        if path.exists():
            retained = read_record(path)
            if any(retained.get(field) != value for field, value in hold.items()):
                raise JournalIntegrityError('An operation cannot change its retained capacity commitment')
        else:
            charged = _committed(ledger)
            if not (charged + bound + protected).fits(plan.spec.budget):
                raise CapacityError('Insufficient grant capacity for this operation and protected work')
            if task_state(ledger)['used'] + bound.attempts > plan.spec.attempts:
                raise CapacityError('The shared task cannot cover this operation')
            put_record(path, {**hold, 'protected': protected.model_dump(mode='json')})
    return LiveAuthority(plan_digest=digest, task_cap=plan.spec.attempts, approval_reference=approval)


def settle_capacity(root: Path, key: str, used: Budget) -> None:
    ledger = study_ledger(root)
    with task_lock(ledger):
        holds = ledger / 'coordinator' / 'capacity'
        bound = Budget.model_validate(read_record(holds / f'{key}.json')['bound'])
        if not used.fits(bound):
            raise JournalIntegrityError('Operation usage exceeds its grant commitment')
        put_record(ledger / 'coordinator' / 'settled' / f'{key}.json', used.model_dump(mode='json'))


def _committed(ledger: Path) -> Budget:
    total = Budget()
    base = ledger / 'coordinator'
    for path in (base / 'capacity').glob('*.json'):
        settled = base / 'settled' / path.name
        charge = read_record(settled) if settled.exists() else read_record(path)['bound']
        total += Budget.model_validate(charge)
    return total


def verify_capacity(root: Path, plan: StudyPlan, *, terminal: bool) -> None:
    ledger = study_ledger(root)
    with task_lock(ledger):
        _check_reserved_authority(ledger, plan)
        committed = _committed(ledger)
        task = task_state(ledger)
        if not committed.fits(plan.spec.budget) or task['used'] > committed.attempts:
            raise JournalIntegrityError('Retained task usage is outside the study grant')
        if terminal and task['used'] != committed.attempts:
            raise JournalIntegrityError('Terminal study has unreconciled capacity commitments')


def _check_reserved_authority(ledger: Path, plan: StudyPlan) -> None:
    base = ledger / 'coordinator'
    parent_reason = base / 'reason-authority.json'
    allowed = {read_record(parent_reason)['authorization']} if parent_reason.exists() else set()
    for path in (base / 'capacity').glob('*.json'):
        entry = read_record(path)
        if entry['grant'] != plan.digest:
            raise JournalIntegrityError('Capacity commitment belongs to a different study grant')
        if entry['kind'] == 'case':
            identity = value_digest(['pcg-v5-case', path.stem])[:32]
            allowed.add(f'v5-{identity}')
        elif entry['kind'] == 'evaluation':
            identity = value_digest(['pcg-v5-run', path.stem])[:32]
            allowed.add(f'{identity}-v5-authorized')
    if any(read_record(path)['authorization'] not in allowed for path in (ledger / 'reservations').glob('*.json')):
        raise JournalIntegrityError('The study task contains a paid reservation outside the grant')


def release_unused_capacity(root: Path) -> None:
    # Finish/reconciliation has stopped all child dispatch before releasing undrawn holds.
    ledger = study_ledger(root)
    base = ledger / 'coordinator'
    with task_lock(ledger):
        task_records = [read_record(path) for path in (ledger / 'reservations').glob('*.json')]
        for path in (base / 'capacity').glob('*.json'):
            target = base / 'settled' / path.name
            if target.exists():
                continue
            entry = read_record(path)
            if entry['kind'] == 'reasoning':
                reserved = any(row['attempt_id'] == path.stem for row in task_records)
                put_record(target, entry['bound'] if reserved else Budget().model_dump(mode='json'))
                continue
            prefix = 'pcg-v5-case' if entry['kind'] == 'case' else 'pcg-v5-run'
            identity = value_digest([prefix, path.stem])[:32]
            if any(identity in row['authorization'] for row in task_records):
                raise JournalIntegrityError('Terminal study has an unreconciled native reservation')
            put_record(target, Budget().model_dump(mode='json'))
