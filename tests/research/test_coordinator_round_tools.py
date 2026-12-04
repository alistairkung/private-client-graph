import pytest

from private_client_graph.research.coordinator.agent import _decode, _definition
from private_client_graph.research.coordinator.contracts import RoundPlan
from private_client_graph.research.digests import value_digest

from test_research_coordinator import call, round_plan
from test_rsi_improvement_study import intervention_plan


def test_round_tool_advertises_only_the_current_mode_selectors():
    rsi = _definition('commit_round', rsi=True)['function']['parameters']
    registered = _definition('commit_round', rsi=False)['function']['parameters']
    rsi_fields = set(rsi['properties'])
    registered_fields = set(registered['properties'])
    assert rsi_fields - registered_fields == {'intervention'}
    assert registered_fields - rsi_fields == {'baseline', 'treatment'}
    assert 'intervention' in rsi['required']
    assert {'baseline', 'treatment'} <= set(registered['required'])
    assert not rsi['additionalProperties'] and not registered['additionalProperties']
    assert 'Design' not in rsi['$defs']
    assert 'Intervention' not in registered['$defs']


@pytest.mark.parametrize(('rsi', 'arguments'), [(True, intervention_plan()), (False, round_plan())])
def test_round_tool_produces_the_same_canonical_commitment(rsi, arguments):
    original = RoundPlan.model_validate(arguments)
    name, decoded = _decode(call('commit_round', **arguments), ('commit_round',), rsi=rsi)
    assert name == 'commit_round'
    assert type(decoded) is RoundPlan
    assert decoded == original
    assert value_digest(decoded.model_dump(mode='json')) == value_digest(original.model_dump(mode='json'))


@pytest.mark.parametrize('selector', ['baseline', 'treatment'])
@pytest.mark.parametrize('value', [None, {'id': 'parallel-discovery', 'version': 1}])
def test_rsi_rejects_even_null_registered_design_selectors(selector, value):
    with pytest.raises(ValueError, match=rf'{selector}.*Extra inputs are not permitted'):
        _decode(call('commit_round', **(intervention_plan() | {selector: value})), ('commit_round',), rsi=True)


def test_rsi_requires_the_intervention():
    arguments = intervention_plan()
    del arguments['intervention']
    with pytest.raises(ValueError, match=r'intervention.*Field required'):
        _decode(call('commit_round', **arguments), ('commit_round',), rsi=True)


def test_registered_design_round_rejects_rsi_fields_and_requires_distinct_designs():
    arguments = round_plan()
    with pytest.raises(ValueError, match=r'intervention.*Extra inputs are not permitted'):
        _decode(call('commit_round', **(arguments | {'intervention': None})), ('commit_round',), rsi=False)
    with pytest.raises(ValueError, match='Use distinct registered designs'):
        _decode(call('commit_round', **(arguments | {'treatment': arguments['baseline']})),
                ('commit_round',), rsi=False)


def test_rsi_preserves_canonical_cohort_validation():
    arguments = intervention_plan()
    arguments['cohorts'] *= 2
    with pytest.raises(ValueError, match='Use unique cohort names'):
        _decode(call('commit_round', **arguments), ('commit_round',), rsi=True)
