from decimal import Decimal
from pathlib import Path

import pytest

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5 import output_probe
from private_client_graph.research.benchmark_v5.providers import ModelRoute, OpenRouter, ProviderResponse
from private_client_graph.research.benchmark_v5.storage import LiveAuthority, case_dir, put_record
from private_client_graph.research.live_accounting import initialize_task, task_state
from private_client_graph.research.retained_inputs import value_digest


def test_stage_probe_reuses_old_inputs_without_redispatch_or_admission(tmp_path, monkeypatch):
    history = tmp_path / 'history'
    execution = tmp_path / 'execution'
    frozen = {'cutoff': '2000-01-01', 'sources': [{'id': 'letter', 'title': 'Letter', 'text': 'Text'}]}
    for case, stage, slots in (
        (output_probe._EXPLORATORY, 'author', output_probe._AUTHORS),
        (output_probe._HYPOTHESIS, 'review', output_probe._READERS),
    ):
        directory = case_dir(history, case)
        receipts = {}
        for slot in slots:
            payload = ({'purpose': 'participant-local task', 'received': []} if stage == 'author'
                       else {**frozen, 'ontology': ['spouse_of']})
            request = {'stage': stage, 'payload': payload, 'route': ModelRoute(output_limit=8192).model_dump(mode='json')}
            path = directory / 'attempts' / f'{slot}.start.json'
            put_record(path, {'request': request, 'request_digest': value_digest(request)})
            receipts[path.name] = checksum(path.read_bytes())
        put_record(directory / 'sources-0.json', frozen)
        put_record(directory / 'result.json', {'receipt_digests': receipts})

    plan = output_probe.prepare_probe(history)
    assert plan.limits.attempts == 7
    assert plan.limits.max_usd == Decimal('0.681984')
    assert all(trial.packet.payload == {**frozen, 'ontology': ['spouse_of']} for trial in plan.trials[2:])
    assert not execution.exists()

    execution.mkdir(mode=0o700)
    task = initialize_task(execution, 'output probe fixture')
    calls = []

    def fake_call(self, packet):
        calls.append(packet)
        output = {'title': 'Letter', 'text': 'Text'} if packet.stage == 'author' else {
            'relationships': [], 'unresolved': [], 'contradictions': [],
        }
        if len(calls) == 3:
            return ProviderResponse(output={}, finish_reason='length', native_finish_reason='max_output_tokens',
                                    usd=Decimal('0.02'))
        return ProviderResponse(output=output, finish_reason='stop', usd=Decimal('0.001'))

    monkeypatch.setattr(OpenRouter, '__call__', fake_call)
    provider = OpenRouter('unused fixture credential')
    authority = LiveAuthority(plan_digest=plan.digest, approval_reference='fixture', task_cap=7)
    with pytest.raises(ValueError, match='authorization'):
        output_probe.run_probe(execution, plan, 'fixture', authority.model_copy(update={'task_cap': 8}), provider)
    assert calls == []
    result = output_probe.run_probe(execution, plan, 'fixture', authority, provider)
    assert result['attempts'] == 7
    assert result['reported_usd'] == '0.026'
    assert result['passed'] is False
    assert result['dispositions'][output_probe._READERS[0]] == {
        'invalid_output': 'Provider completion ended with length',
    }
    assert list(result['dispositions'].values()).count('valid') == 6
    assert task_state(Path(task['ledger']))['used'] == 7
    assert not (execution / 'v5-cases').exists()
    assert output_probe.verify_probe(execution, result['probe_id']) == result
    assert output_probe.run_probe(execution, plan, 'fixture', authority, provider) == result
    assert len(calls) == 7

    first = case_dir(history, output_probe._EXPLORATORY) / 'attempts' / f'{output_probe._AUTHORS[0]}.start.json'
    first.write_text(first.read_text() + '\n')
    with pytest.raises(ValueError, match='differs from the completed commission'):
        output_probe.prepare_probe(history)


