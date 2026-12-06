"""Human commissioning utility over the public single-Matter lifecycle."""
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

from private_client_graph.research.retained_inputs import value_digest

from .case import cancel_case, case_result, case_status, continue_case, preflight_case, submit_case, verify_case
from ..provider_funding import funds_for
from .contracts import CaseCriterion, CaseRequest, CaseResult, Contract, Key
from .providers import CaseProvider, OpenRouter
from .qualification import criteria_results
from .storage import LiveAuthority, locked, private_root, put_record, read_record


class BatchGoal(Contract):
    unit: Literal['matters', 'formal_targets', 'multi_source_targets']
    minimum: int = Field(gt=0)
    eligibility: tuple[CaseCriterion, ...] = ()


class BatchRequest(Contract):
    template: CaseRequest
    max_cases: int = Field(gt=0, le=1000)
    goals: tuple[BatchGoal, ...] = Field(min_length=1)

    @model_validator(mode='after')
    def validate_workload(self):
        if any(goal.minimum > self.max_cases for goal in self.goals if goal.unit == 'matters'):
            raise ValueError('Matter goal exceeds the batch attempt ceiling')
        return self


class BatchPlan(Contract):
    version: Literal['pcg-v5-batch-v1'] = 'pcg-v5-batch-v1'
    request: BatchRequest
    max_attempts: int
    max_usd: Decimal

    @property
    def digest(self):
        return value_digest(self.model_dump(mode='json'))


class GoalResult(Contract):
    goal: BatchGoal
    actual: int


class BatchResult(Contract):
    batch_id: Key
    state: Literal['complete', 'limits_reached', 'cancelled']
    case_ids: tuple[Key, ...]
    admissions: tuple[Key, ...]
    goals: tuple[GoalResult, ...]
    attempts: int
    reserved_usd: Decimal
    reported_usd: Decimal | None
    exclusions: dict[str, str]
    additional_case_attempts_lower_bound: int


def preflight_batch(request: BatchRequest) -> BatchPlan:
    preflight_case(request.template)
    return BatchPlan(request=request, max_attempts=request.max_cases * request.template.limits.attempts,
                     max_usd=request.max_cases * request.template.limits.max_usd)


def submit_batch(root: Path, plan: BatchPlan, *, request_key: str,
                 authority: LiveAuthority | None = None) -> str:
    if (preflight_batch(plan.request) != plan or
            authority and (authority.plan_digest != plan.digest or authority.task_cap < plan.max_attempts
                           or not authority.approval_reference.strip())):
        raise ValueError('Batch requires authority for its exact plan and allowance')
    if plan.request.template.visibility == 'untouched' and authority is None:
        raise ValueError('Untouched batches require owner authorization')
    identity = value_digest(['pcg-v5-batch', TypeAdapter(Key).validate_python(request_key)])[:32]
    directory = _directory(root, identity)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    with locked(directory / '.batch.lock'):
        if authority and not (directory / 'submission.json').exists():
            funds_for(root)
        put_record(directory / 'submission.json', {'plan': plan.model_dump(mode='json'),
                   'authority': authority.model_dump(mode='json') if authority else None})
    return identity


def continue_batch(root: Path, identity: str, provider: CaseProvider, *,
                   owner_reference: str | None = None) -> BatchResult:
    directory = _directory(root, identity)
    with locked(directory / '.batch.lock'):
        plan, authority = _load(directory)
        _require_visibility(plan, authority, owner_reference)
        if isinstance(provider, OpenRouter) and authority is None:
            raise ValueError('Live batch requires exact authorization')
        path = directory / 'result.json'
        if path.exists():
            return BatchResult.model_validate(read_record(path))
        if authority:
            funds_for(root)
        outcomes: list[CaseResult] = []
        for index in range(plan.request.max_cases):
            child = directory / f'child-{index:04}.json'
            if child.exists():
                case_id = read_record(child)['case_id']
            else:
                with locked(directory / '.dispatch.lock'):
                    if (directory / 'cancel.json').exists() or _met(_goals(plan, outcomes)):
                        break
                    case_plan = preflight_case(_child_request(plan, outcomes))
                    child_authority = (authority.model_copy(update={'plan_digest': case_plan.digest})
                                       if authority else None)
                    case_id = submit_case(root, case_plan, request_key=f'{identity}-{index}',
                                          authority=child_authority)
                    put_record(child, {'case_id': case_id, 'plan_digest': case_plan.digest})
            outcomes.append(continue_case(root, case_id, provider,
                                          owner_reference=authority.approval_reference if authority else None))
        if (directory / 'cancel.json').exists():
            state = 'cancelled'
        else:
            state = 'complete' if _met(_goals(plan, outcomes)) else 'limits_reached'
        result = _result(identity, state, plan, outcomes)
        put_record(path, result.model_dump(mode='json'))
        return result


def batch_status(root: Path, identity: str, *, owner_reference: str | None = None) -> dict:
    directory = _directory(root, identity)
    plan, authority = _load(directory)
    _require_visibility(plan, authority, owner_reference)
    if (directory / 'result.json').exists():
        return read_record(directory / 'result.json')
    children = [case_status(root, read_record(path)['case_id'], owner_reference=owner_reference)
                for path in sorted(directory.glob('child-*.json'))]
    completed = [CaseResult.model_validate({key: value for key, value in item.items() if key != 'state'})
                 for item in children if item['state'] == 'terminal']
    view = _result(identity, 'cancelled' if (directory / 'cancel.json').exists() else 'limits_reached', plan, completed)
    return {**view.model_dump(mode='json'), 'state': 'pending', 'children': children}


