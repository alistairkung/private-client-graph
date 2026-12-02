"""Versioned selector transport and provider-free prompt fixtures."""
from hashlib import sha256
import json

import httpx
import pytest

from private_client_graph.extraction.evidence_completeness import (
    CompletenessPacket, CompletenessResponse, CompletenessSearchResponse, CompletenessSelection,
    build_completeness_packet, build_completeness_selection, completeness_search_packet,
    enrich_evidence, require_searched_quotes,
)
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult, SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.research.agent_designs import EVIDENCE_COMPLETENESS, get_agent_design
from private_client_graph.research.provider import ModelRequest, invoke_deepseek, request_messages


def test_current_selector_only_changes_the_system_message():
    current = get_agent_design(EVIDENCE_COMPLETENESS)
    assert current.label.version == 2
    original = get_agent_design(EVIDENCE_COMPLETENESS, version=1)
    changes = {stage for stage, digest in current.prompt_hashes
               if digest != dict(original.prompt_hashes)[stage]}
    assert changes == {'completeness_selection'}
    assert original.response_schema_sha256 == current.response_schema_sha256

    packet = CompletenessSelection(
        plan={'graph': CompletenessPacket(sources=[], entities=[], relationships=[], evidence=[], unresolved=[]),
              'source_ids': ['fixture']}, queries=[], searches=[],
    )
    historical = ModelRequest(stage='completeness_selection', source='', settings=original.default_settings(),
                              completeness_selection=packet)
    revised = ModelRequest.model_validate({
        **historical.model_dump(mode='json'), 'completeness_selection_version': 2,
    })
    assert 'completeness_selection_version' not in historical.model_dump(mode='json')
    assert request_messages(historical)[1] == request_messages(revised)[1]
    old_prompt = request_messages(historical)[0][1]
    new_prompt = request_messages(revised)[0][1]
    assert sha256(old_prompt.encode()).hexdigest() == '0f06258d6988065be5cf2c350cdfc4c10e4af18879dadf41bc7580ce034cccfe'
    assert sha256(new_prompt.encode()).hexdigest() == dict(current.prompt_hashes)['completeness_selection']



APPOINTMENT = 'Mira was appointed trustee of Orchard Trust.'
DATE = 'The appointment took effect on 5 May.'
HISTORICAL = 'The appointment remained pending.'
QUALIFIED = 'As at 2 May, the appointment remained pending. It took effect on 5 May for the East Office only.'


@pytest.mark.parametrize(('attached', 'retrieved', 'selected'), [
    pytest.param([f'{APPOINTMENT} {DATE}'], DATE, None, id='contained-quote'),
    pytest.param([APPOINTMENT, DATE], f'{APPOINTMENT} {DATE}', None, id='collectively-covered-span'),
    pytest.param([APPOINTMENT, DATE], HISTORICAL, None, id='undated-historical-fragment'),
    pytest.param([APPOINTMENT], QUALIFIED, QUALIFIED, id='new-qualified-effective-date'),
])
def test_selector_fixtures_use_the_real_transport_and_publisher(attached, retrieved, selected):
    # Substituted responses illustrate the intended selector decisions. The publisher
    # continues to enforce exact attribution and additive changes.
    sources = [Source(id='s1', title='Appointment of trustee', text=' '.join(attached)),
               Source(id='s2', title='Office status note', text=retrieved)]
    original = SourcedExtractionResult(relationships=[
        SourcedRelationshipCandidate(source_name='Mira', relationship_type='trustee_of',
            target_name='Orchard Trust', source_id='s1', supporting_text=quote) for quote in attached
    ])
    state = build_canonical_state(original.relationships, sources=sources)
    packet = build_completeness_packet(state, [])
    queries = CompletenessSearchResponse.model_validate({'searches': [{
        'flag_id': 'r001', 'status': 'search', 'missing_fact': 'What is the operative status of the appointment?',
        'hints': [{'id': 'h1', 'kind': 'phrase', 'text': 'appointment'}],
    }]})
    records = build_completeness_selection(queries, sources, {'r001'})
    selection = CompletenessSelection(plan=completeness_search_packet(packet), queries=queries.searches, searches=records)
    design = get_agent_design(EVIDENCE_COMPLETENESS)
    request = ModelRequest(stage='completeness_selection', source='', settings=design.default_settings(),
                           completeness_selection=selection, completeness_selection_version=design.label.version)
    response = {'additions': [] if selected is None else [{'relationship_id': 'r001', 'source_id': 's2',
        'quotation': selected, 'explanation': 'Supplies the effective date and office limitation missing from the record.'}]}

    def substitute(http_request):
        wire = json.loads(http_request.content)
        prompt, user = (message['content'] for message in wire['messages'])
        assert sha256(prompt.encode()).hexdigest() == dict(design.prompt_hashes)['completeness_selection']
        assert wire['response_format'] == {'type': 'json_object'}
        assert json.loads(user) == selection.model_dump(mode='json')
        assert all(f'{check}:' in prompt for check in ('Relevance', 'Novelty', 'Contextual integrity'))
        examples = [CompletenessResponse.model_validate_json(line) for line in prompt.splitlines()
                    if line.startswith('{"additions":')]
        assert [len(example.additions) for example in examples] == [0, 1, 1, 2, 0]
        return httpx.Response(200, json={
            'id': 'offline', 'model': 'deepseek-flash',
            'choices': [{'index': 0, 'finish_reason': 'stop',
                         'message': {'role': 'assistant', 'content': json.dumps(response)}}],
        })

    with httpx.Client(transport=httpx.MockTransport(substitute)) as client:
        parsed = CompletenessResponse.model_validate(invoke_deepseek(
            request, api_key='offline-only', http_client=client).payload)
    require_searched_quotes(parsed, records)
    enriched = enrich_evidence(state, original, packet, parsed)
    assert enriched.candidates.relationships[:len(attached)] == original.relationships
    if selected is None:
        assert enriched.state == state
    else:
        addition, = enriched.candidates.relationships[len(attached):]
        assert addition.source_id == 's2'
        assert addition.supporting_text == QUALIFIED