def test_reviewer_retest_precommits_both_full_panels_over_original_inputs(tmp_path):
    root = tmp_path / 'history'
    cutoff = '2000-01-01'
    original = {}
    for _, case in output_probe._RETESTS:
        directory = case_dir(root, case)
        frozen = {'cutoff': cutoff, 'sources': [{'id': 'letter', 'title': 'Letter', 'text': case}]}
        original[case] = {**frozen, 'ontology': ['spouse_of']}
        receipts = {}
        for slot in output_probe._READERS:
            request = {'stage': 'review', 'payload': original[case],
                       'route': ModelRoute(output_limit=8192).model_dump(mode='json')}
            path = directory / 'attempts' / f'{slot}.start.json'
            put_record(path, {'request': request, 'request_digest': value_digest(request)})
            receipts[path.name] = checksum(path.read_bytes())
        put_record(directory / 'sources-0.json', frozen)
        put_record(directory / 'result.json', {'receipt_digests': receipts})

    plan = output_probe.prepare_probe(root, study='reviewer-canonicalisation')
    assert (plan.limits.attempts, plan.limits.output_retries, plan.limits.max_usd) == (10, 0, Decimal('1.105920'))
    assert len({trial.slot for trial in plan.trials}) == 10
    assert all(trial.packet.stage == 'review' and trial.packet.payload == original[trial.original_case]
               for trial in plan.trials)
    assert not (root / 'live-task.json').exists()


def test_remediation_probe_accounts_for_corrections_and_replays(tmp_path, monkeypatch):
    root = tmp_path / 'history'
    for _, case in output_probe._RETESTS:
        directory = case_dir(root, case)
        frozen = {'cutoff': '2000-01-01', 'sources': [{'id': 'letter', 'title': 'Letter', 'text': case}]}
        receipts = {}
        for slot in output_probe._READERS:
            request = {'stage': 'review', 'payload': {**frozen, 'ontology': ['spouse_of']},
                       'route': ModelRoute(output_limit=8192).model_dump(mode='json')}
            path = directory / 'attempts' / f'{slot}.start.json'
            put_record(path, {'request': request, 'request_digest': value_digest(request)})
            receipts[path.name] = checksum(path.read_bytes())
        put_record(directory / 'sources-0.json', frozen)
        put_record(directory / 'result.json', {'receipt_digests': receipts})

    plan = output_probe.prepare_probe(root, study='reviewer-remediation')
    assert len(plan.trials) == 10
    assert (plan.limits.attempts, plan.limits.max_usd) == (20, Decimal('2.211840'))
    assert plan.limits.remediation.reviewer_reconsideration
    assert not (root / 'live-task.json').exists()

    execution = tmp_path / 'execution'
    execution.mkdir(mode=0o700)
    task = initialize_task(execution, 'remediation probe fixture')
    calls = []
    empty_review = {'relationships': [], 'unresolved': [], 'contradictions': []}

    def fake_call(self, packet):
        calls.append(packet)
        if len(calls) == 1:
            return ProviderResponse(output={}, finish_reason='length', usd=Decimal('0.02'))
        if 'remediation' in packet.payload:
            return ProviderResponse(output={'action': 'resubmit_artifact', 'reflection': 'Complete the JSON.',
                                            'artifact': empty_review}, usd=Decimal('0.001'))
        return ProviderResponse(output=empty_review, usd=Decimal('0.001'))

    monkeypatch.setattr(OpenRouter, '__call__', fake_call)
    authority = LiveAuthority(plan_digest=plan.digest, approval_reference='fixture', task_cap=20)
    result = output_probe.run_probe(execution, plan, 'remediation-fixture', authority, OpenRouter('unused-fixture'))
    assert result['passed'] is True
    assert result['attempts'] == task_state(Path(task['ledger']))['used'] == 11
    assert result['remediation_summary']['initial_valid'] == 9
    assert result['remediation_summary']['successful_remediations'] == 1
    assert result['remediation_summary']['incremental_reported_usd'] == '0.001'
    assert output_probe.verify_probe(execution, result['probe_id']) == result
    assert not (execution / 'v5-cases').exists()


