"""Primary single-Matter interface. Retained artifacts own admission and replay."""
from collections import Counter
from concurrent.futures import Executor, Future
from decimal import Decimal
import fcntl
from importlib.metadata import version
from pathlib import Path
from platform import python_version
import subprocess
from typing import Literal

from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import TypeAdapter

from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.fixtures import ROOT
from private_client_graph.research.retained_inputs import value_digest

from ..provider_funding import funds_for
from .contracts import (Admission, CaseRequest, CaseResult, Contract, Disposition, DisputeReview, Key, MatterPlan,
                        ObjectiveOutcome, PanelDiagnostics, Qualification, QualificationDiagnostic, Reference)
from .evidence_resources import CaseOpenRouter, native_evidence_route
from .providers import (
    PRICE_POLICY, CaseProvider, OpenRouter, ProviderResponse, committed_construction_route,
    requires_cross_family_panel, resolve_qualification,
)
from .qualification import criteria_results, votes
from .remediation import RemediationFailure
from .reviewer import REVIEWER_CONTRACT, ReviewerResponse, canonicalize_review
from .storage import (AttemptFailure, Cancelled, CaseCapacity, Journal, JournalIntegrityError, LiveAuthority,
                      bind_live_authority, case_dir, locked, private_root, put_record, read_record, retry_slot)
from .terminal_diagnostics import qualification_diagnostics
from .vote_comparison import documentary_vote_reviews
from .workflow import PROMPTS, case_graph, validate_stage_output


# The expanded profile changed two files. The previous bounded path has identical runtime semantics.
_PRE_EXPANSION_CASE_PROTOCOL = {
    'private_client_graph/research/benchmark_v5/case.py':
        '56a927cb5ab140ea6a1a78257e940b97ea780b4f0df100969c2789d45dce79d1',
    'private_client_graph/research/benchmark_v5/contracts.py':
        'cadc1602df88b5e97323fc5d851c1a90e73d0922884f607727cf5808b1a61475',
}


class CasePlan(Contract):
    version: Literal['pcg-v5-case-v13'] = 'pcg-v5-case-v13'
    pricing_policy: str = PRICE_POLICY
    request: CaseRequest
    prompt_digest: str
    protocol_files: dict[str, str]
    dependencies: dict[str, str]

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def preflight_case(request: CaseRequest) -> CasePlan:
    _check_coordination(request)
    if request.qualification.adjudication_contract and not _independent_evidence(request.qualification):
        raise ValueError('Paired passage contributions require the committed native Evidence adjudicator to be independent')
    if request.qualification.citation_selection:
        tool_policy = request.limits.tool_execution
        if tool_policy is None or 'review' not in tool_policy.stages:
            raise ValueError('Citation selection requires the retained reviewer correction loop')
    for criterion in request.criteria:
        if criterion.unit == 'sources' and criterion.minimum > request.qualification.max_sources:
            raise ValueError('Minimum Source count exceeds the qualification configuration')
    case_files = ('agent_execution.py', 'artifact_tools.py', 'case.py', 'contracts.py', 'coordination.py', 'construction_tools.py',
                  'evidence_resources.py', 'provider_errors.py', 'providers.py',
                  'qualification.py', 'reflection_execution.py', 'reflection_findings.py', 'remediation.py', 'reviewer.py', 'storage.py',
                  'terminal_diagnostics.py', 'vote_comparison.py', 'workflow.py')
    shared_files = ('benchmark_v3/exploratory_consensus.py', 'private_client_graph/evaluation.py',
                    'private_client_graph/graph.py', 'private_client_graph/extraction/recovery_search.py',
                    'pyproject.toml', 'uv.lock')
    files = [Path(__file__).with_name(name) for name in case_files]
    files.extend(ROOT / name for name in shared_files)
    files.extend(sorted((ROOT / 'private_client_graph/models').rglob('*.py')))
    reflection = request.coordination.reflection if request.coordination else None
    if reflection and reflection.progress:
        files.extend((Path(__file__).with_name('reflection_progress.py'), Path(__file__).parents[1] / 'progress.py'))
    protocol = {path.relative_to(ROOT).as_posix(): checksum(path.read_bytes()) for path in files}
    profile = resolve_qualification(request.qualification).model_copy(update={'reviewer_contract': REVIEWER_CONTRACT})
    request = request.model_copy(update={'qualification': profile})
    packages = ('pydantic', 'pydantic-core', 'httpx2', 'langgraph', 'langgraph-checkpoint-sqlite')
    return CasePlan(request=request, prompt_digest=value_digest(PROMPTS), protocol_files=protocol,
                    dependencies={'python': python_version(), **{name: version(name) for name in packages}})


