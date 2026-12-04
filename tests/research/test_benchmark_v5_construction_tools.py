import json
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest

from private_client_graph.research.benchmark_v5.construction_continuation import prepare, run, verify
from private_client_graph.research.benchmark_v5.contracts import Limits, MatterPlan
from private_client_graph.research.benchmark_v5.evidence_resources import CaseOpenRouter
from private_client_graph.research.benchmark_v5.providers import construction_route
from private_client_graph.research.live_accounting import initialize_task, task_state
from private_client_graph.research.benchmark_v5.storage import LiveAuthority
from private_client_graph.research.benchmark_v5.workflow import stage_packet

from test_benchmark_v5_case import DocumentaryProvider
from test_benchmark_v5_construction_continuation import _audit, _original


def test_native_tools_preserve_audit_findings_and_recover_action_feedback(tmp_path, monkeypatch):
    history, destination = tmp_path / 'history', tmp_path / 'run'
    identity, original = _original(history)
    destination.mkdir(mode=0o700)
    task = initialize_task(destination, 'offline native tools')
    limits = Limits.model_validate({'attempts': 103, 'max_usd': '45', 'repairs': 1,
                                    'total_input_tokens': 7_000_000, 'total_output_tokens': 1_200_000,
                                    'input_context': {}, 'native_construction': True,
                                    'construction_handoff': 'pcg-v5-construction-handoff-v1'})
    plan = prepare(history, identity, original, limits)
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=limits.attempts, approval_reference='HTTP only')
    finding = {'source_id': 'deed', 'reason': 'The attestation has an unfinished field.',
               'basis': [{'source_id': 'deed', 'quote': 'Signed [name].'}]}
    repeated_finding = {**finding, 'basis': [{'source_id': 'deed', 'quote': 'Not in the deed.'}]}
    native = []
    operations = []
    payload = None

    def send(url, **options):
        nonlocal payload
        body = options['json']
        wire = json.loads(body['messages'][1]['content'])
        payload = wire['documentary_input']
        if 'tools' in body:
            assert body['model'] == 'openai/gpt-5.5'
            assert body['tool_choice'] == 'required'
            assert body['reasoning']['effort'] == 'high'
            assert 'response_format' not in body
            functions = {row['function']['name']: row['function'] for row in body['tools']}
            assert set(functions['inspect_source']['parameters']['required']) == {'source_id', 'offset', 'rationale'}
            assert 'read' not in functions['inspect_source']['parameters']['properties']
            assert all(row['strict'] for row in functions.values())
            if not native:
                assert payload['construction_audit']['findings'] == [finding]
                assert payload['construction_audit']['status'] == 'partial'
                name, args = 'inspect_source', {'rationale': 'Read the filing without supplying its location.'}
                message = {'tool_calls': [{'id': 'tool-1', 'type': 'function', 'function': {
                    'name': name, 'arguments': json.dumps(args)}}]}
            elif len(native) in {1, 2}:
                if len(native) == 1:
                    feedback = payload['feedback']
                    assert {tuple(row['path']) for row in feedback['errors']} >= {
                        ('arguments', 'source_id'), ('arguments', 'offset')}
                    assert feedback['latest_rejected_submission']['tool_calls'][0]['function']['name'] == 'inspect_source'
                else:
                    assert payload['feedback']['latest_rejected_submission']['output'] == {'type': 'json_object'}
                message = {'content': '{"type":"json_object"}'}
            elif len(native) == 3:
                assert payload['feedback']['errors'][0]['code'] == 'tool_call_count'
                message = {'tool_calls': [{'id': 'tool-4', 'type': 'function', 'function': {
                    'name': 'inspect_assessment', 'arguments': '{"artifact":"proofs","index":0,"rationale":"Inspect the proof."}'}}]}
            elif len(native) == 4:
                assert payload['feedback']['entry']['alternatives']
                message = {'content': '{"type":"json_object","response":{"action":"stop","rationale":"An old envelope."}}'}
            elif len(native) == 5:
                assert payload['feedback']['latest_rejected_submission']['output']['response']['action'] == 'stop'
                message = {'tool_calls': [{'id': 'tool-6', 'type': 'function', 'function': {
                    'name': 'verify_construction', 'arguments': json.dumps({'rationale': 'Verify independently.',
                                                                          'findings': [finding, repeated_finding]})}}]}
            elif len(native) == 6:
                feedback = payload['feedback']
                assert {(tuple(row['path']), row['code']) for row in feedback['errors']} == {
                    (('arguments', 'findings', 1, 'source_id'), 'duplicate_source'),
                    (('arguments', 'findings', 1, 'basis', 0, 'quote'), 'non_exact_quote'),
                }
                assert feedback['latest_rejected_submission']['tool_calls'] == native[-1]['tool_calls']
                assert 'repair_sources' not in functions
                message = {'tool_calls': [{'id': 'tool-7', 'type': 'function', 'function': {
                    'name': 'verify_construction', 'arguments': json.dumps({'rationale': 'Verify this exact finding.',
                                                                          'findings': [finding]})}}]}
            else:
                assert payload['verified_repair_sources'] == []
                message = {'tool_calls': [{'id': 'tool-8', 'type': 'function', 'function': {
                    'name': 'stop', 'arguments': '{"rationale":"Independent verification declined the finding."}'}}]}
            native.append(message)
        else:
            native_schema = body.get('response_format', {}).get('json_schema', {})
            if native_schema.get('name') == 'pcg_case_audit_construction':
                assert body['model'] == 'openai/gpt-5.5'
                assert not {'reference','utility','commissioning'} & set(payload)
                audit = _audit(payload['sources'], [finding]).output
                audit['checks'][1]['observation'] = 'A' * 1024
                audit['checks'][2]['verdict'] = 'invalid_flag'
                message = {'content': json.dumps({'type': 'json_object', 'object': audit})}
                operations.append('audit')
            else:
                assert set(payload) == {'sources','cutoff','ontology','findings'}
                assert body['provider']['only'] == ['google-ai-studio'] and payload['findings'] == [finding]
                assert native_schema.get('name') == 'pcg_case_verify_construction' and body['reasoning']['effort'] == 'low'
                message = {'content': json.dumps({'findings': [{**finding, 'decision': 'not_confirmed'}]})}
                operations.append('verify')
        assert task_state(Path(task['ledger']))['used'] == len(native) + len(operations)
        return httpx2.Response(200, request=httpx2.Request('POST', url),
            json={'model':body['model'],'provider':body['provider']['only'][0],
                  'choices':[{'finish_reason':'tool_calls' if 'tool_calls' in message else 'stop','message':message}],
                  'usage':{'prompt_tokens':6500,'completion_tokens':400,'cost':'0.02'}})

    monkeypatch.setattr(httpx2,'post',send)
    result = run(destination, history, plan, 'native-feedback', CaseOpenRouter('fixture'), authority=authority)
    assert result['disposition'] == 'stopped_without_revision', result['reason']
    assert operations == ['audit','verify'] and len(native) == 8
    assert result['attempts'] == 10 and not result['panels']
    assert verify(destination, history, result['id']) == result


def test_designer_frontier_request_uses_high_reasoning_and_native_matter_schema(monkeypatch):
    packet = stage_packet('design', {'criteria': []}, construction_route(), MatterPlan)
    plan = DocumentaryProvider()(SimpleNamespace(stage='design', payload=packet.payload)).output

    def send(url, **options):
        body = options['json']
        assert body['model'] == 'openai/gpt-5.5' and body['max_tokens'] == 24576
        assert body['reasoning'] == {'effort': 'high', 'exclude': True}
        assert body['provider']['max_price'] == {'prompt': 6.0, 'completion': 36.0, 'request': 0}
        assert body['response_format']['json_schema']['name'] == 'pcg_case_design'
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'model': body['model'], 'provider': 'OpenAI', 'choices': [
                {'finish_reason': 'stop', 'message': {'content': json.dumps(plan)}}],
            'usage': {'prompt_tokens': 1000, 'completion_tokens': 800, 'cost': '0.02'}})

    monkeypatch.setattr(httpx2, 'post', send)
    assert MatterPlan.model_validate(CaseOpenRouter('fixture')(packet).output).sources