@pytest.mark.parametrize('minimal_reply', ['valid', 'no_action', 'oversize_error'])
def test_deepseek_probe_gates_the_exact_retained_reflection(tmp_path, monkeypatch, minimal_reply):
    import httpx2

    from private_client_graph.research.benchmark_v5.construction_tools import tool_definitions
    from private_client_graph.research.benchmark_v5.providers import Packet, construction_route
    from private_client_graph.research.benchmark_v5.storage import read_record

    history = tmp_path / 'history'
    execution = tmp_path / 'execution'
    directory = case_dir(history, 'failed-reflection')
    names = ['inspect_source', 'search_sources', 'accept', 'stop', 'repair_draft']
    packet = Packet(stage='reflect', prompt='Original reflection', payload={'sources': [{'id': 'letter'}]},
                    output_schema={}, route=construction_route('deepseek-v4-pro'), tools=tool_definitions(names))
    plan = {'request': {'visibility': 'development'}}
    put_record(directory / 'submission.json', {'plan': plan, 'plan_digest': value_digest(plan)})
    start = directory / 'attempts' / 'r0-reflect-1.start.json'
    outcome = start.with_name('r0-reflect-1.result.json')
    request = packet.model_dump(mode='json')
    put_record(start, {'request': request, 'request_digest': value_digest(request)})
    put_record(outcome, {'failure': 'Provider HTTP 404', 'response': None})
    result_path = directory / 'result.json'
    put_record(result_path, {'case_id': directory.name, 'disposition': 'failed', 'admission': None,
                             'receipt_digests': {path.name: checksum(path.read_bytes()) for path in (start, outcome)}})
    probe = output_probe.prepare_probe(history, study='deepseek-reflection', parent_case=directory.name)
    assert probe.trials[-1].packet == packet
    assert probe.limits.attempts == 2 and probe.limits.max_usd == Decimal('0.313344')
    assert not execution.exists()
    execution.mkdir(mode=0o700)
    task = initialize_task(execution, 'Output probe fixture')
    calls = []

    def post(url, *, json, headers, **kwargs):
        calls.append(json)
        index = len(calls)
        assert json['tool_choice'] == 'auto' and json['reasoning'] == {'effort': 'high', 'exclude': True}
        assert json['provider']['only'] == ['deepinfra/fp8'] and json['provider']['require_parameters']
        assert not json['provider']['allow_fallbacks'] and 'response_format' not in json
        assert json['max_tokens'] == (4096 if index == 1 else 24576)
        assert [tool['function']['name'] for tool in json['tools']] == (['stop'] if index == 1 else names)
        request = httpx2.Request('POST', url, headers=headers)
        if minimal_reply == 'oversize_error':
            return httpx2.Response(404, request=request, headers={'x-request-id': 'req-oversize'},
                                   content=b'private-key-fixture ' * 2000)
        message = {'content': 'No tool call.'} if minimal_reply == 'no_action' else {
            'tool_calls': [{'type': 'function', 'function': {
                'name': 'stop', 'arguments': '{"rationale":"Checked the fixture."}'}}]}
        return httpx2.Response(200, request=request, json={
            'model': packet.route.model, 'provider': 'DeepInfra', 'id': f'gen-fixture{index}',
            'choices': [{'finish_reason': 'tool_calls', 'message': message}],
            'usage': {'cost': '0.001', 'prompt_tokens': 300, 'completion_tokens': 30,
                      'completion_tokens_details': {'reasoning_tokens': 15}},
        })

    monkeypatch.setattr(httpx2, 'post', post)
    authority = LiveAuthority(plan_digest=probe.digest, approval_reference='fixture', task_cap=2)
    provider = OpenRouter('private-key-fixture')
    with pytest.raises(ValueError, match='exact plan'):
        output_probe.run_probe(execution, probe, 'wrong-cap', authority.model_copy(update={'task_cap': 1}), provider)
    assert not calls
    result = output_probe.run_probe(execution, probe, 'compatibility', authority, provider)
    assert result['passed'] is (minimal_reply == 'valid')
    assert result['attempts'] == task_state(Path(task['ledger']))['used'] == len(calls)
    if minimal_reply == 'valid':
        assert result['attempts'] == 2 and result['reported_usd'] == '0.002'
    else:
        assert result['attempts'] == 1 and result['reserved_usd'] == '0.079872'
        assert 'retained-reflection' not in result['dispositions']
    if minimal_reply == 'oversize_error':
        receipt = execution / 'v5-output-probes' / result['probe_id'] / 'attempts' / 'typed-tool.result.json'
        assert read_record(receipt)['provider_error'] == {
            'http_status': 404, 'body': 'oversize', 'request_ids': {'x-request-id': 'req-oversize'},
        }
        assert 'private-key-fixture' not in receipt.read_text()
        assert result['reported_usd'] is None
    monkeypatch.setattr(httpx2, 'post', lambda *args, **kwargs: pytest.fail('Replay must stay offline'))
    assert output_probe.verify_probe(execution, result['probe_id']) == result
    assert not (execution / 'v5-cases').exists()
    assert read_record(outcome) == {'failure': 'Provider HTTP 404', 'response': None}
