import pytest
from benchmark_v3.exploratory_consensus import Review
from pydantic import ValidationError

from private_client_graph.research.benchmark_v5.qualification import votes
from private_client_graph.research.benchmark_v5.reviewer import ReviewerContractError, ReviewerResponse, canonicalize_review


def opinion(**changes):
    return {
        'source': 'Alex Bell', 'predicate': 'spouse_of', 'target': 'Morgan Bell',
        'position': 'support', 'confidence': 'high', 'timing': 'Current at cutoff',
        'reason': 'The letter names Morgan as Alex’s spouse.',
        'routes': [{'complete': True, 'members': [{'source_id': 'LETTER', 'quote': 'my spouse Morgan'}]}],
        **changes,
    }


def response(*observations):
    return ReviewerResponse.model_validate({
        'relationships': list(observations), 'unresolved': [], 'contradictions': [],
    })


def test_compatible_symmetric_repetitions_cast_one_vote_and_keep_independent_routes():
    letter = opinion()
    deed = opinion(
        source='Morgan Bell', target='Alex Bell', confidence='medium',
        reason='The deed records the same marriage.',
        routes=[{'complete': True, 'members': [
            {'source_id': 'DEED', 'quote': 'the parties are married'},
            {'source_id': 'SCHEDULE', 'quote': 'Morgan Bell and Alex Bell'},
        ]}],
    )
    submitted = response(letter, deed, letter)
    original = submitted.model_dump(mode='json')

    accepted = canonicalize_review(submitted, source_ids=('LETTER', 'DEED', 'SCHEDULE'))
    assert isinstance(accepted, Review)
    assert len(accepted.relationships) == 1
    single = accepted.relationships[0]
    assert single.edge == ('Alex Bell', 'spouse_of', 'Morgan Bell')
    assert single.confidence == 'medium'
    assert single.reason.splitlines() == [letter['reason'], deed['reason']]
    assert [route.model_dump(mode='json') for route in single.routes] == letter['routes'] + deed['routes']
    assert submitted.model_dump(mode='json') == original
    assert votes({'r1': accepted})[0].counts == {'support': 1, 'reject': 0, 'uncertain': 0, 'omitted': 0}


def test_case_review_policy_is_separate_from_historical_u8():
    with pytest.raises(ValidationError, match='only one position'):
        Review.model_validate(response(opinion(), opinion()).model_dump(mode='json'))


def test_same_edge_cannot_hide_conflicting_positions_or_timing():
    for changed, code in (({'position': 'uncertain'}, 'conflicting_position'),
                          ({'timing': 'Former relationship, ended before cutoff'}, 'conflicting_timing')):
        with pytest.raises(ReviewerContractError) as error:
            canonicalize_review(response(opinion(), opinion(**changed)), source_ids=('LETTER',))
        assert error.value.code == code


def test_source_ids_are_invalid_in_either_entity_position_and_roles_cannot_collide():
    for endpoint in ('source', 'target'):
        with pytest.raises(ReviewerContractError) as error:
            canonicalize_review(response(opinion(**{endpoint: 'letter'})), source_ids=('LETTER',))
        assert error.value.code == 'source_id_endpoint'

    trust_assertion = opinion(predicate='trustee_of', target='Morgan Bell')
    with pytest.raises(ReviewerContractError) as error:
        canonicalize_review(response(opinion(), trust_assertion), source_ids=('LETTER',))
    assert error.value.code == 'inconsistent_entity_type'


def test_canonical_votes_do_not_infer_aliases():
    rows = response(opinion(), opinion(target='Morgan D. Bell'))
    accepted = canonicalize_review(rows, source_ids=('LETTER',))
    assert [item.edge for item in accepted.relationships] == [
        ('Alex Bell', 'spouse_of', 'Morgan Bell'), ('Alex Bell', 'spouse_of', 'Morgan D. Bell'),
    ]


def test_legacy_qualification_serialization_omits_the_new_reviewer_commitment():
    from private_client_graph.research.benchmark_v5.case import preflight_case
    from private_client_graph.research.benchmark_v5.contracts import CaseRequest, Qualification
    from private_client_graph.research.benchmark_v5.reviewer import REVIEWER_CONTRACT

    legacy = Qualification().model_dump(mode='json')
    assert 'reviewer_contract' not in legacy
    assert Qualification.model_validate(legacy).model_dump(mode='json') == legacy
    plan = preflight_case(CaseRequest(qualification=Qualification.model_validate(legacy)))
    assert plan.request.qualification.reviewer_contract == REVIEWER_CONTRACT
    assert plan.version == 'pcg-v5-case-v13'
