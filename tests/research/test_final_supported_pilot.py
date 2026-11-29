import json
import os
from pathlib import Path

import pytest

from private_client_graph.extraction.final_supported_relationships import FinalSupportedResponse, build_final_supported_graph
from private_client_graph.extraction.parallel_discovery import WorkerOutput
from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
from private_client_graph.models import SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.final_supported_pilot import (
    FixtureExpectation, load_pilot_cases, parse_pilot_response, verify_fixture, verify_panel,
)


def test_documentary_fixture_rejects_shared_endpoint_with_the_wrong_quote():
    source = Source(id='note', title='Signed note', text='Orla is Tobin’s child. Niall is Orla’s correspondent.')
    packet = build_reconciliation_packet([source], {
        'graph_worker': WorkerOutput(relationships=[SourcedRelationshipCandidate(
            source_name='Orla', relationship_type='parent_of', target_name='Orla', source_id='note',
            supporting_text='Orla is Tobin’s child.')], findings=[]),
        'evidence_worker': WorkerOutput(relationships=[SourcedRelationshipCandidate(
            source_name='Orla', relationship_type='parent_of', target_name='Niall', source_id='note',
            supporting_text='Niall is Orla’s correspondent.')], findings=[]),
    })
    intended = ('Tobin', 'parent_of', 'Orla')
    response = FinalSupportedResponse.model_validate({'relationships': [{'relationship': {
        'source_name': 'Tobin', 'relationship_type': 'parent_of', 'target_name': 'Orla',
    }, 'anchor': 'g-c1', 'evidence_refs': ['q2'], 'rationale': 'The document confirms the claimed parentage.'}]})
    expected = FixtureExpectation(edges=[intended], required_evidence=[
        {'edge': intended, 'source_id': 'note', 'quote_reference': 'q1'},
    ])

    assert build_final_supported_graph(packet, response).corrections[0].final == intended
    with pytest.raises(ValueError, match='Missing documentary evidence'):
        verify_fixture(packet, response, expected)


@pytest.mark.parametrize('raw', ['{"relationships":[', '{"relationships":[],"relationships":[]}'])
def test_pilot_response_decoder_never_repairs_invalid_json(raw):
    with pytest.raises(ValueError):
        parse_pilot_response(raw)


@pytest.fixture(scope='module')
def retained_panel():
    fixture = os.getenv('PCG_FINAL_SUPPORTED_PANEL_FIXTURE')
    root = os.getenv('PCG_FINAL_SUPPORTED_PANEL_ROOT')
    custody = os.getenv('PCG_BENCHMARK_V4_CUSTODY')
    if not all((fixture, root, custody)):
        pytest.skip('Set the private fixture, retained campaign root and Benchmark v4 custody to run this check.')

    return Path(root), load_pilot_cases(Path(root), Path(custody)), Path(fixture).read_bytes()


def test_eight_authored_fixtures_use_exact_retained_packets(retained_panel):
    _, cases, authored = retained_panel
    verified = verify_panel(cases, authored)
    assert [(item.condition, item.edges) for item in verified] == [
        ('A0', 3), ('D1', 5), ('C2', 10), ('N000', 3), ('C0', 11), ('DB000', 2), ('T000', 5), ('R001', 1),
    ]
    assert sum(item.required_evidence for item in verified) == 84
    assert sum(item.required_unresolved_evidence for item in verified) == 16

def test_n000_documentary_fixture_rejects_hugo_as_trustee(retained_panel):
    _, cases, authored = retained_panel
    case = next(item for item in cases if item.condition == 'N000')
    fixture = next(item for item in json.loads(authored) if item['condition'] == 'N000')
    fixture['response']['relationships'].append({'relationship': {
        'source_name': 'Hugo Penn', 'relationship_type': 'trustee_of', 'target_name': 'Alder Reach Trust',
    }, 'anchor': 'g-c4', 'evidence_refs': ['q4'], 'rationale': 'The note mentions Hugo.'})
    response = FinalSupportedResponse.model_validate(fixture['response'])
    # A verified quote and scope anchor carry provenance. The fixture checks documentary support.
    build_final_supported_graph(case.packet, response)
    with pytest.raises(ValueError, match='forbidden relationship'):
        verify_fixture(case.packet, response, FixtureExpectation.model_validate(fixture['expected']))


@pytest.mark.parametrize(('condition', 'anchor', 'quote'), [('N000', 'g-c4', 'q4'), ('R001', 'g-c2', 'q7')])
def test_retained_fixtures_distinguish_settled_exclusions_from_uncertainty(retained_panel, condition, anchor, quote):
    _, cases, authored = retained_panel
    case = next(item for item in cases if item.condition == condition)
    fixture = next(item for item in json.loads(authored) if item['condition'] == condition)
    fixture['response']['unresolved'].append({'anchor_refs': [anchor], 'evidence_refs': [quote],
        'rationale': 'The claim is withheld.'})
    response = FinalSupportedResponse.model_validate(fixture['response'])
    build_final_supported_graph(case.packet, response)
    with pytest.raises(ValueError, match='Unresolved relationships differ'):
        verify_fixture(case.packet, response, FixtureExpectation.model_validate(fixture['expected']))


def test_retained_db000_scope_conflict_is_distinct_from_documentary_classification(retained_panel):
    root, cases, authored = retained_panel
    case = next(item for item in cases if item.condition == 'DB000')
    fixture = next(item for item in json.loads(authored) if item['condition'] == 'DB000')
    receipt = (root / 'external-invocations/external-e34d335ac20b407ea645b8c569835e3a/receipts/06-db000.json').read_bytes()
    assert checksum(receipt) == 'e3972b1fb2aa4ff34ffc33b02468b6566136053038c4f74ce4f244190f78c4ef'
    response = parse_pilot_response(json.loads(receipt)['response']['choices'][0]['message']['content'])
    expected = FixtureExpectation.model_validate(fixture['expected'])
    graph = build_final_supported_graph(case.packet, response)
    assert ('Tobin Keldrow', 'parent_of', 'Orla Vennick') in [item.final for item in graph.corrections]
    with pytest.raises(ValueError, match='Unresolved relationships differ'):
        verify_fixture(case.packet, response, expected)
