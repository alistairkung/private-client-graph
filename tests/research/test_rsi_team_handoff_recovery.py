"""Validation recovery and advertised constraints for the specialized RSI team."""

import json

import pytest

from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_ROUTE
from private_client_graph.research.coordinator.rsi_contracts import DecisionContinuation, TeamAllowance
from private_client_graph.research.coordinator.rsi_team import _decode_team, _definition, TeamState
from private_client_graph.research.coordinator.rsi_tooling import FixedRoundTerms
from private_client_graph.research.coordinator.tool_feedback import ToolValidationError


_ALLOWANCE = TeamAllowance(direction=2, analysis=4, design=3, selection=4, recovery=2)
_TERMS = FixedRoundTerms(34, 128, 600)


def _reply_for(tool, arguments):
    return ProviderResponse(output={}, finish_reason='tool_calls', tool_calls=[
        {'id': 'native-call', 'type': 'function', 'function': {'name': tool, 'arguments': json.dumps(arguments)}}
    ])


def _packet(team):
    return Packet(stage='coordinate', route=DIRECT_ROUTE, prompt='Fixture', payload={},
                  output_schema={}, tools=tuple(_definition(name, terms=_TERMS) for name in team.menu()))


_FACT = {'observation': 'Scored-to-uncertain transitions matter.', 'evidence': ['comparison']}
_RETAINED = {'kind': 'retained', 'proposal_id': 'suggestion', 'round_id': 'untested', 'evidence': ['comparison'],
             'scientific_value': 'Tests a different explanation.', 'uncertainty': 'No paired comparison.',
             'implementation_and_evaluation_requirements': 'Use the pinned roster.'}
_ANALYSIS = {'disposition': 'insufficient_evidence', 'facts': [_FACT], 'recurring_patterns': [], 'mechanisms': [],
             'limitations': 'The completed change bundled multiple edits.', 'open_questions': []}
_DECISION = {'decision': 'decline', 'interpretation': 'Round 2 regressed.', 'rationale': 'No discriminating follow-up.',
             'alternatives_considered': 'Repeated comparison would still bundle changes.', 'evidence': ['comparison']}
_CASES = [
    ('direction', 'delegate_research', {'analysis_objective': ' ', 'design_objective': 'Design within evidence.'},
     {'analysis_objective': 'Summarize the evidence.', 'design_objective': 'Design within evidence.'}),
    ('analysis', 'submit_analysis', _ANALYSIS | {'facts': [_FACT]*8}, _ANALYSIS),
    ('design', 'submit_proposals', {'proposals': [_RETAINED]*3, 'interpretation': 'Bounded.', 'unresolved_questions': []},
     {'proposals': [], 'interpretation': 'The evidence does not support a discriminating test.', 'unresolved_questions': []}),
    ('selection', 'decide_research', _DECISION | {'proposal_id': 'suggestion'}, _DECISION),
]


@pytest.mark.parametrize(('phase', 'tool', 'invalid', 'corrected'), _CASES)
def test_invalid_nominal_final_handoff_draws_shared_correction_only(phase, tool, invalid, corrected):
    team = TeamState(_ALLOWANCE, phase=phase)
    team.spent[phase] = _ALLOWANCE.calls(phase) - 1
    before = team.downstream_calls()
    assert team.protected_calls() == before + 2
    with pytest.raises(ToolValidationError) as rejected:
        _decode_team(_packet(team), _reply_for(tool, invalid))
    team.consume({**rejected.value.rejection(), 'team_phase': phase})
    assert team.correcting and team.draws_recovery
    assert team.menu() == (tool,)
    assert team.protected_calls() == before + 1
    name, action = _decode_team(_packet(team), _reply_for(tool, corrected))
    team.consume({'team_phase': phase, 'status': 'accepted', 'tool': name, 'result': action.model_dump(mode='json')})
    assert team.spent[phase] == _ALLOWANCE.calls(phase)
    assert team.recovery_remaining == 1
    assert not team.correcting


def test_validation_correction_uses_role_attempts_before_the_shared_pool():
    team = TeamState(_ALLOWANCE, phase='analysis')
    failure = ToolValidationError('submit_analysis', field='facts', code='too_long', message='At most five.')
    team.consume({**failure.rejection(), 'team_phase': 'analysis'})
    assert team.correcting and not team.draws_recovery and team.recovery_remaining == 2
    assert team.menu() == ('submit_analysis',)


def test_exhausted_pool_cannot_borrow_a_downstream_role_request():
    team = TeamState(_ALLOWANCE, phase='analysis', correcting=True)
    team.spent['analysis'] = _ALLOWANCE.analysis
    rejected = {'status': 'rejected', 'team_phase': 'analysis'}
    for remaining in (1, 0):
        team.consume(rejected)
        assert team.recovery_remaining == remaining
    assert not team.can_dispatch
    assert team.remaining('design') == 3 and team.remaining('selection') == 4
    with pytest.raises(JournalIntegrityError, match='outside its authorized phase'):
        team.consume(rejected)


def test_uncertain_nominal_final_attempt_does_not_trigger_validation_recovery():
    team = TeamState(_ALLOWANCE, phase='analysis')
    team.spent['analysis'] = _ALLOWANCE.analysis - 1
    team.consume({'status': 'provider_attempt_unavailable', 'team_phase': 'analysis'})
    assert not team.can_dispatch and team.recovery_remaining == 2


def test_schema_exposes_limits_and_retains_the_legacy_wire_shape():
    legacy = _definition('submit_analysis')['function']['parameters']
    assert 'maxItems' not in legacy['properties']['facts']
    analysis = _definition('submit_analysis', terms=_TERMS)['function']['parameters']
    assert analysis['properties']['facts']['maxItems'] == 5
    assert analysis['properties']['recurring_patterns']['maxItems'] == 3
    evidence = analysis['$defs']['ResearchFact']['properties']['evidence']
    assert (evidence['minItems'], evidence['maxItems']) == (1, 6)
    assert evidence['items']['pattern']
    direction = _definition('delegate_research', terms=_TERMS)['function']['parameters']
    assert direction['properties']['analysis_objective']['maxLength'] == 1600
    design = _definition('submit_proposals', terms=_TERMS)['function']['parameters']
    assert design['properties']['proposals']['maxItems'] == 2
    assert design['$defs']['Cohort']['properties']['minimum']['enum'] == [34]
    assert design['$defs']['RsiRoundArguments']['properties']['judge_calls']['enum'] == [128]
    choice = _definition('decide_research', terms=_TERMS)['function']['parameters']
    assert choice['properties']['evidence']['maxItems'] == 6
    assert choice['properties']['decision']['enum'] == ['select', 'decline']


def test_continuation_starts_with_a_recovery_turn_and_no_new_analysis_allowance():
    allowance = TeamAllowance(direction=0, analysis=0, design=3, selection=3, recovery=2)
    DecisionContinuation(history_sha256='a'*64, reasoning_calls=8, progress_profile='protected-decision-v1',
                         team=allowance, resume_team_handoff=True)
    before = {'team_handoff_recovery': {'direction': {'analysis_objective': 'Inspect the experiment.'}, 'evidence': {}}}
    team = TeamState.from_history(allowance, before)
    assert team.phase == 'analysis' and team.analysis is None
    assert team.menu() == ('submit_analysis',) and team.draws_recovery
    assert team.protected_calls() == 7
    with pytest.raises(ValueError, match='needs ordinary direction'):
        DecisionContinuation(history_sha256='a'*64, reasoning_calls=8, progress_profile='protected-decision-v1',
                             team=allowance)
