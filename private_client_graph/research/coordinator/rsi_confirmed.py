"""Bind separately approved execution to a replayed Coordinator decision."""
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.retained_inputs import value_digest

from .authority import StudyPlan, open_grant, study_ledger
from .contracts import RoundPlan
from .rsi_rounds import round_lineage


def confirmed_round(owner: StudyPlan, *, replay_decision: bool = False) -> tuple[RoundPlan, dict, dict]:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.confirmed_execution and policy.live.baseline_recovery
    terms = policy.live.confirmed_execution
    source = policy.live.baseline_recovery.source_root
    original, _ = open_grant(source)
    prior = original.spec.rsi_study
    if (not prior or not prior.live or not prior.live.decision_continuation
            or not prior.live.decision_continuation.resume_team_proposal):
        raise JournalIntegrityError('Confirmed execution requires a completed proposal-correction checkpoint')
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
