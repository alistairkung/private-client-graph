import json
from decimal import Decimal
from time import monotonic

import httpx
import pytest

from private_client_graph.research.artifacts import BudgetExceeded
from private_client_graph.rsi.deepseek_relay import DeepSeekRelay, constrained_request
from private_client_graph.rsi.live_authority import Approval, LiveLedger, LivePlan, maximum_usd, runtime_commitments


def _plan():
    contract, runner = runtime_commitments()
    return LivePlan(snapshot='a' * 64, synthetic_cases=('a', 'b', 'c'), implementation_sha256='b' * 64,
                    independent_contract_sha256=contract, run_code_sha256=runner)


def _body(model='deepseek-v4-pro'):
    return {'model': model, 'messages': [{'role': 'user', 'content': 'A synthetic request.'}]}


def _success(request):
    body = json.loads(request.content)
    packet = {'id': 'fixture', 'model': body['model'], 'choices': [],
              'usage': {'prompt_tokens': 100, 'completion_tokens': 20, 'prompt_cache_hit_tokens': 10}}
    if body['stream']:
        return httpx.Response(200, content=f'data: {json.dumps(packet)}\n\ndata: [DONE]\n\n')
    return httpx.Response(200, json=packet)


def test_phase_reserves_all_attempts_and_keeps_evaluation_capacity(tmp_path):
    plan = _plan()
    with pytest.raises(ValueError, match='Explicit owner approval'):
        LiveLedger.authorize(tmp_path, plan, Approval(plan_sha256='e' * 64, owner_reference='test'))
    ledger = LiveLedger.authorize(tmp_path, plan, Approval(plan_sha256=plan.digest, owner_reference='mock'))
    dispatched = []

    def substitute(request):
        before = ledger.summary()
        assert before['attempts'] == len(dispatched) + 1
        assert before['receipted_attempts'] == len(dispatched)
        assert len(list((tmp_path / 'receipts').glob('*.request.json'))) == before['attempts']
        assert request.url == 'https://api.deepseek.com/chat/completions'
        assert request.headers['Authorization'] == 'Bearer fixture-key'
        assert 'fixture-key' not in request.content.decode()
        dispatched.append(json.loads(request.content))
        return _success(request)

    with httpx.Client(transport=httpx.MockTransport(substitute)) as client:
        relay = DeepSeekRelay(client, 'fixture-key', ledger)
        with pytest.raises(BudgetExceeded, match='phase is closed'):
            relay.send('coding', _body(), deadline=monotonic() + 5)
        ledger.begin('coding')
        for _ in range(12):
            relay.send('coding', _body(), deadline=monotonic() + 5)
        with pytest.raises(BudgetExceeded, match='allowance exhausted'):
            relay.send('coding', _body(), deadline=monotonic() + 5)
        assert len(dispatched) == 12
        for phase, calls in [('parent', 3), ('candidate', 6)]:
            ledger.begin(phase)
            for _ in range(calls):
                relay.send(phase, _body('deepseek-flash'), deadline=monotonic() + 5)
        with pytest.raises(BudgetExceeded):
            relay.send('candidate', _body('deepseek-flash'), deadline=monotonic() + 5)
    report = ledger.summary()
    assert report['attempts'] == 21 and report['usage_reconciled']
    assert report['reported_input_tokens'] == 2100 and report['reported_output_tokens'] == 420
    assert maximum_usd() == Decimal('0.82427904')
    assert 'fixture-key' not in ''.join(path.read_text() for path in (tmp_path / 'receipts').glob('*.json'))


@pytest.mark.parametrize('provider_response', [httpx.Response(429), httpx.Response(200, content='data: [DONE]')])
def test_uncertain_or_rejected_dispatch_is_never_retried(tmp_path, provider_response):
    plan = _plan()
    ledger = LiveLedger.authorize(tmp_path, plan, Approval(plan_sha256=plan.digest, owner_reference='mock'))
    ledger.begin('coding')
    called = []

    def mock(request):
        called.append(request.url)
        return provider_response

    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        relay = DeepSeekRelay(client, 'fixture-key', ledger)
        for _ in range(2):
            with pytest.raises(BudgetExceeded):
                relay.send('coding', _body(), deadline=monotonic() + 5)
    assert len(called) == ledger.summary()['attempts'] == 1
    assert not ledger.summary()['usage_reconciled']
    assert (tmp_path / 'stop.json').is_file()


