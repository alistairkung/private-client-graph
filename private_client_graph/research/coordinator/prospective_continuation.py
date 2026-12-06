"""Bind the original prospective enrollment and one unevaluated documentary draft."""
from pathlib import Path
from typing import Final, Literal

from pydantic import Field

from private_client_graph.research.benchmark_v5.contracts import CaseResult, Contract, ReflectionDraft
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.retained_inputs import value_digest

from .standalone_completion import ControlRecovery, EnrolledCase, RetainedEnrollment, _enrolled

CONTINUATION_PROFILE: Final = 'pcg-standalone-prospective-continuation-v1'
COHORTS = ('mechanism_history_A', 'mechanism_history_B', 'control_history_A', 'control_history_B')


def _overlaps(left: Path, right: Path) -> bool:
    return left.is_relative_to(right) or right.is_relative_to(left)


class ProspectiveContinuation(Contract):
    version: Literal['pcg-standalone-prospective-continuation-v1'] = CONTINUATION_PROFILE
    execution_root: Path
    source_grant: str = Field(pattern=r'^[a-f0-9]{64}$')
    source_terminal: str = Field(pattern=r'^[a-f0-9]{64}$')
    enrollment: RetainedEnrollment
    draft_slot: Literal['commission_04'] = 'commission_04'
    draft_digest: str = Field(pattern=r'^[a-f0-9]{64}$')

    def check_root(self, root: Path) -> None:
        source = self.enrollment.admission.source_root
        if (root != self.execution_root or not root.is_absolute() or root.resolve() != root
                or _overlaps(root, source)):
            raise JournalIntegrityError('Continuation requires its frozen execution root outside the original custody')

    def verify(self, commitment: str) -> tuple[EnrolledCase, ControlRecovery]:
        from .authority import open_grant
        from .study import study_directory

        admission = self.enrollment.admission
        root = admission.source_root
        self.check_root(self.execution_root)
        if admission.runtime is None or not (root / 'live-task.json').is_file():
            raise JournalIntegrityError('The continuation requires the original prospective runtime and custody')
        grant, _ = open_grant(root)
        profile = grant.spec.standalone_execution
        if (grant.digest != self.source_grant or grant.revision != admission.runtime.revision or profile is None
                or profile.prospective is None or profile.continuation or profile.precommitment != commitment):
            raise JournalIntegrityError('The continuation does not bind the original prospective grant')
        archive = grant.spec.overnight.root if grant.spec.overnight else profile.prospective.checkpoint_root
        if _overlaps(self.execution_root, archive) or _overlaps(self.execution_root, admission.runtime.checkout):
            raise JournalIntegrityError('Use a continuation root outside the original study and runtime archive')
        plan = grant.standalone_round()
        if tuple(cohort.name for cohort in plan.cohorts) != COHORTS:
            raise JournalIntegrityError('The continuation requires its original four precommitted cohorts')
        directory = study_directory(root) / 'rounds' / plan.round_id
        replay = admission.runtime.verify('private_client_graph.research.coordinator', root)
        terminal = replay['status']['terminal']
        if (terminal is None or terminal['reason'] == 'integrity_stop'
                or value_digest(terminal) != self.source_terminal
                or replay['rounds'].get(plan.round_id, {}).get('verdict') != 'inconclusive'
                or any((directory / name).exists() for name in ('snapshot.json', 'baseline-run.json', 'treatment-run.json'))):
            raise JournalIntegrityError('The prospective study must be settled and closed without Evaluation')
        eligible = [row for row in replay['status']['round_progress'][plan.round_id]['eligibility'] if row['eligible']]
        if len(eligible) != 1 or (eligible[0]['slot'], eligible[0]['cohort']) != (self.enrollment.slot, COHORTS[0]):
            raise JournalIntegrityError('The continuation must carry the original Mechanism A enrollment')
        enrolled = _enrolled(root, directory, self.enrollment, eligible[0])
        if enrolled.result.admission is None or len(enrolled.result.admission.reference.proofs) != 14:
            raise JournalIntegrityError('Mechanism A must retain all fourteen formal Evidence targets')
        commission = read_record(directory / 'cases' / f'{self.enrollment.slot}.json')
        native = read_record(root / 'v5-cases' / admission.case_id / 'submission.json')['plan']['request']
        objective = commission['request']['objective']
        if objective != 'relationship_coverage' or native['objective'] != objective:
            raise JournalIntegrityError('Mechanism A must retain its original scorable relationship objective')
        enrolled = EnrolledCase(enrolled.binding, enrolled.result, enrolled.eligibility, objective)
        draft = retained_mechanism_draft(root, directory, self.draft_slot)
        if value_digest(draft.draft.model_dump(mode='json')) != self.draft_digest:
            raise JournalIntegrityError('The retained Mechanism B draft or its findings differ from the grant')
        return enrolled, draft


def retained_mechanism_draft(root: Path, directory: Path, slot: str) -> ControlRecovery:
    """Recover the final pre-freeze request after replay of the original Case."""
    commission = read_record(directory / 'cases' / f'{slot}.json')
    case_id = commission['case_id']
    request = commission['request']
    case = root / 'v5-cases' / case_id
    outcome = CaseResult.model_validate(read_record(case / 'result.json'))
    attempts = case / 'attempts'
    stop = read_record(attempts / 'draft-reflection-stop.json')
    if (request['cohort'] != COHORTS[1] or commission.get('retained') or outcome.disposition != 'failed'
            or outcome.admission is not None or outcome.objective_outcome is None
            or outcome.objective_outcome.qualification_rounds or list(case.glob('sources-*.json'))
            or (directory / 'eligibility' / f'{slot}.json').exists() or stop.get('status') != 'progress_limit'):
        raise JournalIntegrityError('Only the unevaluated Mechanism B pre-freeze draft is recoverable')
    turns = tuple(attempts.glob('r0-reflect-*.decision.json'))
    last = max(turns, key=lambda path: int(path.name.split('-')[2].split('.')[0]))
    decisions = read_record(last)
    packet = read_record(attempts / last.name.replace('.decision.json', '.start.json'))['request']['payload']
    findings = tuple(row for row in decisions['findings'] if row['disposition'] is None)
    if not findings or tuple(row['id'] for row in findings) != tuple(stop['outstanding_findings']):
        raise JournalIntegrityError('The retained draft does not match its unresolved reflection findings')
    draft = ReflectionDraft.model_validate({'matter': packet['matter'], 'sources': packet['sources'],
                                           'retained_findings': findings})
    if value_digest(packet['sources']) != decisions['draft_digest']:
        raise JournalIntegrityError('The retained pre-freeze Sources changed')
    return ControlRecovery(case_id, request['cohort'], request['brief'], request['objective'], draft)