def _check_coordination(request: CaseRequest) -> None:
    if request.limits.native_construction and (
            not request.coordination or not request.coordination.reflection or
            not committed_construction_route(request.qualification.designer)):
        raise ValueError('Native construction requires reflective coordination and the committed frontier route')
    if request.reflection_draft:
        if not request.limits.native_construction or request.visibility != 'development':
            raise ValueError('Matched drafts require synthetic development Cases with native reflection')
        if len(request.reflection_draft.sources) > request.qualification.max_sources:
            raise ValueError('Matched draft Source count exceeds the qualification configuration')
    if not request.coordination:
        return
    if request.coordination.version == 'pcg-v5-objective-v2' and not request.limits.native_construction:
        raise ValueError('Record-based completion requires native construction tools')
    reflection = request.coordination.reflection
    if reflection and reflection.proportionate and request.reflection_draft:
        raise ValueError('Essential Source assignments require a fresh native design')
    if reflection and reflection.findings and not reflection.execution:
        raise ValueError('Tracked reflection findings require bounded native reflection execution')
    if reflection and reflection.findings and reflection.draft_repairs and reflection.draft_turns < 2:
        raise ValueError('Tracked draft repair requires a subsequent reflection turn')
    if reflection and reflection.execution and not request.limits.native_construction:
        raise ValueError('Reflection execution requires native construction tools')
    profile = request.qualification
    limits = request.limits
    if request.visibility != 'development' or not _independent_evidence(profile):
        raise ValueError('Objective coordination requires a development Case and independent native Evidence route')
    if limits.native_construction and requires_cross_family_panel(profile.designer):
        seats_by_family = Counter(seat.route.family for seat in profile.seats)
        if max(seats_by_family.values()) >= profile.threshold:
            raise ValueError('This frontier profile requires a cross-family reviewer majority')
    if limits.total_input_tokens is None or limits.total_output_tokens is None:
        raise ValueError('Objective coordination requires aggregate token ceilings')
    for correction in (limits.tool_execution, limits.remediation):
        if correction and {'utility', 'coordinate', 'extension', 'reflect', 'audit_construction',
                           'verify_construction'}.intersection(correction.stages):
            raise ValueError('Objective roles use their own bounded action contract')


def _independent_evidence(profile: Qualification) -> bool:
    construction_and_review = {profile.designer.family, profile.author.family, *(seat.route.family for seat in profile.seats)}
    return native_evidence_route(profile.adjudicator) and profile.adjudicator.family not in construction_and_review


