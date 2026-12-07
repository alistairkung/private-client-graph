import json
import os
from decimal import Decimal
from pathlib import Path
from time import monotonic

import pytest

from private_client_graph.research.artifacts import BudgetExceeded
from private_client_graph.rsi.contracts import FRONTIER_CODING_MODEL, ImplementationRequest, ImplementationRfi, RfiDecision
from private_client_graph.rsi.deepseek_relay import constrained_request
from private_client_graph.rsi.live_authority import allowance
from private_client_graph.rsi.openrouter_coding import routed_usage
from private_client_graph.rsi.git_store import git
from private_client_graph.rsi.opencode import (
    NativeCodingAuthority, _EXPERIMENTAL_IMPLEMENTATION_MANDATE, _RUN_DEVELOPMENT_EVALUATION,
    _configuration, _prompt, _stream, run_opencode,
)
from private_client_graph.rsi.sandbox import isolated, resolve_image

from test_boundaries import _repository


_LIMITS = allowance('coding', 'native-v1', expanded_context=True, coding_model=FRONTIER_CODING_MODEL)
_DETAILS = [{'type': 'reasoning.text', 'format': 'anthropic-claude-v1', 'index': 0,
             'text': 'Fixture thinking.', 'signature': 'fixture-signature'}]


def route_packet(messages, **other):
    return constrained_request('coding', {'model': FRONTIER_CODING_MODEL, 'messages': messages, **other},
                               'native-v1', expanded_context=True, coding_model=FRONTIER_CODING_MODEL)


def routed_stream(message, index=0, *, provider='Anthropic', cost=0.000772, reasoning=False, prompt_tokens=100):
    frames = []
    for line in _stream(message, FRONTIER_CODING_MODEL, index).splitlines():
        if not line.startswith('data: ') or line == 'data: [DONE]':
            continue
        frame = json.loads(line[6:])
        frame['provider'] = provider
        if reasoning and not frames:
            frame['choices'][0]['delta']['reasoning_details'] = _DETAILS
        if 'usage' in frame:
            frame['usage'] = {'prompt_tokens': prompt_tokens, 'completion_tokens': 20,
                              'total_tokens': prompt_tokens + 20, 'cost': cost,
                              'prompt_tokens_details': {'cached_tokens': 10, 'cache_write_tokens': 10}}
        frames.append('data: ' + json.dumps(frame))
    return ('\n\n'.join([*frames, 'data: [DONE]']) + '\n\n').encode()


def test_discovery_application_model_guidance_is_independent_of_opencode_coding_model():
    model_prompts = []
    for model in ('deepseek-v4-pro', FRONTIER_CODING_MODEL):
        request = ImplementationRequest(parent='a' * 40, intervention='Implement the agreed capability.',
            acceptance=('Preserve the public application contract.',), model=f'rsi/{model}', coding_profile='native-v1', coding_request_limit=120,
            research_feedback=True, expanded_context=True, research_mode='architecture-discovery-v1',
            resources={'seconds': 40, 'substituted_calls': 0})
        prompt = _prompt(request)
        assert 'agentic AI application' in prompt and 'DeepSeek Flash' in prompt
        assert 'authorized interface' in prompt and 'README.md' in prompt
        assert 'agentic AI application' not in _prompt(request.model_copy(update={'research_mode': None}))
        model_prompts.append(prompt.replace('\n\n' + _EXPERIMENTAL_IMPLEMENTATION_MANDATE, '', 1))
    assert model_prompts[0] == model_prompts[1]


