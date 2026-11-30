import json
from hashlib import sha256

import httpx
import pytest

from private_client_graph.models.source import Source
from private_client_graph.research.demo import recorded_response, recording_key
from private_client_graph.research.fixtures import load_inputs
from private_client_graph.research.provider import ModelRequest, ModelSettings, invoke_deepseek, request_messages


def test_real_sdk_sends_only_source_candidates_and_preserves_usage_and_raw_response():
    sample = load_inputs()[-2]
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        assert body['model'] == 'deepseek-flash'
        assert body['thinking'] == {'type': 'disabled'}
        data = json.loads(body['messages'][1]['content'])
        assert data == {'source': sample.source, 'extraction': sample.extraction.model_dump()}
        assert 'annotations' not in data and 'truth' not in data
        tool = body['tools'][0]['function']['name']
        return httpx.Response(200, json={
            'id': 'recorded_response', 'model': 'deepseek-flash', 'object': 'chat.completion', 'created': 0,
            'choices': [{'index': 0, 'finish_reason': 'tool_calls', 'message': {'role': 'assistant', 'content': '',
                'tool_calls': [{'id': 'edit', 'type': 'function', 'function': {'name': tool, 'arguments': '{"edits": []}'}}]}}],
            'usage': {'prompt_tokens': 100, 'completion_tokens': 10, 'total_tokens': 110,
                      'prompt_cache_hit_tokens': 20, 'prompt_cache_miss_tokens': 80},
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = invoke_deepseek(ModelRequest(stage='resolution', source=sample.source,
            extraction=sample.extraction, settings=ModelSettings()), api_key='test-only', http_client=client)
    assert len(requests) == 1
    assert result.payload == {'edits': []}
    assert result.usage.input_tokens == 100
    assert result.usage.cached_tokens == 20
    assert result.usage.output_tokens == 10
    assert result.raw_response['response_metadata']['model_name'] == 'deepseek-flash'


def test_bad_structured_output_keeps_raw_message_and_does_not_retry():
    sample = load_inputs()[-2]
    calls = []

    def respond(request):
        calls.append(request)
        tool = json.loads(request.content)['tools'][0]['function']['name']
        return httpx.Response(200, json={
            'id': 'broken', 'model': 'deepseek-flash', 'object': 'chat.completion', 'created': 0,
            'choices': [{'index': 0, 'finish_reason': 'tool_calls', 'message': {'role': 'assistant', 'content': '',
                'tool_calls': [{'id': 'edit', 'type': 'function', 'function': {'name': tool, 'arguments': '{"edits": "wrong"}'}}]}}],
            'usage': {'prompt_tokens': 20, 'completion_tokens': 5, 'total_tokens': 25}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = invoke_deepseek(ModelRequest(stage='resolution', source=sample.source,
            extraction=sample.extraction, settings=ModelSettings()), api_key='secret', http_client=client)
    assert len(calls) == 1
    assert result.payload is None and result.error_type == 'ValidationError'
    assert result.raw_response['tool_calls'][0]['args'] == {'edits': 'wrong'}
    assert result.usage.input_tokens == 20


def test_full_context_extraction_rejects_an_incomplete_candidate_without_retrying():
    source = Source(id='notice', title='Notice', text='The beneficiary is subject to a nomination.')
    candidate = {'source_name': 'Example Person', 'target_name': '', 'relationship_type': 'beneficiary_of',
                 'supporting_text': '', 'source_id': ''}
    arguments = {'relationships': [candidate]}
    calls = []

    def respond(request):
        calls.append(request)
        tool = json.loads(request.content)['tools'][0]['function']['name']
        return httpx.Response(200, json={
            'id': 'incomplete-extraction', 'model': 'deepseek-flash', 'object': 'chat.completion', 'created': 0,
            'choices': [{'index': 0, 'finish_reason': 'tool_calls', 'message': {'role': 'assistant', 'content': '',
                'tool_calls': [{'id': 'extraction', 'type': 'function',
                                'function': {'name': tool, 'arguments': json.dumps(arguments)}}]}}],
        })

    request = ModelRequest(stage='extraction', source=source.text, sources=[source],
                           settings=ModelSettings(), extractor_version='v2')
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = invoke_deepseek(request, api_key='test-only', http_client=client)
    assert len(calls) == 1
    assert result.payload is None and result.error_type == 'ValidationError'
    assert result.raw_response['tool_calls'][0]['args'] == arguments


def test_persistable_response_uses_safe_fields_and_redacts_credentials():
    sample = load_inputs()[-2]
    api_key = 'credential-that-must-not-persist'

    def respond(request):
        body = json.loads(request.content)
        tool = body['tools'][0]['function']['name']
        return httpx.Response(200, json={
            'id': f'response-{api_key}',
            'model': f'model-{api_key}',
            'object': 'chat.completion',
            'created': 0,
            'system_fingerprint': f'fingerprint-{api_key}',
            'authorization': f'Bearer {api_key}',
            'choices': [{'index': 0, 'finish_reason': 'tool_calls', 'message': {
                'role': 'assistant', 'content': '',
                'tool_calls': [{'id': 'edit', 'type': 'function', 'function': {
                    'name': tool,
                    'arguments': json.dumps({'edits': [{
                        'candidate_index': 1,
                        'endpoint': 'source_name',
                        'name': api_key,
                    }]})}}],
            }}],
            'usage': {'prompt_tokens': 20, 'completion_tokens': 5, 'total_tokens': 25},
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = invoke_deepseek(
            ModelRequest(stage='resolution', source=sample.source,
                         extraction=sample.extraction, settings=ModelSettings()),
            api_key=api_key,
            http_client=client,
        )

    persisted = result.model_dump_json()
    assert api_key not in persisted
    assert '[redacted]' in persisted
    assert 'authorization' not in persisted.lower()
    assert set(result.raw_response) == {
        'content', 'id', 'tool_calls', 'invalid_tool_calls', 'response_metadata'
    }
    assert set(result.raw_response['response_metadata']) <= {
        'finish_reason', 'id', 'model_name', 'system_fingerprint'
    }


def test_extraction_uses_original_prompt_and_exact_source_and_transport_never_retries():
    from private_client_graph.extract import EXTRACTION_PROMPT
    calls = []
    def respond(request):
        calls.append(request)
        body = json.loads(request.content)
        assert body['messages'] == [{'role': 'system', 'content': EXTRACTION_PROMPT},
                                    {'role': 'user', 'content': 'Exact {Source}\n'}]
        return httpx.Response(429, json={'error': {'message': 'rate limited'}})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(Exception):
            invoke_deepseek(ModelRequest(stage='extraction', source='Exact {Source}\n', settings=ModelSettings()),
                            api_key='secret', http_client=client)
    assert len(calls) == 1


def test_versioned_full_context_prompt_changes_only_the_system_message():
    sources = [Source(id='appointment', title='Deed', text='Exact {Source} text.')]
    bodies = []

    def respond(request):
        body = json.loads(request.content)
        bodies.append(body)
        tool = body['tools'][0]['function']['name']
        return httpx.Response(200, json={
            'id': 'recorded_response', 'model': 'deepseek-flash', 'object': 'chat.completion', 'created': 0,
            'choices': [{'index': 0, 'finish_reason': 'tool_calls', 'message': {'role': 'assistant', 'content': '',
                'tool_calls': [{'id': 'extraction', 'type': 'function',
                                'function': {'name': tool, 'arguments': '{"relationships": []}'}}]}}],
        })

    original_request = ModelRequest(stage='extraction', source=sources[0].text, sources=sources,
                                    settings=ModelSettings())
    treatment_request = ModelRequest.model_validate({
        **original_request.model_dump(), 'extractor_version': 'v2',
    })
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        for request in (original_request, treatment_request):
            result = invoke_deepseek(request, api_key='test-only', http_client=client)
            assert result.payload == {'relationships': []}
            assert [message['content'] for message in bodies[-1]['messages']] == [
                content for _, content in request_messages(request)
            ]

    original, treatment = bodies
    assert original.keys() == treatment.keys()
    assert {k: v for k, v in original.items() if k != 'messages'} == {
        k: v for k, v in treatment.items() if k != 'messages'}
    original_system, original_sources = original['messages']
    treatment_system, treatment_sources = treatment['messages']
    assert original_sources == treatment_sources
    assert json.loads(treatment_sources['content']) == [source.model_dump() for source in sources]
    assert sha256(original_system['content'].encode()).hexdigest() == (
        'd67afaeb19c26448a6779d9576800cc50ca399c634ad81a1a02b847be0a9dfae')
    assert sha256(treatment_system['content'].encode()).hexdigest() == (
        '171e3667000940230ee954b2994fae4d7d57de1325440173f23fb6260ebaed27')
    assert 'every materially necessary' in treatment_system['content']
    assert 'one candidate row per quotation' in treatment_system['content']
    assert 'Repeated mentions need only one candidate' not in treatment_system['content']


def test_recorded_extraction_cannot_reuse_the_v1_response_for_v2():
    source = Source(id='deed', title='Deed', text='Alice is trustee of Harbour Trust.')
    original = ModelRequest(stage='extraction', source=source.text, sources=[source], settings=ModelSettings())
    treatment = ModelRequest.model_validate({**original.model_dump(), 'extractor_version': 'v2'})
    baseline_response = {'relationships': []}
    records = {'extraction': {recording_key(original): baseline_response}}
    assert recorded_response(original, records=records).payload == baseline_response
    with pytest.raises(ValueError, match='No deterministic response recorded'):
        recorded_response(treatment, records=records)


@pytest.mark.parametrize(('hybrid', 'content', 'finish_reason', 'expected'), [
    (False, '{"decisions":[]}', 'stop', {'decisions': []}),
    (False, '{"decisions":[', 'stop', None),
    (False, '{"decisions":[],"decisions":[]}', 'stop', None),
    (False, '{"decisions":[]}', 'length', None),
    (True, '{"relationships":[]}', 'stop', {'relationships': [], 'unresolved': []}),
    (True, '{"decisions":[]}', 'stop', None),
    (True, '{"relationships":[],"relationships":[]}', 'stop', None),
])
def test_reconciliation_sdk_uses_single_strict_json_call_and_no_tools(hybrid, content, finish_reason, expected):
    from private_client_graph.extraction.final_supported_relationships import FINAL_SUPPORTED_PROMPT
    from private_client_graph.extraction.parallel_discovery import WorkerOutput
    from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
    from private_client_graph.research.reconciliation_replay import reconciliation_request

    source = Source(id='deed', title='Deed', text='Frozen documentary text.')
    empty = WorkerOutput(relationships=[], findings=[])
    packet = build_reconciliation_packet([source], {'graph_worker': empty, 'evidence_worker': empty})
    bodies = []

    def respond(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={
            'id': 'reconciliation-fixture', 'model': 'deepseek-flash', 'object': 'chat.completion', 'created': 0,
            'choices': [{'index': 0, 'finish_reason': finish_reason,
                         'message': {'role': 'assistant', 'content': content}}],
            'usage': {'prompt_tokens': 50, 'completion_tokens': 4, 'total_tokens': 54},
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        response = invoke_deepseek(reconciliation_request(packet, ModelSettings(), hybrid=hybrid),
            api_key='test-only', http_client=client, max_output_tokens=8192)

    assert response.payload == expected
    assert response.raw_response['content'] == content
    assert response.usage.input_tokens == 50
    assert len(bodies) == 1
    body = bodies[0]
    if hybrid:
        assert body['messages'][0]['content'] == FINAL_SUPPORTED_PROMPT
    assert body['response_format'] == {'type': 'json_object'}
    assert body['max_tokens'] == 8192 and 'tools' not in body
    assert json.loads(body['messages'][1]['content'])['sources'] == [source.model_dump()]