def submit_case(root: Path, plan: CasePlan, *, request_key: str,
                authority: LiveAuthority | None = None) -> str:
    root = private_root(root)
    if preflight_case(plan.request) != plan:
        raise ValueError('Case plan differs from the available versioned execution contract')
    if authority and (authority.plan_digest != plan.digest or authority.task_cap <= 0
                      or not authority.approval_reference.strip()):
        raise ValueError('Authorization must bind the exact plan and shared allowance')
    if authority and (capacity := authority.case_capacity) and (
            request_key != capacity.operation or plan.request.limits.attempts > capacity.attempts
            or plan.request.limits.max_usd > capacity.usd):
        raise ValueError('Case limits or request key differ from the Coordinator capacity commitment')
    if plan.request.visibility == 'untouched' and not authority:
        raise ValueError('Untouched cases require explicit owner authorization')
    identity = value_digest(['pcg-v5-case', TypeAdapter(Key).validate_python(request_key)])[:32]
    directory = case_dir(root, identity)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    record = {'plan': plan.model_dump(mode='json'), 'plan_digest': plan.digest,
              'authority': authority.model_dump(mode='json') if authority else None}
    with locked(directory / '.case.lock'):
        submission = directory / 'submission.json'
        if submission.exists():
            if read_record(submission) != record:
                raise ValueError('The request key already binds another case plan or authority')
        elif authority:
            funds_for(root)
        put_record(submission, record)
        if authority:
            bind_live_authority(root, identity, authority, kind='v5-case')
        if not (directory / 'runtime.json').exists():
            put_record(directory / 'runtime.json', _runtime_origin())
        if not (directory / 'inventory.json').exists():
            put_record(directory / 'inventory.json', {'matters': [
                {'setting': row.setting, 'contribution': row.contribution}
                for row in admitted_cases(root)
            ]})
    return identity


def dispatch_case(root: Path, identity: str, provider: CaseProvider, *, executor: Executor,
                  owner_reference: str | None = None) -> Future[CaseResult]:
    """Schedule a submitted case on the caller's bounded worker pool."""
    return executor.submit(continue_case, root, identity, provider, owner_reference=owner_reference)


def continue_case(root: Path, identity: str, provider: CaseProvider, *,
                  owner_reference: str | None = None) -> CaseResult:
    directory, plan = _load_case(root, identity)
    _require_case_visibility(directory, plan, owner_reference)
    with locked(directory / '.case.lock'):
        if (directory / 'result.json').exists():
            return case_result(root, identity, owner_reference=owner_reference)
        authority = read_record(directory / 'submission.json')['authority']
        if isinstance(provider, OpenRouter) and not authority:
            raise ValueError('Authorized live execution is required before dispatch')
        if authority:
            funds_for(root)
        if type(provider) is OpenRouter and native_evidence_route(plan.request.qualification.adjudicator):
            provider = CaseOpenRouter(provider._api_key)
        journal = Journal(directory, plan.request.limits, provider, staged_completion=_staged_completion(directory))
        journal.reconcile_live()
        with SqliteSaver.from_conn_string(str(directory / 'checkpoint.sqlite')) as saver:
            outcome = _execute(root, identity, plan, journal, saver)
        put_record(directory / 'result.json', outcome.model_dump(mode='json'))
        return outcome


def verify_case(root: Path, identity: str, *, owner_reference: str | None = None) -> CaseResult:
    directory, plan = _load_case(root, identity, historical=True)
    result = case_result(root, identity, owner_reference=owner_reference)
    journal = Journal(directory, plan.request.limits, None, replay=True, staged_completion=_staged_completion(directory))
    journal.reconcile_live()
    if journal.digests() != result.receipt_digests:
        raise ValueError('Case receipt inventory or integrity differs')
    replay = _execute(root, identity, plan, journal)
    if replay != result:
        raise ValueError('Case outcome differs from provider-free replay')
    return replay


def verified_case_usage(root: Path, identity: str, plan_digest: str, ledger: Path,
                        capacity: CaseCapacity) -> tuple[int, Decimal]:
    """Verify the native terminal cost receipts under the caller's shared task lock."""
    directory = case_dir(root, identity)
    binding = read_record(directory / 'submission.json')
    plan = CasePlan.model_validate(binding['plan'])
    result = CaseResult.model_validate(read_record(directory / 'result.json'))
    authority = binding['authority']
    approval = read_record(ledger / 'authorizations' / f'v5-{identity}.json')
    task_id = read_record(ledger / 'task.json')['task_id']
    if (plan.digest != plan_digest or binding['plan_digest'] != plan_digest or authority is None
            or authority['plan_digest'] != plan_digest or authority.get('case_capacity') != capacity.model_dump(mode='json')
            or plan.request.limits.attempts > capacity.attempts or plan.request.limits.max_usd > capacity.usd
            or approval != {**authority, 'task_id': task_id, 'kind': 'v5-case'} or result.case_id != identity):
        raise JournalIntegrityError('Case cost receipts differ from the approved capacity commitment')
    journal = Journal(directory, plan.request.limits, None, replay=True)
    if journal.digests() != result.receipt_digests:
        raise JournalIntegrityError('Case cost receipt inventory or integrity differs')
    attempts, reserved, charged = journal.verified_provider_usage(ledger)
    if (attempts, reserved) != (result.attempts, result.reserved_usd):
        raise JournalIntegrityError('Case accounting differs from the terminal receipt')
    return attempts, charged


