"""Read-only custody of one previously qualified development Case."""
from pathlib import Path

from pydantic import Field, TypeAdapter

from private_client_graph.research.retained_inputs import value_digest

from .contracts import CaseResult, Contract, Key
from .storage import JournalIntegrityError, private_root, read_record


class RetainedAdmission(Contract):
    source_root: Path
    case_id: Key
    result_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    admission_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    documentary_digest: str = Field(pattern=r'^[a-f0-9]{64}$')

    def result(self, *, replay: bool = False) -> CaseResult:
        from .case import _documentary_identity, case_result, verify_case

        origin = self.source_root
        if (not origin.is_absolute() or origin.resolve() != origin
                or not (origin / 'v5-cases' / self.case_id / 'submission.json').is_file()
                or (origin / 'v5-retained-cases' / f'{self.case_id}.json').exists()):
            raise JournalIntegrityError('Retained Case must resolve to its original native custody')
        result = (verify_case if replay else case_result)(origin, self.case_id)
        admission = result.admission
        if (result.disposition != 'admitted' or admission is None or admission.visibility != 'development'
                or not admission.reference.proofs or result.objective_outcome is None
                or result.objective_outcome.status != 'completed'
                or value_digest(result.model_dump(mode='json')) != self.result_digest
                or value_digest(admission.model_dump(mode='json')) != self.admission_digest
                or _documentary_identity(admission) != self.documentary_digest):
            raise JournalIntegrityError('Retained development admission or documentary lineage differs from the commitment')
        return result


def retained_admission(root: Path, identity: str) -> RetainedAdmission | None:
    identity = TypeAdapter(Key).validate_python(identity)
    path = root / 'v5-retained-cases' / f'{identity}.json'
    if not path.is_file():
        return None
    private_root(root)
    record = RetainedAdmission.model_validate(read_record(path))
    if record.case_id != identity or (root / 'v5-cases' / identity / 'submission.json').exists():
        raise JournalIntegrityError('Retained and native Case custody cannot overlap')
    return record


def case_with_custody(root: Path, identity: str, *, replay: bool = False,
                      owner_reference: str | None = None) -> CaseResult:
    from .case import case_result, verify_case

    if retained := retained_admission(root, identity):
        return retained.result(replay=replay)
    return (verify_case if replay else case_result)(root, identity, owner_reference=owner_reference)
