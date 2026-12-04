"""Owner grant and resource commitments on the existing research task ledger."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from private_client_graph.research.benchmark_v5.case import CasePlan, preflight_case
from private_client_graph.research.benchmark_v5.contracts import CaseRequest, Contract, Key, Limits, Text
from private_client_graph.research.benchmark_v5.providers import (
    ModelRoute, Packet, ProviderResponse, _verify_observation, construction_route,
)
from private_client_graph.research.benchmark_v5.storage import (
    Journal, JournalIntegrityError, LiveAuthority, private_root, put_record, read_record,
)
from private_client_graph.research.benchmark_v5.workflow import planned_capacity, require_path_capacity
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.live_accounting import initialize_task, read_task, task_lock, task_state
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.live_authority import allowance, runtime_commitments

from .history import inspect_retained_history
from .rsi_contracts import RsiImplementationGrant, RsiRecordedGrant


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
    custody: Path | None = None


class StudySpec(Contract):
    objective: Text
    desired_cases: int = Field(gt=0, le=100)
    attempts: int = Field(gt=0, le=10_000)
    max_usd: Decimal = Field(gt=0)
    deadline: AwareDatetime | None = None
    dispatch_window_seconds: int | None = Field(default=None, gt=0)
    case_policy: CaseRequest
    extended_case_limits: Limits | None = None
    approved_history: tuple[HistoricalRun, ...] = ()
    max_active_children: int = Field(default=1, ge=1, le=1)
    interpretation_turns: int = Field(default=2, ge=1)
    require_preservation: bool = False
    rsi_recorded: RsiRecordedGrant | None = Field(default=None, exclude_if=lambda value: value is None)
    rsi_implementation: RsiImplementationGrant | None = Field(default=None, exclude_if=lambda value: value is None)
    permitted_designs: tuple[Design, ...] = (
        Design(id='parallel-discovery', version=1), Design(id='parallel-discovery-reflector', version=2),
        Design(id='hybrid-reconciliation', version=1),
        Design(id='extractor-v1', version=1), Design(id='extractor-v2', version=2),
    )

    @model_validator(mode='after')
    def check_window(self):
        if (self.deadline is None) == (self.dispatch_window_seconds is None):
            raise ValueError('Choose one absolute deadline or an authorization-relative dispatch window')
        return self

    @property
    def budget(self) -> Budget:
        return Budget(attempts=self.attempts, usd=self.max_usd)


class CasePathCapacity(Budget):
    input_tokens: int
    output_tokens: int


class StudyPlan(Contract):
    protocol: str = 'pcg-research-coordinator-v1'
    spec: StudySpec
    revision: str
    code: dict[str, str]
    case_policy_digest: str
    case_path: CasePathCapacity
    extended_case_policy_digest: str | None = None
    extended_case_path: CasePathCapacity | None = None
    route: ModelRoute
    rsi_runtime: tuple[str, str] | None = Field(default=None, exclude_if=lambda value: value is None)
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
    if any(not run.root.is_absolute() or (run.custody is not None and not run.custody.is_absolute())
           for run in spec.approved_history):
        raise ValueError('Approved historical Run roots must be absolute')
    if len({run.label for run in spec.approved_history}) != len(spec.approved_history):
        raise ValueError('Approved historical Run labels must be unique')
    standard = preflight_case(spec.case_policy)
    # Native defaults depend on whether a route field was supplied. Freeze the resolved policy.
    spec = spec.model_copy(update={'case_policy': standard.request})
    extended = None
    if spec.extended_case_limits is not None:
        _verify_extended_limits(spec.case_policy.limits, spec.extended_case_limits)
        extended = preflight_case(spec.case_policy.model_copy(update={'limits': spec.extended_case_limits}))
    for reference in spec.approved_history:
        inspect_retained_history(reference)
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPOSITORY, text=True).strip()
    files = sorted(Path(__file__).parent.glob('*.py'))
    plan = StudyPlan(spec=spec, revision=revision,
                     code={path.name: checksum(path.read_bytes()) for path in files},
                     case_policy_digest=standard.digest, case_path=_case_path_capacity(standard),
                     extended_case_policy_digest=extended.digest if extended else None,
                     extended_case_path=_case_path_capacity(extended) if extended else None,
                     route=construction_route().model_copy(update={'input_limit': 65536}))
    if spec.rsi_recorded:
        plan = plan.model_copy(update={'operations': (*plan.operations, 'recorded_rsi_admission')})
    if spec.rsi_implementation:
        if spec.rsi_implementation.test_authority is None:
            raise ValueError('Native RSI implementation requires precommitted trusted test authority')
        plan = plan.model_copy(update={
            'operations': (*plan.operations, 'rsi_live_implementation'),
            'rsi_runtime': runtime_commitments(),
        })
        selection = Budget(attempts=1, usd=plan.route.reservation)
        if not (implementation_budget(spec.rsi_implementation.attempts) + selection + plan.interpretation).fits(spec.budget):
            raise ValueError('Study capacity must cover the RSI implementation, tool selection and protected interpretation')
    if not plan.interpretation.fits(spec.budget) or spec.attempts <= spec.interpretation_turns:
        raise ValueError('The grant must cover interpretation and at least one research action')
    return plan


def _case_path_capacity(plan: CasePlan) -> CasePathCapacity:
    request = plan.request
    with TemporaryDirectory(prefix='pcg-case-path-') as directory:
        journal = Journal(Path(directory), request.limits, None)
        require_path_capacity(request, journal)
        routes = planned_capacity(request.qualification, journal, request)
    return CasePathCapacity(attempts=len(routes), usd=sum((route.reservation for route in routes), Decimal(0)),
                            input_tokens=sum(route.input_limit for route in routes),
                            output_tokens=sum(route.output_limit for route in routes))


def _verify_extended_limits(standard: Limits, extended: Limits) -> None:
    capacity_fields = {'attempts', 'max_usd', 'seconds', 'total_input_tokens', 'total_output_tokens', 'tool_execution'}
    if standard.model_dump(exclude=capacity_fields) != extended.model_dump(exclude=capacity_fields):
        raise ValueError('An extended Case allowance must preserve the approved native policies')
    for field in capacity_fields - {'tool_execution'}:
        before, after = getattr(standard, field), getattr(extended, field)
        if (before is None and after is not None) or (before is not None and (after is None or after < before)):
            raise ValueError('An extended Case allowance must preserve or increase each finite capacity')
    before_tools, after_tools = standard.tool_execution, extended.tool_execution
    if before_tools is None or after_tools is None:
        if before_tools != after_tools:
            raise ValueError('An extended allowance must preserve native remediation policy')
        return
    identity = {'version', 'stages', 'reviewer_reconsideration'}
    if before_tools.model_dump(include=identity) != after_tools.model_dump(include=identity):
        raise ValueError('An extended allowance must preserve the approved tool and reviewer policy')
    for stage in before_tools.stages:
        before = before_tools.limits_for(stage).model_dump()
        after = after_tools.limits_for(stage).model_dump()
        if any(after[field] < value for field, value in before.items()):
            raise ValueError('An extended allowance cannot reduce a corrective-stage limit')


def _resolved_deadline(spec: StudySpec, authorized_at: datetime) -> datetime:
    if spec.deadline is not None:
        return spec.deadline
    assert spec.dispatch_window_seconds is not None
    return authorized_at + timedelta(seconds=spec.dispatch_window_seconds)


def authorize_study(root: Path, spec: StudySpec, *, approved_digest: str, approval_reference: str) -> StudyPlan:
    plan = preview_study(spec)
    if approved_digest != plan.digest or not approval_reference.strip():
        raise ValueError('Owner approval must bind the exact Coordinator plan')
    root = private_root(root)
    if not (root / 'live-task.json').exists():
        initialize_task(root, 'Benchmark v5 Research Coordinator')
    ledger = study_ledger(root)
    with task_lock(ledger):
        grant = ledger / 'coordinator' / 'grant.json'
        if grant.exists():
            retained_plan, retained_approval = open_grant(root)
            if retained_plan != plan or retained_approval != approval_reference:
                raise ValueError('The retained owner grant cannot be replaced')
            return plan
        if any((ledger / 'authorizations').glob('*.json')) or any((ledger / 'reservations').glob('*.json')):
            raise ValueError('A Coordinator grant requires a fresh task ledger')
        authorized_at = datetime.now(timezone.utc)
        deadline = _resolved_deadline(spec, authorized_at)
        if deadline <= authorized_at:
            raise ValueError('The study deadline has passed')
        put_record(grant, {'plan': plan.model_dump(mode='json'), 'digest': plan.digest,
                           'approval_reference': approval_reference, 'authorized_at': authorized_at.isoformat(),
                           'dispatch_deadline': deadline.isoformat()})
    return plan


def study_ledger(root: Path) -> Path:
    return Path(read_task(private_root(root))['ledger'])


def open_grant(root: Path) -> tuple[StudyPlan, str]:
    record = _grant_record(root)
    plan = StudyPlan.model_validate(record['plan'])
    if record['digest'] != plan.digest:
        raise ValueError('Retained study grant differs from its approved commitment')
    if 'authorized_at' in record:
        authorized_at = datetime.fromisoformat(record['authorized_at'])
        if _resolved_deadline(plan.spec, authorized_at) != datetime.fromisoformat(record['dispatch_deadline']):
            raise JournalIntegrityError('The dispatch window differs from the retained grant')
    return plan, record['approval_reference']


def _grant_record(root: Path) -> dict:
    return read_record(study_ledger(root) / 'coordinator' / 'grant.json')


def dispatch_deadline(root: Path, plan: StudyPlan) -> datetime:
    record = _grant_record(root)
    if plan.spec.deadline is not None:
        return plan.spec.deadline
    return datetime.fromisoformat(record['dispatch_deadline'])


class CapacityError(ValueError):
    """The operation is outside the remaining study envelope."""


def available(root: Path, plan: StudyPlan) -> Budget:
    ledger = study_ledger(root)
    with task_lock(ledger):
        committed = _committed(ledger)
        return Budget(attempts=max(0, plan.spec.attempts - committed.attempts),
                      usd=max(Decimal(0), plan.spec.max_usd - committed.usd))


RSI_IMPLEMENTATION = 'rsi-live-implementation'


def implementation_budget(attempts: int) -> Budget:
    return Budget(attempts=attempts, usd=attempts * allowance('coding').reserve_usd)


def reserve_capacity(root: Path, key: str, digest: str, bound: Budget, *,
                     kind: Literal['case', 'evaluation', 'reasoning', 'recorded_rsi', 'rsi_implementation'],
                     protected: Budget = Budget()) -> LiveAuthority:
    plan, approval = open_grant(root)
    if kind == 'recorded_rsi' and (plan.spec.rsi_recorded is None or bound != Budget()):
        raise CapacityError('Recorded RSI admission requires an owner commitment and zero paid capacity')
    if kind == 'rsi_implementation' and (key != RSI_IMPLEMENTATION or plan.spec.rsi_implementation is None
            or bound != implementation_budget(plan.spec.rsi_implementation.attempts)):
        raise CapacityError('RSI implementation requires the exact owner-approved capacity')
    ledger = study_ledger(root)
    with task_lock(ledger):
        if datetime.now(timezone.utc) >= dispatch_deadline(root, plan):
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
        hold = read_record(holds / f'{key}.json')
        _verify_settlement(root, ledger, key, hold, used)
        put_record(ledger / 'coordinator' / 'settled' / f'{key}.json', used.model_dump(mode='json'))


def reasoning_charge(route: ModelRoute, response: ProviderResponse) -> Budget:
    cost = route.reservation
    if response.generation_id and response.usd is not None:
        _verify_observation(route, response)
        cost = response.usd
    return Budget(attempts=1, usd=cost)


def _verify_settlement(root: Path, ledger: Path, key: str, hold: dict, used: Budget) -> None:
    bound = Budget.model_validate(hold['bound'])
    if not used.fits(bound):
        raise JournalIntegrityError('Operation usage exceeds its grant commitment')
    if hold['kind'] != 'reasoning' or used == bound:
        return

    base = ledger / 'coordinator'
    authority_file = base / 'reason-authority.json'
    authority = read_record(authority_file)['authorization'] if authority_file.exists() else None
    reservation_file = ledger / 'reservations' / f'{authority}-{key}.json'
    if used == Budget() and not reservation_file.exists():
        return
    if authority is None:
        raise JournalIntegrityError('Reasoning capacity release requires a retained authority')
    turn = base / 'turns' / key.removeprefix('reason-')
    request = read_record(turn / 'request.json')
    response = read_record(turn / 'response.json')
    reservation = read_record(reservation_file)
    receipt = read_record(root / 'external-invocations' / authority / 'attempts' / f'{key}.finished.json')
    packet = Packet.model_validate(request)
    expected = reasoning_charge(packet.route, ProviderResponse.model_validate(response))
    if (reservation['authorization'] != authority or reservation['attempt_id'] != key
            or value_digest(request) != hold['digest'] or value_digest(response) != receipt.get('artifact_sha256')
            or receipt['outcome'] != 'completed' or used != expected):
        raise JournalIntegrityError('Reasoning capacity release requires a verified provider cost receipt')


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
        base = ledger / 'coordinator'
        for path in (base / 'settled').glob('*.json'):
            _verify_settlement(root, ledger, path.stem, read_record(base / 'capacity' / path.name),
                               Budget.model_validate(read_record(path)))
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
        elif entry['kind'] == 'rsi_implementation' and path.stem == RSI_IMPLEMENTATION:
            binding = base / RSI_IMPLEMENTATION / 'authority.json'
            if binding.exists():
                allowed.add(read_record(binding)['authorization'])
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
            if entry['kind'] == 'rsi_implementation':
                if (base / RSI_IMPLEMENTATION / 'request.json').exists():
                    raise JournalIntegrityError('Terminal study has an unreconciled RSI implementation')
                put_record(target, Budget().model_dump(mode='json'))
                continue
            if entry['kind'] == 'recorded_rsi':
                put_record(target, Budget().model_dump(mode='json'))
                continue
            prefix = 'pcg-v5-case' if entry['kind'] == 'case' else 'pcg-v5-run'
            identity = value_digest([prefix, path.stem])[:32]
            if any(identity in row['authorization'] for row in task_records):
                raise JournalIntegrityError('Terminal study has an unreconciled native reservation')
            put_record(target, Budget().model_dump(mode='json'))
