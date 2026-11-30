"""Authored responses exercise the same pruning contract used for retained parent graphs."""
import json
from types import SimpleNamespace

import httpx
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
from private_client_graph.research.agent_designs import PARALLEL_DISCOVERY_REFLECTOR, get_agent_design
from private_client_graph.research.provider import ModelSettings, invoke_deepseek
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


def test_current_reflector_binds_the_piloted_exact_edge_prompt_and_keeps_the_v1_wire(parent):
    from private_client_graph.research.artifacts import checksum
    from private_client_graph.research.provider import request_messages

    _, _, packet, _ = parent
    current = get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, selectable_only=True)
    assert current.label.version == 2
    assert current.response_schema_sha256 == '7bf4638f7c7dde9ff2d8685323e7a8b65572179cfcd8e4c9575c51a52e1c7526'
    historical = get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, version=1)
    assert historical.label.version == 1
    with pytest.raises(ValueError, match='Agent Design is unavailable'):
        get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, version=1, selectable_only=True)
    v1 = reflection_request(packet, current.default_settings())
    v2 = reflection_request(packet, current.default_settings(), version=2)
    assert 'reflection_version' not in v1.model_dump()
    assert v2.model_dump()['reflection_version'] == 2
    assert request_messages(v1)[1] == request_messages(v2)[1]
    assert checksum(request_messages(v1)[0][1].encode()) == '1698e703fb59aef198ab495bf386800d1033da8a43e475c4f3c9435d49308f91'
    assert checksum(request_messages(v2)[0][1].encode()) == '275885ef34df1f3cef47b6907237a6092967037164852a1ce994ccaea5d6a116'


@pytest.mark.parametrize('echo_present', [True, False])
def test_exact_edge_provider_uses_the_piloted_prompt_and_parser(parent, echo_present):
    from private_client_graph.research.artifacts import checksum

    _, _, packet, ids = parent
    model_request = reflection_request(packet, ModelSettings(), version=2)
    decision = _decision(ids['Ada', 'trustee_of'], 'remove', ('register', 'Delivery recorded before the cutoff.'))
    if echo_present:
        decision['edge'] = {'source_name': 'Ada', 'relationship_type': 'trustee_of', 'target_name': 'Dale Trust'}
    observed = []

    def respond(request):
        observed.append(json.loads(request.content))
        return httpx.Response(200, json={'id': 'offline-reflection', 'model': 'deepseek-flash', 'choices': [
            {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant',
                'content': json.dumps({'decisions': [decision]})}},
        ]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        response = invoke_deepseek(model_request, api_key='offline-key', http_client=client)

    assert len(observed) == 1
    system, user = observed[0]['messages']
    assert checksum(system['content'].encode()) == '275885ef34df1f3cef47b6907237a6092967037164852a1ce994ccaea5d6a116'
    assert user == {'role': 'user', 'content': packet.model_dump_json()}
    if echo_present:
        assert response.payload == {'decisions': [decision]}
    else:
        assert response.payload is None and response.error_type == 'ValidationError'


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


@pytest.mark.parametrize(('scenario', 'outcome'), [
    ('valid', 'completed'), ('empty', 'completed'), ('missing_edge', 'parse_error'),
    ('documentary_rationale', 'parse_error'), ('wrong_source', 'decision_error'),
    ('wrong_type', 'decision_error'), ('wrong_target', 'decision_error'), ('reversed', 'decision_error'),
])
def test_exact_edge_replay_validates_the_whole_response_before_publication(parent, scenario, outcome):
    state, merged, packet, ids = parent
    slot = ObservationSlot(observation_id='case-noop', sample_id='case', case_id='case',
                           configuration='noop', repetition=0, reflection_attempt_id='case-reflection')
    plan = SimpleNamespace(settings=ModelSettings(), pricing=None,
                           benchmark_design=lambda: get_agent_design(PARALLEL_DISCOVERY_REFLECTOR))
    original = ResearchResult(sample_id='case', case_id='case', cohort='fresh',
                              state=state, graph=reconstruct_graph(state), sourced_extraction=merged)
    origin = SimpleNamespace(lineage=SimpleNamespace(run_id='parent'), packets={'case': packet},
                             parent_results={'case': original})
    request = reflection_request(packet, plan.settings, version=2)
    good = _decision(ids['Ada', 'trustee_of'], 'remove', ('register', 'Delivery recorded before the cutoff.'))
    good['edge'] = {'source_name': 'Ada', 'relationship_type': 'trustee_of', 'target_name': 'Dale Trust'}
    challenged = _decision(ids['Bea', 'trustee_of'], 'remove', ('instrument', 'Bea takes office on delivery.'))
    echoed = {'source_name': 'Bea', 'relationship_type': 'trustee_of', 'target_name': 'Dale Trust'}
    if scenario != 'missing_edge':
        changes = {'wrong_source': {'source_name': 'Ada'}, 'wrong_type': {'relationship_type': 'settlor_of'},
                   'wrong_target': {'target_name': 'Different Trust'},
                   'reversed': {'source_name': 'Dale Trust', 'target_name': 'Bea'}}
        challenged['edge'] = {**echoed, **changes.get(scenario, {})}
    if scenario == 'documentary_rationale':
        challenged['documentary_rationale'] = challenged.pop('rationale')
    flag = _decision(ids['Bea', 'trustee_of'], 'unresolved')
    decisions = [] if scenario == 'empty' else [good, flag if scenario == 'valid' else challenged]
    attempt = {'attempt_id': slot.reflection_attempt_id, 'request': request.model_dump(mode='json'),
               'status': 'completed', 'response': {'payload': {'decisions': decisions}}}

    result = build_reflection_result(plan, origin, slot, attempt)

    assert result.reflection.status == outcome
    if scenario == 'empty':
        assert result.state == state and result.graph == original.graph
    elif scenario == 'valid':
        expected = [row for row in merged.relationships if row.source_name != 'Ada']
        assert result.state == build_canonical_state(expected, sources=state.sources)
        assert result.reflection.decisions[1].status == 'unresolved'
    else:
        assert result.state is result.graph is result.sourced_extraction is None
        assert result.reflection.decisions is None
        assert original.state == state


@pytest.mark.parametrize('attempt_status', ['provider_error', 'completed'])
def test_failed_child_keeps_the_parent_and_never_publishes_partial_state(parent, monkeypatch, attempt_status):
    state, merged, packet, ids = parent
    slot = ObservationSlot(observation_id='case-noop', sample_id='case', case_id='case',
                           configuration='noop', repetition=0, reflection_attempt_id='case-reflection')
    plan = SimpleNamespace(settings=ModelSettings(), pricing=None,
                           benchmark_design=lambda: get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, version=1))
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
