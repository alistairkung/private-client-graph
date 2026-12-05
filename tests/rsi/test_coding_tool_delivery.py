"""Provider-free checks for the coding delivery boundary and phase allowance."""

import json

import pytest

from private_client_graph.research.artifacts import BudgetExceeded
from private_client_graph.rsi.coding_progress import EnforcedCodingProgress
from private_client_graph.rsi.opencode_delivery import enforce_tools


def _tool(name):
    return {'type': 'function', 'function': {'name': name}}


def _payload(deltas):
    frames = [{'id': 'fixture', 'model': 'deepseek-v4-pro', 'choices': [{'index': 0, 'delta': delta}]}
              for delta in deltas]
    frames.append({'id': 'fixture', 'model': 'deepseek-v4-pro', 'choices': [],
                   'usage': {'prompt_tokens': 123, 'completion_tokens': 27}})
    return b''.join(b'data: ' + json.dumps(frame).encode() + b'\r\n\r\n' for frame in frames) + b'data: [DONE]\r\n\r\n'


def test_execution_gate_checks_fragmented_calls_before_delivering_any_action():
    original = _payload([
        {'tool_calls': [{'index': 0, 'id': 'fixture-call', 'type': 'function', 'function': {'name': 'ba'}}]},
        {'tool_calls': [{'index': 0, 'function': {'name': 'sh', 'arguments': '{"command":"unoffered"}'}}]},
    ])
    assert enforce_tools(original, [_tool('bash')], 'verify') == (original, False)
    delivery, blocked = enforce_tools(original, [_tool('edit')], 'edit')
    assert blocked and b'"name": "invalid"' in delivery
    assert b'unoffered' not in delivery and b'"prompt_tokens": 123' in delivery
    closure, blocked = enforce_tools(original, [], 'close')
    assert blocked and b'tool_calls' not in closure
    with pytest.raises(ValueError, match='Unexpected coding completion'):
        enforce_tools(original + original, [_tool('bash')], 'verify')


def test_coding_discovery_and_compaction_preserve_protected_request_slots():
    contract = 'Keep this independent implementation objective.'
    progress = EnforcedCodingProgress(contract, 8)
    packet = {'messages': [{'role': 'system', 'content': 'Pinned OpenCode'}], 'tools': [
        _tool('read'), _tool('edit'), _tool('bash'),
    ]}
    for remaining in (7, 6, 5):
        _, step = progress.prepare(packet, None)
        assert step['phase'] == 'explore' and step['requests_remaining_after'] == remaining
    compacted, step = progress.prepare({**packet, 'tools': []}, None)
    assert step['phase'] == 'compact' and contract in compacted['messages'][0]['content']
    _, notice = progress.prepare({**packet, 'tools': []}, None)
    assert notice['phase'] == 'local_compact' and notice['requests_remaining_after'] == 4
    with pytest.raises(BudgetExceeded, match='could not continue after protected local compaction'):
        progress.prepare({**packet, 'tools': []}, None)
    assert progress.prepare(packet, None)[1]['phase'] == 'edit'


def test_successful_change_reserves_verification_then_allows_a_correction():
    progress = EnforcedCodingProgress('Implement one focused edit.', 6)
    packet = {'messages': [{'role': 'system', 'content': 'Pinned OpenCode'}], 'tools': [
        _tool('read'), _tool('edit'), _tool('bash'),
    ]}
    assert progress.prepare(packet, None)[1]['phase'] == 'explore'
    revised, step = progress.prepare(packet, 'a' * 64)
    assert step['phase'] == 'verify'
    assert [tool['function']['name'] for tool in revised['tools']] == ['read', 'bash']
    revised, step = progress.prepare(packet, 'a' * 64)
    assert step['phase'] == 'correct'
    assert 'edit' in [tool['function']['name'] for tool in revised['tools']]
    assert progress.prepare(packet, 'b' * 64)[1]['phase'] == 'verify'
