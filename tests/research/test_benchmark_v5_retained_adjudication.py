from datetime import date
from types import SimpleNamespace

import pytest

from benchmark_v3.exploratory_consensus import Review
from private_client_graph.models.source import Source
from private_client_graph.research.benchmark_v5.contracts import Adjudication
from private_client_graph.research.benchmark_v5.qualification import qualify
from private_client_graph.research.benchmark_v5.reviewer import ReviewerResponse, canonicalize_review

from test_benchmark_v5_case import DocumentaryProvider


@pytest.fixture
def proof_inputs():
    text = 'Marta Bell is trustee of Alder Trust.'
    sources = (Source(id='deed', title='Appointment', text=text),)
    packet = SimpleNamespace(payload={'sources': [source.model_dump() for source in sources]})
    provider = DocumentaryProvider()
    packet.stage = 'review'
    read = canonicalize_review(ReviewerResponse.model_validate(provider(packet).output), source_ids=('deed',))
    reviews: dict[str, Review] = {f'r{i}': read for i in range(1, 6)}
    packet.stage = 'adjudicate'
    raw = provider(packet).output
    raw['rulings'][0]['single_source_check'] = 'complete_no_alternative'
    return sources, reviews, Adjudication.model_validate(raw)


def test_approved_single_source_route_is_authoritative_over_redundant_label(proof_inputs):
    sources, reviews, raw = proof_inputs
    with pytest.raises(ValueError, match='found single-Source proof'):
        qualify(sources, date(2024, 12, 31), reviews, 3, raw)
    reference = qualify(sources, date(2024, 12, 31), reviews, 3, raw, derive_single_source=True)
    assert raw.rulings[0].single_source_check == 'complete_no_alternative'
    assert reference.adjudication.rulings[0].single_source_check == 'found'
    assert reference.proofs[0].multi_source == 'single_source_alternative'
    assert reference.adjudication.rulings[0].model_dump(exclude={'single_source_check'}) == (
        raw.rulings[0].model_dump(exclude={'single_source_check'}))


def test_nonverbatim_approved_route_cannot_be_projected(proof_inputs):
    sources, reviews, raw = proof_inputs
    data = raw.model_dump(mode='json')
    data['rulings'][0]['alternatives'][0]['members'][0]['quote'] = 'A paraphrase.'
    with pytest.raises(ValueError, match='distinct exact inspected members'):
        qualify(sources, date(2024, 12, 31), reviews, 3, Adjudication.model_validate(data),
                derive_single_source=True)


@pytest.mark.parametrize(('check', 'all_inspected', 'expected'), [
    ('complete_no_alternative', True, 'qualified'),
    ('complete_no_alternative', False, 'check_incomplete'),
    ('incomplete', True, 'check_incomplete'),
    ('found', True, None),
])
def test_multi_source_proof_keeps_independent_search_requirement(proof_inputs, check, all_inspected, expected):
    sources, reviews, raw = proof_inputs
    sources = (*sources, Source(id='notice', title='Notice', text='The appointment has taken effect.'),
               Source(id='other', title='Other', text='Other correspondence.'))
    data = raw.model_dump(mode='json')
    data['inspected_sources'] += ['notice', 'other'] if all_inspected else ['notice']
    ruling = data['rulings'][0]
    ruling['single_source_check'] = check
    ruling['alternatives'][0]['members'].append(
        {'source_id': 'notice', 'quote': 'The appointment has taken effect.'})
    ruling['alternatives'][0]['contributions'].append('Confirms the effective appointment.')
    adjudication = Adjudication.model_validate(data)
    if expected is None:
        with pytest.raises(ValueError, match='requires independent clarification'):
            qualify(sources, date(2024, 12, 31), reviews, 3, adjudication, derive_single_source=True)
        return
    reference = qualify(sources, date(2024, 12, 31), reviews, 3, adjudication, derive_single_source=True)
    assert reference.proofs[0].multi_source == expected
    assert reference.adjudication == adjudication
