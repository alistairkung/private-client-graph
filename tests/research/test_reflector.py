"""Authored responses exercise the same pruning contract used for retained parent graphs."""
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.extraction.parallel_discovery import WorkerOutput
from private_client_graph.extraction.reflector import (
    ReflectionResponse, build_reflection_packet, construct_reflected_graph, verify_reflection,
)
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.source import Source
from private_client_graph.research.provider import ModelSettings
from private_client_graph.research.reflection_replay import build_reflection_result, reflection_request
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.run_plan import ObservationSlot


@pytest.fixture
def parent():
    sources = [
        Source(id='instrument', title='Instrument', text='Ada was appointed trustee. Bea takes office on delivery.'),
        Source(id='register', title='Register', text='Delivery recorded before the cutoff. Cy is named in the annex.'),
        Source(id='annex', title='Annex', text='Cy is named in the annex. Ada and Bea are sisters.'),
    ]
    def trustee(name, source_id, quote):
        return dict(source_name=name, relationship_type='trustee_of', target_name='Dale Trust',
                    source_id=source_id, supporting_text=quote)

    rows = [
        trustee('Ada', 'instrument', 'Ada was appointed trustee.'),
        trustee('Ada', 'register', 'Delivery recorded before the cutoff.'),
        trustee('Bea', 'instrument', 'Bea takes office on delivery.'),
        trustee('Bea', 'register', 'Delivery recorded before the cutoff.'),
        dict(source_name='Cy', relationship_type='beneficiary_of', target_name='Dale Trust',
             source_id='annex', supporting_text='Cy is named in the annex.'),
        dict(source_name='Bea', relationship_type='sibling_of', target_name='Ada',
             source_id='annex', supporting_text='Ada and Bea are sisters.'),
    ]
    merged = SourcedExtractionResult.model_validate({'relationships': rows})
    state = build_canonical_state(merged.relationships, sources=sources)
    workers = {
        'graph_worker': WorkerOutput(relationships=merged.relationships[:3], findings=[]),
        'evidence_worker': WorkerOutput.model_validate({
            'relationships': rows[3:],
            'findings': [{
                'source_name': 'Ada', 'relationship_type': 'trustee_of', 'target_name': 'Dale Trust',
                'kind': 'supersession', 'explanation': 'Review delivery before the cutoff.',
                'quotations': [{'source_id': 'register', 'supporting_text': 'Delivery recorded before the cutoff.'}],
            }],
        }),
    }
    packet = build_reflection_packet(state, workers)
    ids = {entity.id: entity.name for entity in packet.entities}
    edge_ids = {(ids[edge.source], edge.type): edge.id for edge in packet.relationships}
    return state, merged, packet, edge_ids


def _decision(relationship_id, status, *citations):
    return {'relationship_id': relationship_id, 'status': status, 'rationale': 'Read the operative record.',
            'citations': [{'source_id': source_id, 'quotation': quote} for source_id, quote in citations]}


@pytest.mark.parametrize(('citations', 'origin'), [
    ([('register', 'Delivery recorded before the cutoff.')], 'worker_recovered'),
    ([('register', 'Cy is named in the annex.')], 'source_only'),
    ([('register', 'Delivery recorded before the cutoff.'), ('register', 'Cy is named in the annex.')], 'both'),
])
def test_removal_preserves_the_exact_evidence_of_every_survivor(parent, citations, origin):
    state, merged, packet, ids = parent
    parsed = ReflectionResponse.model_validate({'decisions': [
        _decision(ids['Ada', 'trustee_of'], 'remove', *citations),
        _decision(ids['Cy', 'beneficiary_of'], 'unresolved'),
    ]})

    decisions = verify_reflection(packet, parsed)
    surviving, graph = construct_reflected_graph(state, merged, decisions)
    assert decisions[0].citation_origin == origin
    assert decisions[1].citation_origin is None
    if origin != 'source_only':
        assert {item.input_reference for item in decisions[0].worker_citations} >= {'g-c2', 'e-f1'}
    assert surviving.relationships == merged.relationships[2:]
    assert graph == build_canonical_state(merged.relationships[2:], sources=state.sources)
    assert all((item.source_id, item.supporting_text) != ('register', 'Cy is named in the annex.')
               for item in graph.evidence)
    assert len(state.relationships) == 4