def case_result(root: Path, identity: str, *, owner_reference: str | None = None) -> CaseResult:
    directory, plan = _load_case(root, identity, historical=True)
    _require_case_visibility(directory, plan, owner_reference)
    return CaseResult.model_validate_json((directory / 'result.json').read_bytes())


def case_status(root: Path, identity: str, *, owner_reference: str | None = None) -> dict:
    directory, plan = _load_case(root, identity)
    _require_case_visibility(directory, plan, owner_reference)
    if (directory / 'result.json').exists():
        return {'state': 'terminal', **case_result(root, identity, owner_reference=owner_reference).model_dump(mode='json')}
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


def cancel_case(root: Path, identity: str, *, owner_reference: str | None = None) -> None:
    directory, plan = _load_case(root, identity)
    _require_case_visibility(directory, plan, owner_reference)
    with locked(directory / '.dispatch.lock'):
        if not (directory / 'result.json').exists():
            put_record(directory / 'cancel.json', {'case_id': identity})


def admitted_cases(root: Path) -> tuple[Admission, ...]:
    return tuple(row for row in _all_admissions(root)
                 if row.visibility == 'development' or _case_released(private_root(root), row.case_id))


def _all_admissions(root: Path) -> tuple[Admission, ...]:
    directory = private_root(root) / 'v5-admissions'
    return tuple(Admission.model_validate_json(path.read_bytes()) for path in sorted(directory.glob('*.json')))


def _require_case_visibility(directory: Path, plan: CasePlan, owner_reference: str | None) -> None:
    if plan.request.visibility == 'development' or _case_released(directory.parent.parent, directory.name):
        return
    authority = read_record(directory / 'submission.json').get('authority') or {}
    if not owner_reference or owner_reference != authority.get('approval_reference'):
        raise ValueError('Untouched case requires its retained owner authorization')


def _case_released(root: Path, identity: str) -> bool:
    return any(identity in _snapshot_release(root, path.stem) for path in (root / 'v5-releases').glob('*.json'))


def _snapshot_release(root: Path, digest: str) -> tuple[str, ...]:
    from .snapshot import Snapshot

    path = root / 'v5-releases' / f'{digest}.json'
    if not path.is_file():
        return ()
    snapshot = Snapshot.model_validate(read_record(root / 'v5-snapshots' / f'{digest}.json'))
    owner = read_record(root / 'v5-snapshot-owners' / f'{digest}.json')['owner_reference']
    identities = tuple(identity for identity, _ in snapshot.roster)
    expected = {'snapshot': digest, 'cases': list(identities), 'owner_reference': owner, 'scope': 'development'}
    if (snapshot.digest != digest or snapshot.selection.purpose != 'untouched'
            or not owner or read_record(path) != expected):
        raise ValueError('Release differs from the retained untouched Snapshot commitment')
    return identities


def _staged_completion(directory: Path) -> bool:
    authority = read_record(directory / 'submission.json')['authority']
    return bool(authority and authority.get('staged_completion'))


