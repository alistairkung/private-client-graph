"""Bind the original prospective enrollment and one unevaluated documentary draft."""
from pathlib import Path
from typing import Final, Literal

from pydantic import Field

from private_client_graph.research.benchmark_v5.contracts import CaseResult, Contract, ReflectionDraft
from private_client_graph.research.benchmark_v5.retained_case import RetainedRuntime
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.retained_inputs import value_digest

from .standalone_completion import ControlRecovery, EnrolledCase, RetainedEnrollment, _enrolled

CONTINUATION_PROFILE: Final = 'pcg-standalone-prospective-continuation-v1'
ROSTER_CONTINUATION_PROFILE: Final = 'pcg-standalone-prospective-continuation-v2'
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

    @property
    def source_root(self) -> Path:
        return self.enrollment.admission.source_root

    @property
    def checkpoint_runtime(self) -> RetainedRuntime | None:
        return self.enrollment.admission.runtime

    def carried(self, commitment: str) -> tuple[tuple[EnrolledCase, ...], ControlRecovery | None]:
        enrolled, draft = self.verify(commitment)
        return (enrolled,), draft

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


class ProspectiveRosterContinuation(Contract):
    """Carry only the two eligible histories from the settled first continuation."""

    version: Literal['pcg-standalone-prospective-continuation-v2'] = ROSTER_CONTINUATION_PROFILE
    execution_root: Path
    source_root: Path
    source_runtime: RetainedRuntime
    source_grant: str = Field(pattern=r'^[a-f0-9]{64}$')
    source_terminal: str = Field(pattern=r'^[a-f0-9]{64}$')
    enrollments: tuple[RetainedEnrollment, RetainedEnrollment]

    @property
    def checkpoint_runtime(self) -> RetainedRuntime | None:
        return self.enrollments[0].admission.runtime

    def check_root(self, root: Path) -> None:
        archives = [self.source_root, self.source_runtime.checkout]
        for entry in self.enrollments:
            archives.append(entry.admission.source_root)
            if entry.admission.runtime:
                archives.append(entry.admission.runtime.checkout)
        if (root != self.execution_root or not root.is_absolute() or root.resolve() != root
                or any(_overlaps(root, archive) for archive in archives)):
            raise JournalIntegrityError('Roster continuation requires its frozen root outside retained custody')

    def carried(self, commitment: str) -> tuple[tuple[EnrolledCase, ...], None]:
        from .authority import open_grant
        from .study import study_directory

        root = self.source_root
        self.check_root(self.execution_root)
        if not root.is_absolute() or root.resolve() != root or not (root / 'live-task.json').is_file():
            raise JournalIntegrityError('Roster continuation requires the original continuation custody')
        grant, _ = open_grant(root)
        profile = grant.spec.standalone_execution
        if (grant.digest != self.source_grant or grant.revision != self.source_runtime.revision or profile is None
                or profile.prospective is None or not isinstance(profile.continuation, ProspectiveContinuation)
                or profile.precommitment != commitment or profile.continuation.enrollment != self.enrollments[0]
                or self.enrollments[1].admission.runtime != self.source_runtime
                or self.enrollments[1].admission.source_root != root
                or _overlaps(self.execution_root, profile.prospective.checkpoint_root)):
            raise JournalIntegrityError('Roster continuation differs from the retained scientific grant or Case custody')
        original, _ = open_grant(profile.continuation.source_root)
        if original.spec.overnight and _overlaps(self.execution_root, original.spec.overnight.root):
            raise JournalIntegrityError('Roster continuation cannot write inside the original overnight archive')
        plan = grant.standalone_round()
        directory = study_directory(root) / 'rounds' / plan.round_id
        replay = self.source_runtime.verify('private_client_graph.research.coordinator', root)
        terminal = replay['status']['terminal']
        if (tuple(cohort.name for cohort in plan.cohorts) != COHORTS
                or terminal is None or terminal['reason'] == 'integrity_stop'
                or value_digest(terminal) != self.source_terminal
                or replay['rounds'].get(plan.round_id, {}).get('verdict') != 'inconclusive'
                or any((directory / name).exists() for name in ('snapshot.json', 'baseline-run.json', 'treatment-run.json'))):
            raise JournalIntegrityError('Roster continuation requires a settled, unevaluated four-history round')
        decisions = [row for row in replay['status']['round_progress'][plan.round_id]['eligibility'] if row['eligible']]
        eligible = {row['cohort']: row for row in decisions}
        if len(decisions) != 2 or set(eligible) != {COHORTS[0], COHORTS[3]}:
            raise JournalIntegrityError('Roster continuation requires the existing Mechanism A and Control B enrollments')
        roster = tuple(_verified_enrollment(root, directory, entry, eligible[cohort], targets)
                       for entry, cohort, targets in zip(self.enrollments, (COHORTS[0], COHORTS[3]), (14, 12), strict=True))
        if (len({row.result.case_id for row in roster}) != 2
                or len({row.binding.admission.documentary_digest for row in roster}) != 2):
            raise JournalIntegrityError('Retained histories must be documentary-independent')
        return roster, None


def _verified_enrollment(root: Path, directory: Path, entry: RetainedEnrollment,
                         eligibility: dict, targets: int) -> EnrolledCase:
    if entry.slot != eligibility['slot']:
        raise JournalIntegrityError('Retained enrollment differs from its original slot')
    enrolled = _enrolled(root, directory, entry, eligibility)
    admission = enrolled.result.admission
    if admission is None or len(admission.reference.proofs) != targets:
        raise JournalIntegrityError('Retained enrollment differs from its original formal Evidence targets')
    case = entry.admission.source_root / 'v5-cases' / entry.admission.case_id
    objective = read_record(case / 'submission.json')['plan']['request']['objective']
    if objective != 'relationship_coverage':
        raise JournalIntegrityError('Retained enrollments must preserve the scorable relationship objective')
    return EnrolledCase(entry, enrolled.result, enrolled.eligibility, objective)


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