def test_opus_implements_before_measuring_and_retains_the_commitment_after_compaction():
    intervention = 'Add a schema-compatible transform that handles the synthetic input.'
    acceptance = ('Preserve the public result schema.', 'Measure the change in Graph F1.')
    request = ImplementationRequest(parent='a' * 40, intervention=intervention, acceptance=acceptance,
        model=f'rsi/{FRONTIER_CODING_MODEL}', coding_profile='native-v1', coding_request_limit=12,
        research_feedback=True, expanded_context=True, research_mode='architecture-discovery-v1',
        resources={'seconds': 40, 'substituted_calls': 0})

    prompt = _prompt(request)
    assert 'satisfy its deterministic requirements' in prompt
    assert 'true-positive preservation, and other measured outcomes as empirical predictions' in prompt
    assert 'Produce an executable candidate first, then use the authorized Development Eval Runner' in prompt
    assert 'A negative experimental result is legitimate.' in prompt
    assert 'send an RFI promptly' in prompt
    assert prompt.count(intervention) == 1
    assert all(prompt.count(criterion) == 1 for criterion in acceptance)

    messages = [{'role': 'system', 'content': 'Session instructions.'},
                {'role': 'user', 'content': 'Continue from the compacted summary.'}]
    restored = NativeCodingAuthority(request).prepare({'messages': messages})
    assert restored['messages'][0]['content'].endswith(prompt)
    assert restored['messages'][1:] == messages[1:]

    deepseek_request = request.model_copy(update={'model': 'rsi/deepseek-v4-pro'})
    assert 'A negative experimental result is legitimate.' not in _prompt(deepseek_request)


