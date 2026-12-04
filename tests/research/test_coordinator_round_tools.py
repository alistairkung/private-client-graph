import pytest

from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.coordinator.agent import _decode, _definition, run_study
from private_client_graph.research.coordinator.contracts import InspectDocument, RoundPlan
from private_client_graph.research.coordinator.rsi_tooling import FixedRoundTerms
from private_client_graph.research.coordinator.study import study_directory
from private_client_graph.research.coordinator.tool_feedback import ToolValidationError
from private_client_graph.research.digests import value_digest

from test_research_coordinator import approval, call, round_plan
from test_rsi_improvement_study import intervention_plan


REFERENCES = {'incumbent': 'a' * 40, 'baseline': 'b' * 40, 'candidate:prior': 'c' * 40}


def test_round_tool_advertises_only_the_current_mode_selectors():
    rsi = _definition('commit_round', rsi=True)['function']['parameters']
    registered = _definition('commit_round', rsi=False)['function']['parameters']
    rsi_fields = set(rsi['properties'])
    registered_fields = set(registered['properties'])
    assert rsi_fields - registered_fields == {'intervention'}
    assert registered_fields - rsi_fields == {'baseline', 'treatment', 'graph_checkpoint_attempts'}
    assert 'intervention' in rsi['required']
    assert {'baseline', 'treatment'} <= set(registered['required'])
    assert not rsi['additionalProperties'] and not registered['additionalProperties']
    assert 'Design' not in rsi['$defs']
    assert 'Intervention' not in registered['$defs']


@pytest.mark.parametrize(('rsi', 'arguments'), [(True, intervention_plan()), (False, round_plan())])
def test_round_tool_produces_the_same_canonical_commitment(rsi, arguments):
    canonical = {**arguments, 'intervention': {**arguments['intervention'], 'parent': REFERENCES['incumbent']}} if rsi else arguments
    original = RoundPlan.model_validate(canonical)
    name, decoded = _decode(call('commit_round', **arguments), ('commit_round',), rsi=rsi, references=REFERENCES)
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
        _decode(call('commit_round', **arguments), ('commit_round',), rsi=True, references=REFERENCES)


def test_registered_design_round_rejects_rsi_fields_and_requires_distinct_designs():
    arguments = round_plan()
    with pytest.raises(ValueError, match=r'intervention.*Extra inputs are not permitted'):
        _decode(call('commit_round', **(arguments | {'intervention': None})), ('commit_round',), rsi=False)
    with pytest.raises(ValueError, match='Use distinct registered designs'):
        _decode(call('commit_round', **(arguments | {'treatment': arguments['baseline']})),
                ('commit_round',), rsi=False)


def test_registered_feedback_preserves_receipt_shape_without_echoing_rejected_values(tmp_path):
    root = tmp_path / 'study'
    approval(root)
    expected = {'status': 'rejected', 'reason': "('intervention',): Extra inputs are not permitted"}

    def reason(packet):
        if not packet.payload['last_tool_result']:
            return call('commit_round', **(round_plan() | {'intervention': 'REJECTED-ARGUMENT-SENTINEL'}))
        assert packet.payload['last_tool_result'] == expected
        return call('finish', reason='no_useful_action', interpretation='The invalid proposal remains uncommitted.')

    run_study(root, reason=reason, case_provider=lambda _: pytest.fail('Case dispatch is unexpected'),
              candidate=lambda _: pytest.fail('Candidate dispatch is unexpected'))
    turns = study_directory(root) / 'turns'
    assert read_record(turns / '000000' / 'outcome.json') == expected
    assert 'REJECTED-ARGUMENT-SENTINEL' in str(read_record(turns / '000000' / 'response.json'))
    assert read_record(turns / '000001' / 'request.json')['payload']['last_tool_result'] == expected


def test_rsi_preserves_canonical_cohort_validation():
    arguments = intervention_plan()
    arguments['cohorts'] *= 2
    with pytest.raises(ValueError, match='Use unique cohort names'):
        _decode(call('commit_round', **arguments), ('commit_round',), rsi=True, references=REFERENCES)


