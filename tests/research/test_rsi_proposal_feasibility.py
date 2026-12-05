import pytest

from private_client_graph.research.coordinator.contracts import EvidenceGuardrail, Guardrails, Outcome
from private_client_graph.research.coordinator.rsi_feasibility import comparator_diagnostic, require_feasible_thresholds
from private_client_graph.research.coordinator.tool_feedback import ToolValidationError


def _score(lower, upper=None):
    return {'run_id': 'sealed-run', 'state': 'complete', 'graph_state': 'complete',
            'graph_f1': 0.9, 'evidence_adjusted_f1': lower if upper is None else None,
            'assessment': {} if upper is None else {
                'score_bounds': {'evidence_adjusted_f1': {'lower': lower, 'upper': upper}},
            }}


def _outcome(support, disconfirm, *, direction='increase'):
    return Outcome(metric='evidence_adjusted_f1', support_at_least=support,
                   disconfirm_at_most=disconfirm, direction=direction)


def test_live_absolute_targets_rejected_as_deltas():
    report = _score(0.8643234383536696)
    with pytest.raises(ToolValidationError) as rejected:
        require_feasible_thresholds(_outcome(0.87, 0.86), Guardrails(), report, 'sealed-baseline')
    details = rejected.value.rejection()['validation_feedback']['issues']
    assert [row['field'] for row in details] == ['outcome.support_at_least', 'outcome.disconfirm_at_most']
    assert all(row['code'] == 'unreachable_delta' for row in details)
    assert '0.1356765616463304' in str(rejected.value)
    assert 'sealed-baseline' in str(rejected.value)


@pytest.mark.parametrize(('direction', 'floor', 'ceiling'), [
    ('increase', -0.8, 0.2),
    ('decrease', -0.2, 0.8),
])
def test_exact_endpoints_are_reachable(direction, floor, ceiling):
    require_feasible_thresholds(_outcome(ceiling, floor, direction=direction),
                                Guardrails(), _score(0.8), 'baseline')


def test_bounded_score_requires_reachability_at_both_ends():
    outcome = _outcome(0.12, -0.6)
    report = _score(0.7, 0.9)
    diagnostic = comparator_diagnostic(report, 'baseline', outcome.metric, outcome.direction)
    assert diagnostic['possible_delta'] == ['-0.9', '0.3']
    assert diagnostic['reachable_for_all_comparator_scores'] == ['-0.7', '0.1']
    with pytest.raises(ToolValidationError) as rejected:
        require_feasible_thresholds(outcome, Guardrails(), report, 'baseline')
    assert rejected.value.issues[0]['code'] == 'comparator_uncertainty'
    require_feasible_thresholds(_outcome(0.1, -0.7), Guardrails(), report, 'baseline')


def test_unresolved_score_and_evidence_guardrail():
    with pytest.raises(ToolValidationError) as rejected:
        require_feasible_thresholds(_outcome(0.01, 0), Guardrails(), _score(None), 'baseline')
    assert rejected.value.issues[0]['code'] == 'unresolved_comparator'

    guardrails = Guardrails(evidence=EvidenceGuardrail(metric='evidence_adjusted_f1', minimum_delta=0.9))
    with pytest.raises(ToolValidationError) as rejected:
        require_feasible_thresholds(_outcome(0.1, 0, direction='decrease'), guardrails, _score(0.8), 'baseline')
    assert [row['field'] for row in rejected.value.issues] == ['guardrails.evidence.minimum_delta']
    assert 'treatment minus comparator' in str(rejected.value)


def test_proposal_recovery_protects_coordinator_confirmation_and_bounds_correction():
    from private_client_graph.research.coordinator.rsi_contracts import DecisionContinuation, TeamAllowance
    from private_client_graph.research.coordinator.rsi_team import TeamState

    allowance = TeamAllowance(direction=0, analysis=0, design=1, selection=1, recovery=2)
    DecisionContinuation(history_sha256='a' * 64, reasoning_calls=4, team=allowance,
                         progress_profile='protected-decision-v1', resume_team_proposal=True)
    carry = {'direction': {'design_objective': 'Use the original findings'},
             'analysis': {'disposition': 'usable'}, 'evidence': {}}
    team = TeamState.from_history(allowance, {'team_proposal_recovery': carry})
    assert team.menu() == ('submit_proposals',)
    rejection = {'status': 'rejected', 'team_phase': 'design', 'validation_feedback': {'tool': 'submit_proposals'}}
    for protected in (3, 2, 1):
        assert team.can_dispatch and team.protected_calls() == protected
        team.consume(rejection)
    assert not team.can_dispatch and team.remaining('selection') == 1

    team = TeamState.from_history(allowance, {'team_proposal_recovery': carry})
    team.consume(rejection)
    team.consume({'status': 'accepted', 'team_phase': 'design', 'tool': 'submit_proposals',
                  'result': {'proposals': []}})
    assert team.phase == 'selection'
    assert team.menu() == ('decide_research',) and team.can_dispatch
    team.consume({'status': 'accepted', 'team_phase': 'selection', 'tool': 'decide_research',
                  'result': {'team_decline': True}})
    assert team.completed