def test_frozen_route_overrides_candidate_provider_and_retains_signed_reasoning():
    messages = [{'role': 'system', 'content': [{'type': 'text', 'text': 'Public fixture.'}]},
                {'role': 'assistant', 'content': '', 'reasoning_details': _DETAILS},
                {'role': 'user', 'content': 'Continue.'}]
    body = route_packet(messages, provider={'only': ['other'], 'allow_fallbacks': True},
                        plugins=[{'id': 'web'}], reasoning={'effort': 'none'}, thinking={'type': 'disabled'})
    assert body['messages'] == messages
    assert body['provider'] == {'only': ['anthropic'], 'ignore': ['anthropic/fast'], 'allow_fallbacks': False,
                                'require_parameters': True, 'max_price': {'prompt': 4, 'completion': 20}}
    assert body['reasoning'] == {'effort': 'high'} and 'thinking' not in body
    assert body['max_tokens'] == _LIMITS.output_limit and _LIMITS.reserve_usd == Decimal('1.78176')
    assert body == route_packet(body['messages'], **{key: value for key, value in body.items()
                                                    if key not in ('messages', 'model')})
    assert all(plugin['enabled'] is False for plugin in body['plugins'])
    with pytest.raises(BudgetExceeded, match='text chat content'):
        route_packet([{'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'https://example.com'}}]}])


@pytest.mark.parametrize('failure', ['route', 'amount', 'truncated', 'midstream', 'missing_finish'])
def test_only_a_complete_receipt_for_the_frozen_route_can_release_exposure(failure):
    good = routed_stream({'content': 'Complete'})
    tokens, cost = routed_usage(good, _LIMITS, _LIMITS.output_limit)
    assert (tokens.input_tokens, tokens.output_tokens, tokens.cached_tokens) == (100, 20, 10)
    assert cost == Decimal('0.000772')
    payload = {
        'route': good.replace(b'Anthropic', b'Unexpected Route'),
        'amount': good.replace(b'0.000772', b'0.7'),
        'truncated': good.removesuffix(b'data: [DONE]\n\n'),
        'missing_finish': good.replace(b'"finish_reason": "stop"', b'"finish_reason": null'),
        'midstream': good.replace(b'data: [DONE]', b'data: {"error":{"message":"broken"}}\n\ndata: [DONE]'),
    }[failure]
    with pytest.raises(ValueError):
        routed_usage(payload, _LIMITS, _LIMITS.output_limit)


def _retained_opus_records():
    # IDs and unrelated gateway metadata were redacted from the synthetic live probe.
    capture = Path(__file__).with_name('fixtures') / 'openrouter-opus-usage-finish.sse'
    return [json.loads(line[6:]) for line in capture.read_text().splitlines() if line.startswith('data: {')]


def _encode_records(records):
    return (''.join(f'data: {json.dumps(row)}\n\n' for row in records) + 'data: [DONE]\n\n').encode()


def test_retained_opus_stream_with_terminal_marker_repeated_in_usage_frame():
    fixture = Path(__file__).with_name('fixtures') / 'openrouter-opus-usage-finish.sse'
    tokens, cost = routed_usage(fixture.read_bytes(), _LIMITS, _LIMITS.output_limit)
    assert (tokens.input_tokens, tokens.output_tokens, tokens.cached_tokens) == (9171, 56, 0)
    assert cost == Decimal('0.046971')


@pytest.mark.parametrize('fault', [
    'conflicting_finish', 'wrong_choice', 'marker_without_usage', 'third_marker', 'usage_not_last',
    'usage_with_delta', 'duplicate_usage', 'different_generation', 'bad_totals', 'malformed_tool',
    'missing_tool_identity', 'invalid_tool_arguments', 'missing_tool_calls', 'truncated',
])
def test_repeated_terminal_marker_does_not_relax_completion_or_receipt_validation(fault):
    records = _retained_opus_records()
    last = records[-1]
    last_choice = last['choices'][0]
    if fault == 'conflicting_finish':
        last_choice['finish_reason'] = 'stop'
    elif fault == 'wrong_choice':
        last_choice['index'] = 1
    elif fault == 'marker_without_usage':
        last.pop('usage')
    elif fault == 'third_marker':
        records.insert(-1, records[-2])
    elif fault == 'usage_not_last':
        records.append({**last, 'choices': [], 'usage': None})
    elif fault == 'usage_with_delta':
        last_choice['delta']['content'] = 'unexpected'
    elif fault == 'duplicate_usage':
        records[-2]['usage'] = last['usage']
    elif fault == 'different_generation':
        last['id'] = 'gen-unrelated'
    elif fault == 'bad_totals':
        last['usage']['total_tokens'] += 1
    elif fault == 'malformed_tool':
        records[0]['choices'][0]['delta']['tool_calls'][0]['function'] = []
    elif fault == 'missing_tool_identity':
        records[0]['choices'][0]['delta']['tool_calls'][0].pop('id')
    elif fault == 'invalid_tool_arguments':
        records[-3]['choices'][0]['delta']['tool_calls'][0]['function']['arguments'] = '['
    elif fault == 'missing_tool_calls':
        for row in records[:-2]:
            row['choices'][0]['delta'].pop('tool_calls')
    payload = _encode_records(records)
    if fault == 'truncated':
        payload = payload.removesuffix(b'data: [DONE]\n\n')
    with pytest.raises(ValueError):
        routed_usage(payload, _LIMITS, _LIMITS.output_limit)


def _call(name, **arguments):
    return {'name': name, 'arguments': arguments}


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned OpenCode Docker image')
def test_real_opencode_routes_signed_reasoning_parallel_tools_and_rfi(tmp_path):
    parent = _repository(tmp_path)
    request = ImplementationRequest(parent=parent, intervention='Change the tracked fixture marker.',
        model=f'rsi/{FRONTIER_CODING_MODEL}', acceptance=('Keep an auditable marker.',),
        allowed_paths=('tracked',), coding_profile='native-v1', coding_request_limit=8,
        expanded_context=True, research_feedback=True, resources={'seconds': 40, 'substituted_calls': 0})
    relay = _configuration(1234, 'rsi', FRONTIER_CODING_MODEL, 'native-v1', request)['provider']['rsi']
    assert relay['options']['headerTimeout'] is False and relay['options']['apiKey'] == 'no-credential'
    finding = ImplementationRfi(constraint='The replacement marker needs clarification.',
        evidence=[{'path': 'tracked', 'line': 1, 'observation': 'The marker is a single value.'}],
        why_clarification_is_needed='The owner-facing API requires an agreed value.', can_continue=False)
    actions = [
        {'tool_calls': [_call('read', filePath='/work/repo/tracked', limit=1),
                        _call('read', filePath='/work/repo/tracked', limit=2)]},
        {'content': json.dumps({'implementation_rfi': finding.model_dump(mode='json')})},
        {'tool_calls': [_call('edit', filePath='/work/repo/tracked', oldString='baseline', newString='updated')]},
        {'content': 'Changed the tracked marker.'},
    ]
    packets = []
    deadline = monotonic() + 40

    def substitute(body, _deadline):
        index = len(packets)
        packets.append(route_packet(body['messages'], tools=body.get('tools', [])))
        payload = routed_stream(actions[index], index, reasoning=index == 0)
        routed_usage(payload, _LIMITS, _LIMITS.output_limit)
        return f'fixture-{index}', payload

    def reply(observed):
        assert observed == finding
        return RfiDecision(disposition='clarify', response='Use the updated marker.', rationale='Same intervention.')

    with isolated(tmp_path, parent, resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])) as sandbox:
        result = run_opencode(sandbox, request, [], deadline, substitute, ask_research=reply)
        assert result.succeeded, result.commands
        assert sandbox.run('cat', 'tracked', deadline=deadline).output == 'updated'
    assert result.rfi is None and len(result.sessions) == 1 and len(packets) == 4
    assert sum(message['role'] == 'tool' for message in packets[1]['messages']) == 2
    assert any(message.get('reasoning_details') == _DETAILS for message in packets[1]['messages'])
    assert 'Use the updated marker.' in str(packets[2]['messages'])


def test_frontier_context_and_development_permission_are_scoped():
    request = ImplementationRequest(parent='a' * 40, intervention='Change the fixture marker.',
        model=f'rsi/{FRONTIER_CODING_MODEL}', acceptance=('Keep the marker valid.',),
        coding_profile='native-v1', coding_request_limit=8, expanded_context=True, research_feedback=True,
        resources={'seconds': 40, 'substituted_calls': 0})
    config = _configuration(1234, 'rsi', FRONTIER_CODING_MODEL, 'native-v1', request, development_available=True)
    limits = config['provider']['rsi']['models'][FRONTIER_CODING_MODEL]['limit']
    # OpenCode 1.19.6 session/overflow.ts subtracts compaction.reserved from a configured input limit.
    assert limits == {'input': 48_000, 'context': 60_288, 'output': 12_288}
    assert config['compaction']['reserved'] == 6_144
    assert limits['input'] - config['compaction']['reserved'] == 41_856
    assert config['permission']['bash'][_RUN_DEVELOPMENT_EVALUATION] == 'allow'
    assert config['permission']['bash']['*'] == 'deny'
    without_development = _configuration(1234, 'rsi', FRONTIER_CODING_MODEL, 'native-v1', request)
    assert _RUN_DEVELOPMENT_EVALUATION not in without_development['permission']['bash']
    deepseek = _configuration(1234, 'rsi', 'deepseek-v4-pro', 'native-v1', request)
    assert deepseek['provider']['rsi']['models']['deepseek-v4-pro']['limit']['input'] == 32_768


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned OpenCode Docker image')
def test_opus_can_edit_and_use_only_the_authorized_development_command(tmp_path):
    _repository(tmp_path)
    development = tmp_path / 'development'
    development.mkdir()
    (development / 'evaluate.py').write_text(
        "import os, urllib.request\n"
        "assert open('tracked').read().strip() == 'updated'\n"
        "request = urllib.request.Request(os.environ['PCG_RSI_DEVELOPMENT_URL'], b'{}', "
        "headers={'Content-Type': 'application/json'})\n"
        "print(urllib.request.urlopen(request).read().decode())\n"
    )
    (tmp_path / 'pyproject.toml').write_text(
        '[project]\nname = "rsi-test"\nversion = "0.1.0"\nrequires-python = ">=3.11"\ndependencies = []\n')
    (tmp_path / 'uv.lock').write_text(
        'version = 1\nrevision = 3\nrequires-python = ">=3.11"\n\n[[package]]\n'
        'name = "rsi-test"\nversion = "0.1.0"\nsource = { virtual = "." }\n')
    git(tmp_path, 'add', '--', 'development', 'pyproject.toml', 'uv.lock')
    git(tmp_path, 'commit', '-qm', 'Add sealed diagnostic fixture')
    parent = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    request = ImplementationRequest(parent=parent, intervention='Change the fixture marker.',
        model=f'rsi/{FRONTIER_CODING_MODEL}', acceptance=('Keep the marker valid.',), allowed_paths=('tracked',),
        coding_profile='native-v1', coding_request_limit=8, expanded_context=True, research_feedback=True,
        resources={'seconds': 40, 'substituted_calls': 0})
    actions = [
        {'tool_calls': [_call('read', filePath='/work/repo/tracked', limit=1)]},
        {'tool_calls': [_call('edit', filePath='/work/repo/tracked', oldString='baseline', newString='updated')]},
        {'tool_calls': [
            _call('bash', command=_RUN_DEVELOPMENT_EVALUATION, workdir='/work/repo', timeout=8000,
                  description='Run the sealed development diagnostic'),
            _call('bash', command='touch /tmp/unrelated-command', workdir='/work/repo', timeout=2000,
                  description='Try an unrelated command'),
        ]},
        {'content': 'Finished the fixture edit.'},
    ]
    packets = []
    development_calls = []

    def substitute(body, _deadline):
        index = len(packets)
        packets.append(body)
        # This packet would have crossed the previous 26,624-token compaction threshold.
        return f'fixture-{index}', routed_stream(actions[index], index, prompt_tokens=34_000 if index == 0 else 100)

    def develop(body, _deadline):
        development_calls.append(body)
        return 'fixture-development', b'{"status":"fixture diagnostic passed"}'

    deadline = monotonic() + 40
    with isolated(tmp_path, parent, resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])) as sandbox:
        result = run_opencode(sandbox, request, [], deadline, substitute, development=develop)
        assert sandbox.run('cat', 'tracked', deadline=deadline).output.strip() == 'updated'
        assert sandbox.run('test', '!', '-e', '/tmp/unrelated-command', deadline=deadline).exit_code == 0
    tools = [event['part'] for event in result.events if event['type'] == 'tool_use']
    assert any(part['tool'] == 'read' and part['state']['status'] == 'completed' for part in tools)
    bash = {part['state']['input']['command']: part['state'] for part in tools if part['tool'] == 'bash'}
    authorized = bash[_RUN_DEVELOPMENT_EVALUATION]
    unauthorized = bash['touch /tmp/unrelated-command']
    assert authorized['status'] == 'completed' and 'fixture diagnostic passed' in authorized['output'], authorized
    assert unauthorized['status'] == 'error'
    assert result.succeeded and len(packets) == 4
    assert development_calls == [{}]


