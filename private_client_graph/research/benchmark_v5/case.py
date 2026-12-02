"""Primary single-Matter interface. Retained artifacts own admission and replay."""
import fcntl
from importlib.metadata import version
from pathlib import Path
from typing import Literal

from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import TypeAdapter

from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.live_accounting import read_task, task_lock
from private_client_graph.research.retained_inputs import value_digest

from .contracts import Admission, CaseRequest, CaseResult, Contract, Key, MatterPlan, Reference
from .providers import CaseProvider, OpenRouter
from .qualification import criteria_results
from .storage import (AttemptFailure, Cancelled, Journal, LiveAuthority, case_dir, locked,
                      private_root, put_record, read_record)
from .workflow import PROMPTS, case_graph


class CasePlan(Contract):
    version: Literal['pcg-v5-case-v1'] = 'pcg-v5-case-v1'
    request: CaseRequest
    prompt_digest: str
    protocol_files: dict[str, str]
    dependencies: dict[str, str]

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def preflight_case(request: CaseRequest) -> CasePlan:
    for criterion in request.criteria:
        if criterion.unit == 'sources' and criterion.minimum > request.qualification.max_sources:
            raise ValueError('Minimum Source count exceeds the qualification configuration')
    directory = Path(__file__).parent
    files = ('case.py', 'contracts.py', 'providers.py', 'qualification.py', 'storage.py', 'workflow.py')
    return CasePlan(request=request, prompt_digest=value_digest(PROMPTS),
                    protocol_files={name: checksum((directory / name).read_bytes()) for name in files},
                    dependencies={name: version(name) for name in ('pydantic', 'langgraph', 'langgraph-checkpoint-sqlite')})


def submit_case(root: Path, plan: CasePlan, *, request_key: str,
                authority: LiveAuthority | None = None) -> str:
    root = private_root(root)
    if preflight_case(plan.request) != plan:
        raise ValueError('Case plan differs from the available versioned execution contract')
    if authority and (authority.plan_digest != plan.digest or authority.task_cap <= 0
                      or not authority.approval_reference.strip()):
        raise ValueError('Authorization must bind the exact plan and shared allowance')
    if plan.request.visibility == 'untouched' and not authority:
        raise ValueError('Untouched cases require explicit owner authorization')
    identity = value_digest(['pcg-v5-case', TypeAdapter(Key).validate_python(request_key)])[:32]
    directory = case_dir(root, identity)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    record = {'plan': plan.model_dump(mode='json'), 'plan_digest': plan.digest,
              'authority': authority.model_dump(mode='json') if authority else None}
    with locked(directory / '.case.lock'):
        if (directory / 'submission.json').exists() and read_record(directory / 'submission.json') != record:
            raise ValueError('The request key already binds another case plan or authority')
        put_record(directory / 'submission.json', record)
        if authority:
            task = read_task(root)
            ledger = Path(task['ledger'])
            with task_lock(ledger):
                put_record(ledger / 'authorizations' / f'v5-{identity}.json',
                           {**record['authority'], 'task_id': task['task_id'], 'kind': 'v5-case'})
        if not (directory / 'inventory.json').exists():
            put_record(directory / 'inventory.json', {'matters': [
                {'setting': row.setting, 'contribution': row.contribution}
                for row in admitted_cases(root) if row.visibility == 'development'
            ]})
    return identity


def continue_case(root: Path, identity: str, provider: CaseProvider) -> CaseResult:
    directory, plan = _load_case(root, identity)
    with locked(directory / '.case.lock'):
        if (directory / 'result.json').exists():
            return case_result(root, identity)
        if isinstance(provider, OpenRouter) and not read_record(directory / 'submission.json')['authority']:
            raise ValueError('Authorized live execution is required before dispatch')
        journal = Journal(directory, plan.request.limits, provider)
        journal.reconcile_live()
        with SqliteSaver.from_conn_string(str(directory / 'checkpoint.sqlite')) as saver:
            outcome = _execute(root, identity, plan, journal, saver)
        put_record(directory / 'result.json', outcome.model_dump(mode='json'))
        return outcome


def verify_case(root: Path, identity: str) -> CaseResult:
    directory, plan = _load_case(root, identity)
    result = case_result(root, identity)
    journal = Journal(directory, plan.request.limits, None, replay=True)
    journal.reconcile_live()
    if journal.digests() != result.receipt_digests:
        raise ValueError('Case receipt inventory or integrity differs')
    replay = _execute(root, identity, plan, journal)
    if replay != result:
        raise ValueError('Case outcome differs from provider-free replay')
    return replay


def case_result(root: Path, identity: str) -> CaseResult:
    return CaseResult.model_validate_json((case_dir(root, identity) / 'result.json').read_bytes())


