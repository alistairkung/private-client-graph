"""Bind separately approved execution to a replayed Coordinator decision."""
from collections.abc import Callable
from pathlib import Path

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.retained_inputs import value_digest

from .authority import StudyPlan, open_grant, study_ledger
from .contracts import RoundPlan
from .rsi_contracts import ImplementationAdmission
from .rsi_rounds import round_lineage


CandidateDiffReview = Callable[[Path, str, str], bool]


def confirmed_decision_source(owner: StudyPlan) -> tuple[Path, StudyPlan]:
    """Find the proposal checkpoint even when spending authority has moved again."""
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.confirmed_execution and policy.live.baseline_recovery
    source = policy.live.baseline_recovery.source_root
    original, _ = open_grant(source)
    prior = original.spec.rsi_study
    if policy.live.confirmed_execution.resume_before_coding:
        if (not prior or not prior.live or not prior.live.baseline_recovery or not prior.live.confirmed_execution
                or prior.live.confirmed_execution.resume_before_coding):
            raise JournalIntegrityError('Recovery requires the original confirmed execution grant')
        source = prior.live.baseline_recovery.source_root
        original, _ = open_grant(source)
        prior = original.spec.rsi_study
    if (not prior or not prior.live or not prior.live.decision_continuation
            or not prior.live.decision_continuation.resume_team_proposal):
        raise JournalIntegrityError('Confirmed execution requires a completed proposal-correction checkpoint')
    return source, original


def confirmed_round(owner: StudyPlan, *, replay_decision: bool = False) -> tuple[RoundPlan, dict, dict]:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.confirmed_execution
    terms = policy.live.confirmed_execution
    source, original = confirmed_decision_source(owner)
    directory = study_ledger(source) / 'coordinator'
    path = directory / 'recursive-decision.json'
    if directory.resolve() != directory or not directory.is_relative_to(source):
        raise JournalIntegrityError('The confirmed decision is outside its trusted source custody')
    if path.is_symlink() or checksum(path.read_bytes()) != terms.decision_sha256:
        raise JournalIntegrityError('The source decision differs from the separately approved execution commitment')
    decision = read_record(path)
    if decision['team_decision']['decision'] != 'select' or decision['proposal']['kind'] != 'new_intervention_proposal':
        raise JournalIntegrityError('Only a selected new intervention can be executed')
    selected = decision['proposal']['proposal']
    plan = RoundPlan.model_validate(selected['plan'])
    if (plan.model_dump(mode='json') != selected['plan'] or selected['digest'] != terms.proposal_sha256
            or value_digest(selected['plan']) != terms.proposal_sha256
            or plan.round_id != terms.round_id or decision['proposal']['round_id'] != terms.round_id
            or not plan.intervention or plan.exploratory):
        raise JournalIntegrityError('The confirmed intervention differs from the owner-approved round')
    lineage = round_lineage(source, directory, original, plan)
    if (value_digest(lineage) != selected['lineage'] or lineage['incumbent'] != policy.baseline
            or lineage['comparator'] != policy.baseline or lineage['parent'] != policy.baseline
            or lineage['additional_ancestry']):
        raise JournalIntegrityError('Confirmed execution must use the sealed baseline as its parent and comparator')
    if replay_decision:
        from .rsi_continuation import verify_decision

        if verify_decision(source, directory, original) != decision:
            raise JournalIntegrityError('The confirmed proposal differs from the sealed Coordinator selection')
    return plan, selected, lineage


def require_candidate_review(directory: Path, owner: StudyPlan, admission: ImplementationAdmission,
                             review: CandidateDiffReview | None = None) -> None:
    path = directory / 'candidate-diff-review.json'
    record = {'grant': owner.digest, 'admission': admission.commitment,
              'parent': admission.parent, 'candidate': admission.candidate}
    if path.is_symlink() or admission.disposition != 'passed' or admission.trusted_tests is None:
        raise JournalIntegrityError('Candidate diff review requires the independently admitted Git seal')
    if not path.exists() and review is not None:
        policy = owner.spec.rsi_study
        assert policy is not None
        if not review(policy.repository, admission.parent, admission.candidate):
            raise JournalIntegrityError('Operator declined the admitted candidate diff')
        put_record(path, record)
    if not path.is_file() or read_record(path) != record:
        raise JournalIntegrityError('Treatment requires operator review of the independently admitted candidate diff')