def test_late_eof_keeps_the_inflight_openrouter_reservation(tmp_path, monkeypatch):
    from contextlib import nullcontext

    import httpx

    from private_client_graph.research.provider_funding import RollingFunds, WalletPolicy, funding_status
    from private_client_graph.rsi import deepseek_relay

    root = tmp_path / 'study'
    root.mkdir(mode=0o700)
    wallet = WalletPolicy(directory=tmp_path / 'wallet', openrouter_protected_usd=12, deepseek_protected_usd=12)
    funds = RollingFunds(wallet, root, openrouter='fixture-coding', deepseek='',
                         headroom=lambda *_: Decimal(100), check_dispatch=lambda: None)
    time = [1.0]
    sent, outcomes = [], []

    class Ledger:
        coding_profile = 'native-v1'
        expanded_context = True

        def __init__(self):
            self.root = root

        def serial_dispatch(self):
            return nullcontext()

        def reserve(self, phase, request):
            return 'fixture'

        def finish(self, phase, attempt, *, outcome, **_):
            outcomes.append(outcome)

        def stop(self, reason):
            self._stopped = True

    class LateEOF(httpx.SyncByteStream):
        def __iter__(self):
            yield routed_stream({'content': 'Complete body'})
            time[0] = 11.0

    def dispatch(request):
        assert request.url.host == 'openrouter.ai'
        assert request.headers['Authorization'] == 'Bearer fixture-coding'
        sent.append(request)
        return httpx.Response(200, stream=LateEOF())

    monkeypatch.setattr(deepseek_relay, 'monotonic', lambda: time[0])
    with httpx.Client(transport=httpx.MockTransport(dispatch)) as client:
        relay = deepseek_relay.ProviderRelay(client, 'fixture-coding', Ledger(), funds, coding_model=FRONTIER_CODING_MODEL)
        with pytest.raises(BudgetExceeded, match='Unable to reconcile'):
            relay.send('coding', {'model': FRONTIER_CODING_MODEL,
                                  'messages': [{'role': 'user', 'content': 'Public fixture'}]}, deadline=10.0)
    exposure = funding_status(wallet, root)['openrouter']
    assert len(sent) == 1 and outcomes == ['uncertain']
    assert not (root / 'receipts').exists()
    assert Decimal(exposure['outstanding_usd']) == _LIMITS.reserve_usd
    assert Decimal(exposure['verified_usd']) == 0