def case_status(root: Path, identity: str) -> dict:
    directory, plan = _load_case(root, identity)
    if (directory / 'result.json').exists():
        return {'state': 'terminal', **case_result(root, identity).model_dump(mode='json')}
    attempts, reserved, reported = Journal(directory, plan.request.limits, None).usage()
    phase = 'cancelling' if (directory / 'cancel.json').exists() else 'interrupted' if attempts else 'pending'
    with (directory / '.case.lock').open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if phase != 'cancelling':
                phase = 'running'
    return {'case_id': identity, 'state': phase,
            'attempts': attempts, 'reserved_usd': str(reserved), 'reported_usd': reported,
            'criteria': [row.model_dump() for row in plan.request.criteria]}


def cancel_case(root: Path, identity: str) -> None:
    directory, _ = _load_case(root, identity)
    with locked(directory / '.dispatch.lock'):
        if not (directory / 'result.json').exists():
            put_record(directory / 'cancel.json', {'case_id': identity})


def admitted_cases(root: Path) -> tuple[Admission, ...]:
    directory = private_root(root) / 'v5-admissions'
    return tuple(Admission.model_validate_json(path.read_bytes()) for path in sorted(directory.glob('*.json')))


def _load_case(root: Path, identity: str) -> tuple[Path, CasePlan]:
    directory = case_dir(root, identity)
    binding = read_record(directory / 'submission.json')
    plan = CasePlan.model_validate(binding['plan'])
    if plan.digest != binding['plan_digest'] or plan != preflight_case(plan.request):
        raise ValueError('Case plan integrity or version differs')
    return directory, plan


def _execute(root, identity, plan, journal, saver=None) -> CaseResult:
    graph = case_graph(plan.request, journal, saver)
    config = {'configurable': {'thread_id': identity}, 'recursion_limit': 32}
    saved = graph.get_state(config) if saver else None
    payload = ({'inventory': read_record(journal.directory / 'inventory.json')['matters']}
               if not saved or not saved.values else None)
    try:
        state = graph.invoke(payload, config=config) if not saved or saved.next or payload else saved.values
        if state['diagnostic']:
            disposition, reason, admission = 'diagnostic_only', 'material documentary issue', None
        else:
            disposition, reason, admission = _admit(root, identity, plan, journal, state)
    except Cancelled as error:
        disposition, reason, admission = 'cancelled', str(error), None
    except BudgetExceeded as error:
        disposition, reason, admission = 'limits_reached', str(error), None
    except (AttemptFailure, ValueError) as error:
        disposition, reason, admission = 'failed', str(error), None
    attempts, reserved, reported = journal.usage()
    return CaseResult(case_id=identity, disposition=disposition, reason=reason, admission=admission,
                      criteria=criteria_results(plan.request.criteria, admission.reference if admission else None),
                      attempts=attempts, reserved_usd=reserved, reported_usd=reported,
                      receipt_digests=journal.digests())


def _admit(root, identity, plan, journal, state):
    reference = Reference.model_validate(state['reference'])
    matter = MatterPlan.model_validate(state['matter'])
    admission = Admission(case_id=identity, revision=state['revision'], qualification=plan.request.qualification,
                          visibility=plan.request.visibility, setting=matter.setting,
                          contribution=matter.contribution, reference=reference)
    root = private_root(root)
    path = root / 'v5-admissions' / f'{identity}.json'
    if journal.replay:
        if path.exists() and Admission.model_validate_json(path.read_bytes()) == admission:
            return 'admitted', 'qualified under the frozen admission policy', admission
        exclusion = read_record(journal.directory / 'exclusion.json')
        other = root / 'v5-admissions' / f'{TypeAdapter(Key).validate_python(exclusion["duplicate_of"])}.json'
        if other != path and _documentary_identity(Admission.model_validate_json(other.read_bytes())) == _documentary_identity(admission):
            return 'rejected', 'duplicate frozen documentary history', None
        raise ValueError('Retained admission or exclusion differs')
    with locked(root / '.v5-admission.lock'):
        duplicate = next((row for row in admitted_cases(root) if row.case_id != identity and
                          _documentary_identity(row) == _documentary_identity(admission)), None)
        if duplicate:
            put_record(journal.directory / 'exclusion.json', {'duplicate_of': duplicate.case_id})
            return 'rejected', 'duplicate frozen documentary history', None
        put_record(path, admission.model_dump(mode='json'))
    return 'admitted', 'qualified under the frozen admission policy', admission


def _documentary_identity(admission: Admission) -> str:
    return value_digest(sorted((source.title, source.text) for source in admission.reference.sources))