def test_empty_or_flag_only_decisions_publish_identical_parent_state(parent):
    state, merged, packet, ids = parent
    for rows in ([], [_decision(ids['Cy', 'beneficiary_of'], 'unresolved')]):
        decisions = verify_reflection(packet, ReflectionResponse.model_validate({'decisions': rows}))
        assert construct_reflected_graph(state, merged, decisions) == (merged, state)


@pytest.mark.parametrize('invalid', [{}, {'decisions': None}, {'decisions': [{'unexpected': True}]},
                                    {'decisions': [], 'relationships': []}])
def test_requires_the_explicit_sparse_decisions_shape(invalid):
    with pytest.raises(ValidationError):
        ReflectionResponse.model_validate(invalid)


def test_unknown_duplicate_and_unverified_removals_are_rejected(parent):
    _, _, packet, ids = parent
    edge_id = ids['Ada', 'trustee_of']
    good = _decision(edge_id, 'remove', ('register', 'Delivery recorded before the cutoff.'))
    cases = [
        ([_decision('unknown', 'unresolved')], 'Unknown parent relationship'),
        ([good, _decision(edge_id, 'unresolved')], 'Duplicate parent relationship'),
        ([_decision(edge_id, 'remove')], 'requires a documentary citation'),
        ([_decision(edge_id, 'remove', ('wrong', 'Delivery recorded before the cutoff.'))], 'verbatim quotation'),
        ([_decision(edge_id, 'remove', ('annex', 'Delivery recorded before the cutoff.'))], 'verbatim quotation'),
        ([_decision(edge_id, 'remove', ('register', 'delivery recorded before the cutoff.'))], 'verbatim quotation'),
    ]
    for rows, reason in cases:
        with pytest.raises(ValueError, match=reason):
            verify_reflection(packet, ReflectionResponse.model_validate({'decisions': rows}))


def test_all_removals_can_publish_a_valid_empty_graph(parent):
    state, merged, packet, _ = parent
    parsed = ReflectionResponse.model_validate({'decisions': [
        _decision(edge.id, 'remove', ('register', 'Delivery recorded before the cutoff.'))
        for edge in packet.relationships
    ]})
    surviving, child = construct_reflected_graph(state, merged, verify_reflection(packet, parsed))
    assert not surviving.relationships
    assert reconstruct_graph(child).relationships == []
    assert child.sources == state.sources


@pytest.mark.parametrize('attempt_status', ['provider_error', 'completed'])
def test_failed_child_keeps_the_parent_and_never_publishes_partial_state(parent, monkeypatch, attempt_status):
    state, merged, packet, ids = parent
    slot = ObservationSlot(observation_id='case-noop', sample_id='case', case_id='case',
                           configuration='noop', repetition=0, reflection_attempt_id='case-reflection')
    plan = SimpleNamespace(settings=ModelSettings(), pricing=None)
    original = ResearchResult(sample_id='case', case_id='case', cohort='fresh',
                              state=state, graph=reconstruct_graph(state), sourced_extraction=merged)
    origin = SimpleNamespace(lineage=SimpleNamespace(run_id='parent'), packets={'case': packet},
                             parent_results={'case': original})
    request = reflection_request(packet, plan.settings)
    decision = _decision(ids['Ada', 'trustee_of'], 'remove', ('register', 'Delivery recorded before the cutoff.'))
    attempt = {'attempt_id': slot.reflection_attempt_id, 'request': request.model_dump(mode='json'),
               'status': attempt_status, 'response': {'payload': {'decisions': [decision]}}}

    def fail(*args, **kwargs):
        raise ValueError('Test construction failure')

    monkeypatch.setattr('private_client_graph.extraction.reflector.build_canonical_state', fail)
    result = build_reflection_result(plan, origin, slot, attempt)
    assert result.reflection.status == ('graph_error' if attempt_status == 'completed' else 'provider_error')
    assert result.state is result.graph is result.sourced_extraction is None
    assert len(original.state.relationships) == 4