def _runtime_origin() -> dict:
    try:
        revision = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT,
                                  capture_output=True, text=True, check=True).stdout.strip()
        status = subprocess.run(['git', 'status', '--porcelain'], cwd=ROOT,
                                capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return {'git_sha': None, 'dirty': None}
    return {'git_sha': revision, 'dirty': bool(status)}


def _load_case(root: Path, identity: str, *, historical: bool = False) -> tuple[Path, CasePlan]:
    directory = case_dir(root, identity)
    binding = read_record(directory / 'submission.json')
    if binding['plan'].get('version') != CasePlan.model_fields['version'].default:
        raise _runtime_mismatch(directory)
    plan = CasePlan.model_validate(binding['plan'])
    if plan.digest != binding['plan_digest']:
        raise ValueError('Case plan integrity differs')
    current = preflight_case(plan.request)
    if plan != current and not (historical and (directory / 'result.json').is_file()
                                and _matches_previous_case_protocol(plan, current)):
        raise _runtime_mismatch(directory)
    return directory, plan


def _expanded_reflection(request: CaseRequest) -> bool:
    reflection = request.coordination.reflection if request.coordination else None
    return reflection is not None and reflection.version != 'pcg-v5-construction-reflection-v1'


def _matches_previous_case_protocol(retained: CasePlan, current: CasePlan) -> bool:
    if _expanded_reflection(retained.request):
        return False
    previous = current.model_copy(update={
        'protocol_files': current.protocol_files | _PRE_EXPANSION_CASE_PROTOCOL,
    })
    return retained == previous


def _runtime_mismatch(directory: Path) -> ValueError:
    origin = directory / 'runtime.json'
    revision = read_record(origin).get('git_sha') if origin.exists() else None
    return ValueError(f'Case execution contract differs; use the retained checkout and runtime ({revision or "unavailable"})')


def _execute(root, identity, plan, journal, saver=None) -> CaseResult:
    graph = case_graph(plan.request, journal, saver)
    reflection = plan.request.coordination.reflection if plan.request.coordination else None
    steps = 100 if reflection and (reflection.proportionate or reflection.version == 'pcg-v5-construction-reflection-v3') else (
        64 if _expanded_reflection(plan.request) else 32)
    config = {'configurable': {'thread_id': identity},
              'recursion_limit': steps}
    saved = graph.get_state(config) if saver else None
    payload = ({'inventory': read_record(journal.directory / 'inventory.json')['matters']}
               if not saved or not saved.values else None)
    disposition: Disposition
    state: dict = {}
    try:
        state = graph.invoke(payload, config=config) if not saved or saved.next or payload else saved.values
        if state.get('draft_route') == 'stop':
            disposition, reason, admission = 'failed', state['draft_feedback']['reason'], None
        elif state['diagnostic']:
            reason = (state.get('qualification_failure') if plan.request.terminal_diagnostics else None)
            disposition, reason, admission = 'diagnostic_only', reason or 'material documentary issue', None
        else:
            disposition, reason, admission = _admit(root, identity, plan, journal, state)
    except Cancelled as error:
        disposition, reason, admission = 'cancelled', str(error), None
    except BudgetExceeded as error:
        disposition, reason, admission = 'limits_reached', str(error), None
    except RemediationFailure as error:
        disposition, reason, admission = ('diagnostic_only' if error.diagnostic else 'failed'), str(error), None
    except (AttemptFailure, ValueError) as error:
        disposition, reason, admission = 'failed', str(error), None
    attempts, reserved, reported = journal.usage()
    criteria = criteria_results(plan.request.criteria, admission.reference if admission else None)
    panels = _panels(journal, plan.request.qualification)
    objective = None
    if plan.request.coordination:
        decision = state.get('objective_decision', {})
        criteria_met = admission is not None and all(row.met for row in criteria)
        completed = bool(criteria_met and decision.get('ready'))
        reserved_inputs, reserved_outputs = journal.reserved_tokens()
        objective = ObjectiveOutcome(
            status='completed' if completed else 'incomplete',
            reason=decision.get('reason', reason) if disposition in {'admitted', 'diagnostic_only'} else reason,
            scientific_admission=admission is not None, criteria_met=criteria_met,
            utility=decision.get('utility'),
            qualification_rounds=sum(any(seat != 'not_dispatched' for seat in panel.seats.values())
                                     for panel in panels),
            reserved_input_tokens=reserved_inputs, reserved_output_tokens=reserved_outputs,
        )
    disputes = tuple(DisputeReview.model_validate(read_record(path))
                     for path in sorted(journal.directory.glob('disputes-*.json')))
    diagnostics: tuple[QualificationDiagnostic, ...] = ()
    if plan.request.terminal_diagnostics:
        diagnostics = qualification_diagnostics(
            journal.directory, panels, disputes, threshold=plan.request.qualification.threshold,
            needs_proposition=plan.request.objective == 'relationship_coverage',
            utility=objective.utility if objective else None,
            qualification_failure=state.get('qualification_failure'),
            objective_completed=objective.status == 'completed' if objective else admission is not None)
    return CaseResult(case_id=identity, disposition=disposition, reason=reason, admission=admission,
                      criteria=criteria, panels=panels, objective_outcome=objective, disputes=disputes,
                      diagnostics=diagnostics,
                      attempts=attempts, reserved_usd=reserved, reported_usd=reported,
                      receipt_digests=journal.digests())


def _panels(journal: Journal, profile: Qualification) -> tuple[PanelDiagnostics, ...]:
    panels = []
    directory = journal.directory / 'attempts'
    for frozen in sorted(journal.directory.glob('sources-*.json')):
        revision = int(frozen.stem.removeprefix('sources-'))
        statuses = {}
        valid = {}
        source_ids = tuple(source['id'] for source in read_record(frozen)['sources'])
        for seat in profile.seats:
            slot = f'r{revision}-review-{seat.id}'
            if journal.has_attempt(retry_slot(slot)):
                slot = retry_slot(slot)
            terminal = directory / f'{slot}.terminal.json'
            if terminal.exists():
                corrected = read_record(terminal).get('artifact')
                if corrected is None:
                    statuses[seat.id] = 'malformed'
                else:
                    valid[seat.id] = canonicalize_review(ReviewerResponse.model_validate(corrected), source_ids=source_ids)
                    statuses[seat.id] = 'valid'
                continue
            receipt = directory / f'{slot}.result.json'
            if not receipt.exists():
                statuses[seat.id] = 'uncertain' if journal.has_attempt(slot) else 'not_dispatched'
                continue
            retained = read_record(receipt)
            if retained['failure']:
                statuses[seat.id] = 'failed'
                continue
            try:
                response = ProviderResponse.model_validate(retained['response'])
                observations = validate_stage_output(response, ReviewerResponse)
                valid[seat.id] = canonicalize_review(observations, source_ids=source_ids)
            except ValueError:
                statuses[seat.id] = 'malformed'
            else:
                statuses[seat.id] = 'valid'
        if profile.vote_comparison:
            sources = tuple(Source.model_validate(row) for row in read_record(frozen)['sources'])
            valid = documentary_vote_reviews(valid, sources)
        panels.append(PanelDiagnostics.model_validate({'revision': revision, 'seats': statuses,
                                                      'votes': votes(valid)}))
    return tuple(panels)


def _admit(root, identity, plan, journal, state) -> tuple[Disposition, str, Admission | None]:
    reference = Reference.model_validate(state['reference'])
    matter = MatterPlan.model_validate(state['matter'])
    admission = Admission(case_id=identity, revision=state['revision'], qualification=plan.request.qualification,
                          visibility=plan.request.visibility, setting=matter.setting,
                          contribution=matter.contribution, documentary_independence=matter.documentary_independence,
                          reference=reference)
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
        duplicate = next((row for row in _all_admissions(root) if row.case_id != identity and
                          _documentary_identity(row) == _documentary_identity(admission)), None)
        if duplicate:
            put_record(journal.directory / 'exclusion.json', {'duplicate_of': duplicate.case_id})
            return 'rejected', 'duplicate frozen documentary history', None
        put_record(path, admission.model_dump(mode='json'))
    return 'admitted', 'qualified under the frozen admission policy', admission


def _documentary_identity(admission: Admission) -> str:
    return value_digest(sorted((source.title, source.text) for source in admission.reference.sources))