def batch_result(root: Path, identity: str, *, owner_reference: str | None = None) -> BatchResult:
    directory = _directory(root, identity)
    plan, authority = _load(directory)
    _require_visibility(plan, authority, owner_reference)
    return BatchResult.model_validate(read_record(directory / 'result.json'))


def cancel_batch(root: Path, identity: str, *, owner_reference: str | None = None) -> None:
    directory = _directory(root, identity)
    plan, authority = _load(directory)
    _require_visibility(plan, authority, owner_reference)
    with locked(directory / '.dispatch.lock'):
        if (directory / 'result.json').exists():
            return
        put_record(directory / 'cancel.json', {'batch_id': identity})
        for path in directory.glob('child-*.json'):
            child = read_record(path)['case_id']
            if case_status(root, child, owner_reference=owner_reference)['state'] != 'terminal':
                cancel_case(root, child, owner_reference=owner_reference)


def verify_batch(root: Path, identity: str, *, owner_reference: str | None = None) -> BatchResult:
    directory = _directory(root, identity)
    plan, authority = _load(directory)
    _require_visibility(plan, authority, owner_reference)
    outcomes: list[CaseResult] = []
    for index, path in enumerate(sorted(directory.glob('child-*.json'))):
        child = read_record(path)
        expected_id = value_digest(['pcg-v5-case', f'{identity}-{index}'])[:32]
        if (path.name != f'child-{index:04}.json' or child['case_id'] != expected_id
                or child['plan_digest'] != preflight_case(_child_request(plan, outcomes)).digest
                or _met(_goals(plan, outcomes))):
            raise ValueError('Batch child lineage differs from deterministic scheduling')
        outcomes.append(verify_case(root, child['case_id'],
                                    owner_reference=authority.approval_reference if authority else None))
    if len(outcomes) > plan.request.max_cases:
        raise ValueError('Batch exceeds its case allowance')
    state = ('cancelled' if (directory / 'cancel.json').exists()
             else 'complete' if _met(_goals(plan, outcomes)) else 'limits_reached')
    result = _result(identity, state, plan, outcomes)
    if result != batch_result(root, identity, owner_reference=owner_reference):
        raise ValueError('Batch result differs from provider-free replay')
    return result


def _require_visibility(plan, authority, owner_reference: str | None) -> None:
    if plan.request.template.visibility == 'untouched' and (
            authority is None or not owner_reference or owner_reference != authority.approval_reference):
        raise ValueError('Untouched batch requires its retained owner authorization')


def _directory(root: Path, identity: str) -> Path:
    return private_root(root) / 'v5-batches' / TypeAdapter(Key).validate_python(identity)


def _load(directory):
    value = read_record(directory / 'submission.json')
    plan = BatchPlan.model_validate(value['plan'])
    if preflight_batch(plan.request) != plan:
        raise ValueError('Batch plan differs from its versioned commitment')
    authorization = LiveAuthority.model_validate(value['authority']) if value['authority'] else None
    if authorization and authorization.plan_digest != plan.digest:
        raise ValueError('Batch authority differs from the resolved plan')
    return plan, authorization


def _child_request(plan: BatchPlan, outcomes: list[CaseResult]) -> CaseRequest:
    gaps = tuple(f'Batch still needs {result.goal.minimum - result.actual} {result.goal.unit}'
                 for result in _goals(plan, outcomes) if result.actual < result.goal.minimum)
    return plan.request.template.model_copy(update={'preferences': (*plan.request.template.preferences, *gaps)})


def _met(goals: tuple[GoalResult, ...]) -> bool:
    return all(row.actual >= row.goal.minimum for row in goals)


def _goals(plan: BatchPlan, outcomes: list[CaseResult]) -> tuple[GoalResult, ...]:
    return tuple(GoalResult(goal=goal, actual=sum(_count(goal, row) for row in outcomes))
                 for goal in plan.request.goals)


def _count(goal: BatchGoal, row: CaseResult) -> int:
    if row.objective_outcome and row.objective_outcome.status != 'completed':
        return 0
    if not row.admission or not all(result.met for result in criteria_results(goal.eligibility, row.admission.reference)):
        return 0
    if goal.unit == 'matters':
        return 1
    return sum(goal.unit == 'formal_targets' or target.multi_source == 'qualified'
               for target in row.admission.reference.proofs)


def _result(identity, state, plan, outcomes) -> BatchResult:
    return BatchResult(batch_id=identity, state=state, case_ids=tuple(row.case_id for row in outcomes),
                       admissions=tuple(row.case_id for row in outcomes if row.admission), goals=_goals(plan, outcomes),
                       attempts=sum(row.attempts for row in outcomes),
                       reserved_usd=sum((row.reserved_usd for row in outcomes), Decimal(0)),
                       reported_usd=(sum(row.reported_usd for row in outcomes)
                                     if all(row.reported_usd is not None for row in outcomes) else None),
                       exclusions={row.case_id: row.reason for row in outcomes if not row.admission},
                       additional_case_attempts_lower_bound=max(
                           (max(0, goal.goal.minimum - goal.actual) if goal.goal.unit == 'matters'
                            else int(goal.actual < goal.goal.minimum) for goal in _goals(plan, outcomes)), default=0))
