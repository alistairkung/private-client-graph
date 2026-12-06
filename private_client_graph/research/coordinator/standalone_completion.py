"""Resume the single retained standalone round with three verified enrollments."""
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field

from private_client_graph.research.benchmark_v5.contracts import CaseResult, Contract, Key, MatterPlan, ReflectionDraft
from private_client_graph.research.benchmark_v5.retained_case import RetainedAdmission
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.retained_inputs import value_digest


class RetainedEnrollment(Contract):
    slot: Key
    admission: RetainedAdmission
    eligibility_digest: str = Field(pattern=r'^[a-f0-9]{64}$')


@dataclass(frozen=True)
class EnrolledCase:
    binding: RetainedEnrollment
    result: CaseResult
    eligibility: dict
    objective: str | None = None

    @property
    def case_record(self) -> dict:
        request = {'cohort': self.eligibility['cohort']}
        if self.objective is not None:
            request['objective'] = self.objective
        return {'case_id': self.result.case_id, 'request': request, 'retained': True}


@dataclass(frozen=True)
class ControlRecovery:
    case_id: str
    cohort: str
    brief: str
    objective: str
    draft: ReflectionDraft


class StandaloneCompletion(Contract):
    version: Literal['pcg-standalone-complete-roster-v1'] = 'pcg-standalone-complete-roster-v1'
    source_root: Path
    source_grant: str = Field(pattern=r'^[a-f0-9]{64}$')
    source_terminal: str = Field(pattern=r'^[a-f0-9]{64}$')
    enrollments: tuple[RetainedEnrollment, ...] = Field(min_length=3, max_length=3)
    control_slot: Key
    control_draft_digest: str = Field(pattern=r'^[a-f0-9]{64}$')

    def verify(self) -> tuple[tuple[EnrolledCase, ...], ControlRecovery]:
        from .authority import open_grant
        from .standalone_execution import retained_round
        from .study import study_directory, verify_study

        root = self.source_root
        if not root.is_absolute() or root.resolve() != root or not (root / 'live-task.json').is_file():
            raise JournalIntegrityError('Completion requires the original standalone continuation custody')
        grant, _ = open_grant(root)
        profile = grant.spec.standalone_execution
        if (grant.digest != self.source_grant or profile is None
                or profile.prospective is not None or profile.completion is not None):
            raise JournalIntegrityError('Completion must bind the prior standalone grant')
        round_plan = retained_round()
        directory = study_directory(root) / 'rounds' / round_plan.round_id
        replay = verify_study(root)
        terminal = replay['status']['terminal']
        if (terminal is None or terminal['reason'] == 'integrity_stop'
                or value_digest(terminal) != self.source_terminal
                or replay['rounds'].get(round_plan.round_id, {}).get('verdict') != 'inconclusive'
                or any((directory / name).exists() for name in ('snapshot.json', 'baseline-run.json', 'treatment-run.json'))):
            raise JournalIntegrityError('Completion requires a settled and unevaluated standalone round')
        decisions = {row['slot']: row for row in replay['status']['round_progress'][round_plan.round_id]['eligibility']
                     if row['eligible']}
        if len(decisions) != 3 or set(decisions) != {entry.slot for entry in self.enrollments}:
            raise JournalIntegrityError('Completion must carry the three existing enrollments')
        carried = tuple(_enrolled(root, directory, entry, decisions[entry.slot]) for entry in self.enrollments)
        counts = Counter(row.eligibility['cohort'] for row in carried)
        missing = [cohort for cohort in round_plan.cohorts if counts[cohort.name] != cohort.count]
        if (len({row.binding.admission.documentary_digest for row in carried}) != 3
                or len(missing) != 1 or not missing[0].control or counts[missing[0].name] != 0):
            raise JournalIntegrityError('Completion requires three independent histories and one outstanding control')
        recovery = _recovery(root, directory, self.control_slot, missing[0].name)
        if value_digest(recovery.draft.model_dump(mode='json')) != self.control_draft_digest:
            raise JournalIntegrityError('Retained control Source bytes differ from the completion grant')
        return carried, recovery


def _enrolled(root: Path, directory: Path, entry: RetainedEnrollment, eligibility: dict) -> EnrolledCase:
    commission = read_record(directory / 'cases' / f'{entry.slot}.json')
    admission = entry.admission
    if (commission['case_id'] != admission.case_id or commission['request']['cohort'] != eligibility['cohort']
            or eligibility['case_id'] != admission.case_id or value_digest(eligibility) != entry.eligibility_digest):
        raise JournalIntegrityError('Retained eligibility differs from the bound native decision')
    if commission.get('retained'):
        if read_record(root / 'v5-retained-cases' / f'{admission.case_id}.json') != admission.model_dump(mode='json'):
            raise JournalIntegrityError('Retained enrollment must resolve to the original Case custody')
    elif admission.source_root != root:
        raise JournalIntegrityError('Retained enrollment must resolve to the selected native commission')
    return EnrolledCase(entry, admission.result(), eligibility)


def _recovery(root: Path, directory: Path, slot: str, cohort: str) -> ControlRecovery:
    commission = read_record(directory / 'cases' / f'{slot}.json')
    request = commission['request']
    case_id = commission['case_id']
    case = root / 'v5-cases' / case_id
    outcome = CaseResult.model_validate(read_record(case / 'result.json'))
    if (request['cohort'] != cohort or commission.get('retained') or outcome.disposition != 'failed'
            or outcome.admission is not None or outcome.objective_outcome is None
            or outcome.objective_outcome.qualification_rounds != 0 or list(case.glob('sources-*.json'))
            or not (case / 'attempts' / 'draft-reflection-stop.json').is_file()
            or (directory / 'eligibility' / f'{slot}.json').exists()):
        raise JournalIntegrityError('Recover only the unadmitted, replayed pre-freeze draft of the missing control')
    attempts = case / 'attempts'
    matter = MatterPlan.model_validate(read_record(attempts / 'design.terminal.json')['artifact'])
    sources = [{'id': brief.id, **read_record(attempts / f'r0-author-{brief.id}.terminal.json')['artifact']}
               for brief in matter.sources]
    draft = ReflectionDraft.model_validate({'matter': matter, 'sources': sources})
    return ControlRecovery(case_id, cohort, request['brief'], request['objective'], draft)
