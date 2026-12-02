import json

import pytest

from private_client_graph.extraction.evidence_completeness import build_completeness_packet
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.research import documentary_selector_pilot as pilot
from private_client_graph.research.provider import ModelResponse, ModelSettings, json_request_envelope, request_messages


@pytest.fixture
def material():
    source = Source(id='s1', title='Trust office records',
                    text='Mira was appointed trustee. The clerk witnessed the appointment.')
    parent = build_canonical_state([SourcedRelationshipCandidate(source_name='Mira', target_name='Orchard Trust',
        relationship_type='trustee_of', supporting_text='Mira was appointed trustee.', source_id='s1')], sources=[source])
    context = build_completeness_packet(parent, [])
    response = ModelResponse(payload={'searches': [{
        'flag_id': 'r001', 'status': 'search', 'missing_fact': 'What records the basis for the appointment?',
        'hints': [{'id': 'h1', 'kind': 'phrase', 'text': 'appointment'}],
    }]})
    return context, response


def test_pair_uses_one_documentary_context_and_two_exact_provider_prompts(material):
    context, response = material
    control, treatment = pilot.derive_selector_pair(context, response, ModelSettings())
    assert control.completeness_selection.searches[0].passages
    assert request_messages(control)[1] == request_messages(treatment)[1]
    assert request_messages(control)[0] != request_messages(treatment)[0]
    assert control.completeness_selection_version == 2
    assert treatment.completeness_selection_version == 3
    old_wire, new_wire = (json.loads(pilot.capture_wire(request)) for request in (control, treatment))
    assert old_wire['messages'][1] == new_wire['messages'][1]
    assert {key for key in old_wire if old_wire[key] != new_wire[key]} == {'messages'}
    assert old_wire['response_format'] == {'type': 'json_object'}
    assert old_wire['max_tokens'] == 6144


def test_a_pair_requires_hits_and_room_for_both_requests(material, monkeypatch):
    context, response = material
    assert pilot.derive_selector_pair(context, ModelResponse(payload={'searches': []}), ModelSettings()) is None
    with pytest.raises(ValueError, match='Planning response'):
        pilot.derive_selector_pair(context, ModelResponse(error_type='parse_error'), ModelSettings())
    control, treatment = pilot.derive_selector_pair(context, response, ModelSettings())
    assert json_request_envelope(control) < json_request_envelope(treatment)
    monkeypatch.setattr(pilot, 'COMPLETENESS_INPUT_LIMIT', json_request_envelope(control))
    with pytest.raises(ValueError, match='pair exceeds'):
        pilot.derive_selector_pair(context, response, ModelSettings())