@pytest.mark.parametrize('selector', ['incumbent', 'baseline', 'candidate:prior'])
def test_semantic_parent_is_frozen_as_an_exact_commit(selector):
    arguments = intervention_plan()
    arguments['intervention']['parent'] = selector
    _, action = _decode(call('commit_round', **arguments), ('commit_round',), rsi=True, references=REFERENCES)
    stored = action.model_dump(mode='json')
    changed = {**REFERENCES, 'incumbent': 'd' * 40}
    assert RoundPlan.model_validate(stored).intervention.parent == REFERENCES[selector]
    if selector == 'incumbent':
        assert stored['intervention']['parent'] != changed[selector]


@pytest.mark.parametrize(('selector', 'code'), [
    ('admitted-incumbent', 'string_pattern_mismatch'), ('f' * 40, 'string_pattern_mismatch'),
    ('candidate:unadmitted', 'unavailable_architecture'), ('candidate:Prior', 'unavailable_architecture'),
])
def test_parent_reference_never_guesses_or_accepts_an_unadmitted_candidate(selector, code):
    arguments = intervention_plan()
    arguments['intervention']['parent'] = selector
    with pytest.raises(ToolValidationError) as rejected:
        _decode(call('commit_round', **arguments), ('commit_round',), rsi=True, references=REFERENCES)
    feedback = rejected.value.rejection()['validation_feedback']
    assert feedback['tool'] == 'commit_round'
    assert feedback['issues'][0]['field'] == 'intervention.parent'
    assert feedback['issues'][0]['code'] == code
    assert selector not in str(feedback)


@pytest.mark.parametrize('selector', ['incumbent', 'candidate:prior'])
def test_architecture_selector_cannot_rebind_the_retained_catalogue(selector):
    arguments = intervention_plan()
    arguments['intervention']['parent'] = selector
    with pytest.raises(ToolValidationError) as error:
        _decode(call('commit_round', **arguments), ('commit_round',), rsi=True, references=REFERENCES,
                verify_reference=lambda _: 'd' * 40)
    assert error.value.rejection()['validation_feedback']['issues'][0]['code'] == 'stale_architecture'


def test_distinct_architecture_aliases_cannot_claim_the_same_commit_twice():
    arguments = intervention_plan()
    arguments['intervention']['additional_ancestry'] = ['candidate:prior']
    with pytest.raises(ToolValidationError, match='distinct admitted commits'):
        _decode(call('commit_round', **arguments), ('commit_round',), rsi=True,
                references={**REFERENCES, 'candidate:prior': REFERENCES['incumbent']})


def test_rsi_document_inspection_resolves_the_same_catalogue():
    schema = _definition('inspect_document', rsi=True, references=REFERENCES,
                         explicit_fields=False)['function']['parameters']
    assert schema['properties']['candidate']['enum'] == list(REFERENCES)
    assert 'candidate' not in schema['required']
    _, action = _decode(call('inspect_document', path='README.md', candidate='candidate:prior'),
                        ('inspect_document',), rsi=True, references=REFERENCES)
    assert action == InspectDocument(path='README.md', candidate=REFERENCES['candidate:prior'])


def test_fixed_wire_contract_advertises_only_admitted_choices_and_owner_terms():
    fixed = FixedRoundTerms(case_count=34, judge_calls=128, run_seconds=600)
    schema = _definition('commit_round', rsi=True, references=REFERENCES,
                         fixed_terms=fixed, explicit_fields=False)['function']['parameters']
    intervention = schema['$defs']['RsiInterventionArguments']
    fields = intervention['properties']
    assert fields['parent']['enum'] == list(REFERENCES)
    assert fields['additional_ancestry']['items']['enum'] == list(REFERENCES)
    assert 'parent' not in intervention['required']
    assert 'additional_ancestry' not in intervention['required']
    assert {'judge_calls', 'run_seconds'} <= set(schema['required'])
    assert schema['properties']['judge_calls']['enum'] == [128]
    assert schema['properties']['run_seconds']['enum'] == [600]
    assert schema['$defs']['Cohort']['properties']['minimum']['enum'] == [34]


def test_fixed_round_rejection_supplies_the_exact_owner_envelope():
    terms = FixedRoundTerms(case_count=1, judge_calls=4, run_seconds=30)
    with pytest.raises(ToolValidationError) as rejected:
        _decode(call('commit_round', **intervention_plan()), ('commit_round',), rsi=True,
                references=REFERENCES, fixed_terms=terms)
    assert rejected.value.rejection()['validation_feedback']['issues'] == [
        {'field': 'judge_calls', 'code': 'fixed_evaluation_envelope', 'message': 'Use the owner-pinned judge_calls value 4.'},
    ]