def test_gateway_limits_model_tools_content_and_completion_tokens():
    forwarded = constrained_request('coding', {**_body(), 'max_tokens': 100_000, 'thinking': {'type': 'enabled'},
                                               'base_url': 'https://ignored.invalid'})
    assert forwarded['thinking'] == {'type': 'disabled'} and forwarded['max_tokens'] == 4096
    assert forwarded['stream_options'] == {'include_usage': True}
    assert 'base_url' not in forwarded
    with pytest.raises(BudgetExceeded, match='model'):
        constrained_request('coding', _body('deepseek-flash'))
    with pytest.raises(BudgetExceeded, match='function tools'):
        constrained_request('coding', {**_body(), 'tools': [{'type': 'web_search'}]})
    with pytest.raises(BudgetExceeded, match='envelope'):
        constrained_request('coding', {**_body(), 'messages': [{'role': 'user', 'content': 'x' * 32768}]})


def test_receipt_without_expected_usage_is_closed(tmp_path):
    plan = _plan()
    ledger = LiveLedger.authorize(tmp_path, plan, Approval(plan_sha256=plan.digest, owner_reference='mock'))
    ledger.begin('parent')
    with httpx.Client(transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={'model': 'deepseek-flash', 'choices': []}))) as client:
        relay = DeepSeekRelay(client, 'fixture-key', ledger)
        with pytest.raises(BudgetExceeded, match='reconcile'):
            relay.send('parent', _body('deepseek-flash'), deadline=monotonic() + 5)
    assert ledger.summary()['attempts'] == 1 and not ledger.summary()['usage_reconciled']



@pytest.mark.parametrize('changed', ['live_contract.py', 'live_pilot.py'])
def test_runtime_change_after_approval_is_rejected_before_dispatch(tmp_path, monkeypatch, changed):
    from private_client_graph.rsi import live_authority

    package = tmp_path / 'runtime'
    package.mkdir()
    (package / 'live_contract.py').write_text('contract')
    (package / 'live_pilot.py').write_text('runner')
    monkeypatch.setattr(live_authority, '_PACKAGE', package)
    plan = _plan()
    ledger = LiveLedger.authorize(tmp_path / 'ledger', plan,
                                  Approval(plan_sha256=plan.digest, owner_reference='mock'))
    ledger.begin('coding')
    (package / changed).write_text('modified')
    with pytest.raises(ValueError, match='approved independent contract or runner code changed'):
        ledger.reserve('coding', _body())
    assert ledger.summary()['attempts'] == 0


def test_approved_coding_profile_keeps_a_bounded_tools_and_transcript_envelope():
    tools = [{'type': 'function', 'function': {'name': f'fixture_{index}', 'description': 'schema' * 500,
             'parameters': {'type': 'object', 'properties': {}}}} for index in range(5)]
    packet = {**_body(), 'tools': tools, 'messages': [
        {'role': 'system', 'content': 'system' * 1600},
        {'role': 'user', 'content': 'intervention' * 150},
        {'role': 'assistant', 'content': None, 'reasoning_content': 'unexpected replay reasoning' * 2500,
         'tool_calls': [{'id': 'call_1', 'type': 'function',
                        'function': {'name': 'fixture_1', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'call_1', 'content': 'source excerpt' * 550},
    ]}
    with pytest.raises(BudgetExceeded, match='text and framing envelope'):
        constrained_request('coding', packet)
    expanded = constrained_request('coding', packet, 'compacting-v1')
    assert expanded['tools'] == tools and expanded['max_tokens'] == 8192
    assert 'reasoning_content' not in expanded['messages'][2]
    assert expanded['messages'][3] == packet['messages'][3]
    packet['messages'][-1]['content'] *= 12
    with pytest.raises(BudgetExceeded, match='serialized bytes plus 4096 framing, limit 96000'):
        constrained_request('coding', packet, 'compacting-v1')
    with pytest.raises(BudgetExceeded, match='text and framing envelope'):
        constrained_request('candidate', {**packet, 'model': 'deepseek-flash'}, 'compacting-v1')
