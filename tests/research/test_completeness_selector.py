"""Versioned selector transport and provider-free prompt fixtures."""
from hashlib import sha256
import json

import httpx
import pytest

from private_client_graph.extraction.evidence_completeness import (
    CompletenessPacket, CompletenessResponse, CompletenessSearchResponse, CompletenessSelection,
    build_completeness_packet, build_completeness_selection, completeness_search_packet,
    enrich_evidence, require_searched_quotes, review_completeness_proposals,
)
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult, SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.research.agent_designs import EVIDENCE_COMPLETENESS, completeness_selector_version, get_agent_design
from private_client_graph.research.provider import ModelRequest, invoke_deepseek, request_messages


def test_documentary_selector_preserves_the_frozen_selector_contracts():
    current = get_agent_design(EVIDENCE_COMPLETENESS)
    assert current.label.version == 4
    original = get_agent_design(EVIDENCE_COMPLETENESS, version=1)
    revised = get_agent_design(EVIDENCE_COMPLETENESS, version=2)
    control = get_agent_design(EVIDENCE_COMPLETENESS, version=3)
    changes = {stage for stage, digest in revised.prompt_hashes
               if digest != dict(original.prompt_hashes)[stage]}
    assert changes == {'completeness_selection'}
    assert original.response_schema_sha256 == revised.response_schema_sha256 == current.response_schema_sha256
    assert control.prompt_hashes == revised.prompt_hashes
    assert current.default_settings() == control.default_settings()
    assert {stage for stage, digest in current.prompt_hashes if digest != dict(control.prompt_hashes)[stage]} == {
        'completeness_selection',
    }

    packet = CompletenessSelection(
        plan={'graph': CompletenessPacket(sources=[], entities=[], relationships=[], evidence=[], unresolved=[]),
              'source_ids': ['fixture']}, queries=[], searches=[],
    )
    historical = ModelRequest(stage='completeness_selection', source='', settings=original.default_settings(),
                              completeness_selection=packet)
    revised_request = historical.model_copy(update={'completeness_selection_version': 2})
    current_request = historical.model_copy(update={
        'completeness_selection_version': completeness_selector_version(current.label.version)})
    assert 'completeness_selection_version' not in historical.model_dump(mode='json')
    assert request_messages(historical)[1] == request_messages(revised_request)[1]
    assert request_messages(revised_request)[1] == request_messages(current_request)[1]
    old_prompt = request_messages(historical)[0][1]
    new_prompt = request_messages(revised_request)[0][1]
    assert sha256(old_prompt.encode()).hexdigest() == '0f06258d6988065be5cf2c350cdfc4c10e4af18879dadf41bc7580ce034cccfe'
    assert sha256(new_prompt.encode()).hexdigest() == 'a78d99c4ba6d6f25ddb1e6af62d38f51bd396dbb89b621711cc443f4168275b2'
    treatment_prompt = request_messages(current_request)[0][1]
    assert 'gap in documentary justification' in treatment_prompt
    assert 'independent firsthand corroboration' in ' '.join(treatment_prompt.split())
    for section in ('Relevance:', 'Contextual integrity:', 'Abstention example:'):
        assert treatment_prompt.split(section)[1].split('\n\n')[0] == new_prompt.split(section)[1].split('\n\n')[0]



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
                           completeness_selection=selection,
                           completeness_selection_version=completeness_selector_version(design.label.version))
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


@pytest.mark.parametrize(('quotation', 'explanation'), [
    pytest.param('Under clause 4, appointment of an Orchard Trust trustee is reserved to the council.',
                 'Identifies the governing authority for the recorded appointment.', id='authority'),
    pytest.param('I certified this appointment entry against the original Orchard Trust register.',
                 'Establishes the source of the copy cited for the appointment.', id='provenance'),
    pytest.param('Mira, whom the appointment notice names, is Mira Venn of the West Office.',
                 'Disambiguates the appointee named in the existing notice.', id='identity'),
    pytest.param('The registrar recorded the signed acceptance on which the appointment depended.',
                 'Establishes that the stated operative condition was satisfied.', id='operative-condition'),
    pytest.param('I attended the meeting and saw the chair sign Mira’s appointment for Orchard Trust.',
                 'Provides independent firsthand corroboration of the same appointment.', id='corroboration'),
    pytest.param('The appointment took effect on 5 May for administration only, excluding distributions.',
                 'Qualifies the scope of the appointment already stated in the notice.', id='limitation'),
])
def test_documentary_justification_can_add_support_to_an_already_evidenced_relationship(quotation, explanation):
    sources = [Source(id='notice', title='Appointment notice', text=APPOINTMENT),
               Source(id='record', title='Independent record', text=quotation)]
    original = SourcedExtractionResult(relationships=[SourcedRelationshipCandidate(
        source_name='Mira', relationship_type='trustee_of', target_name='Orchard Trust',
        source_id='notice', supporting_text=APPOINTMENT)])
    parent = build_canonical_state(original.relationships, sources=sources)
    packet = build_completeness_packet(parent, [])
    queries = CompletenessSearchResponse.model_validate({'searches': [{
        'flag_id': 'r001', 'status': 'search', 'missing_fact': 'What supports the reported appointment?',
        'hints': [{'id': 'h1', 'kind': 'phrase', 'text': 'appointment'}],
    }]})
    records = build_completeness_selection(queries, sources, {'r001'})
    response = CompletenessResponse.model_validate({'additions': [{
        'relationship_id': 'r001', 'source_id': 'record', 'quotation': quotation, 'explanation': explanation,
    }]})

    eligible, rejections = review_completeness_proposals(packet, response, records)
    assert eligible == [0] and rejections == []
    enriched = enrich_evidence(parent, original, packet, response)
    assert enriched.candidates.relationships[0] == original.relationships[0]
    assert enriched.candidates.relationships[1].supporting_text == quotation
    assert enriched.candidates.relationships[1].source_id == 'record'
    # Mechanical support for full context and search remains deliberately distinct.
    assert review_completeness_proposals(packet, response, None) == ([0], [])
    elsewhere = [row.model_copy(update={'flag_id': 'r002'}) for row in records]
    eligible, rejections = review_completeness_proposals(packet, response, elsewhere)
    assert eligible == []
    assert [(row.index, row.reason) for row in rejections] == [(0, 'outside_returned_passages')]
