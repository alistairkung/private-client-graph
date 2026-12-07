import pytest

from private_client_graph.research.artifacts import BudgetExceeded
from private_client_graph.rsi.contracts import ImplementationRequest
from private_client_graph.rsi.deepseek_relay import constrained_request


def test_only_fresh_collaborative_requests_get_the_larger_context_and_coding_limits():
    terms = dict(parent='a' * 40, intervention='Inspect and implement the agreed change.',
                 acceptance=('Run independent admission.',), coding_profile='native-v1',
                 research_feedback=True, coding_request_limit=600, resources={'seconds': 12_000})
    authorized = ImplementationRequest(**terms, expanded_context=True)
    assert authorized.coding_request_limit == 600
    assert authorized.resources.seconds == 12_000
    with pytest.raises(ValueError, match='expanded'):
        ImplementationRequest(**terms)

    packet = {'model': 'deepseek-v4-pro', 'messages': [{'role': 'user', 'content': 'x' * 100_000}]}
    with pytest.raises(BudgetExceeded, match='reserved envelope'):
        constrained_request('coding', packet, 'native-v1')
    assert constrained_request('coding', packet, 'native-v1', expanded_context=True)['max_tokens'] == 2_200


def test_opencode_pre_dispatch_overflow_recovers_without_spending_request(monkeypatch):
    import json
    from time import monotonic

    from private_client_graph.rsi import opencode

    request = ImplementationRequest(parent='a' * 40, intervention='Use the sealed milestone plan.',
        acceptance=('Keep the established contract.',), coding_profile='native-v1', research_feedback=True,
        expanded_context=True, coding_request_limit=4, resources={'seconds': 10, 'substituted_calls': 0})
    progress = opencode.NativeCodingAuthority(request)
    packets = iter([
        {'model': 'deepseek-v4-pro', 'messages': [{'role': 'user', 'content': 'x' * 192_000}]},
        {'model': 'deepseek-v4-pro', 'messages': [{'role': 'user', 'content': 'Summarize retained work.'}]},
    ])

    class LocalRelay:
        deadline = monotonic() + 5

        def line(self, *, max_bytes):
            return json.dumps(packet) if (packet := next(packets, None)) is not None else ''

    responses, dispatched, retained = [], [], []

    def complete(body, _deadline):
        dispatched.append(body)
        return 'substituted', b'completed summary'

    monkeypatch.setattr(opencode, '_send', lambda _stdin, _messages, status, body: responses.append((status, body)))
    opencode._serve(None, LocalRelay(), 'deepseek-v4-pro', [], 4, retained, complete, None, progress)
    assert [status for status, _ in responses] == [413, 200]
    assert json.loads(responses[0][1])['error']['code'] == 'context_length_exceeded'
    assert len(dispatched) == 1 and progress.remaining == 3
    assert 'Use the sealed milestone plan.' in str(dispatched[0]['messages'])
    assert 'attempt' not in retained[0] and retained[0]['context_overflow']


def test_opus_serialized_overflow_stays_active_until_a_working_packet(monkeypatch):
    import json
    from time import monotonic

    from private_client_graph.rsi import opencode
    from private_client_graph.rsi.contracts import FRONTIER_CODING_MODEL

    request = ImplementationRequest(parent='a' * 40, intervention='Use the sealed plan.',
        model=f'rsi/{FRONTIER_CODING_MODEL}', acceptance=('Keep the contract.',), coding_profile='native-v1',
        research_feedback=True, expanded_context=True, coding_request_limit=4, resources={'seconds': 10, 'substituted_calls': 0})
    progress = opencode.NativeCodingAuthority(request)
    oversized = {'model': FRONTIER_CODING_MODEL, 'messages': [{'role': 'user', 'content': 'x' * 192_000}]}
    compaction = {'model': FRONTIER_CODING_MODEL, 'messages': [{'role': 'user', 'content': 'Summarize.'}]}
    packets = iter([oversized, compaction, oversized, compaction])

    class LocalRelay:
        deadline = monotonic() + 5

        def line(self, *, max_bytes):
            return json.dumps(packet) if (packet := next(packets, None)) is not None else ''

    responses, dispatched, retained = [], [], []

    def complete(body, _deadline):
        dispatched.append(body)
        return 'substituted', b'completed summary'

    monkeypatch.setattr(opencode, '_send', lambda _stdin, _messages, status, body: responses.append((status, body)))
    opencode._serve(None, LocalRelay(), FRONTIER_CODING_MODEL, [], 4, retained, complete, None, progress)
    assert [status for status, _ in responses] == [413, 200, 400]
    assert json.loads(responses[-1][1])['error']['code'] == 'serialized_request_too_large'
    assert 'read only the file ranges' in dispatched[0]['messages'][0]['content']
    assert [row.get('byte_recovery', False) for row in retained] == [False, True, True]
    assert 'attempt' not in retained[0] and 'attempt' not in retained[-1]
    assert len(dispatched) == 1 and progress.remaining == 3


def test_verified_coding_cost_keeps_headroom_for_retained_next_round():
    from decimal import Decimal

    from private_client_graph.research.coordinator.rsi_implementation import _receipt_charge
    from private_client_graph.research.provider import TokenUsage

    # Totals from the two retained Deep Agents attempts' 300 hash-bound receipts.
    usage = TokenUsage(input_tokens=1_934_076, output_tokens=272_022, cached_tokens=203_904)
    # Split the aggregate evenly to evaluate within the per-request envelope.
    amount = sum(_receipt_charge(TokenUsage(
        input_tokens=usage.input_tokens // 300 + (index < usage.input_tokens % 300),
        output_tokens=usage.output_tokens // 300 + (index < usage.output_tokens % 300),
        cached_tokens=usage.cached_tokens // 300 + (index < usage.cached_tokens % 300),
    )) for index in range(300))
    remaining = Decimal(75) - Decimal('0.995813120') - amount
    assert amount == Decimal('3.370005936')
    assert remaining == Decimal('70.634180944')
    assert remaining > Decimal('46.58116608')
    assert _receipt_charge(None) > _receipt_charge(TokenUsage(input_tokens=100, output_tokens=20))


def test_sdk_offloaded_history_returns_a_bounded_page_with_continuation(tmp_path):
    pytest.importorskip('deepagents')
    from private_client_graph.rsi.sdk_coding import _HistoryBackend

    (tmp_path / 'history.txt').write_text(''.join(f'{index:04d} ' + 'x' * 305 + '\n' for index in range(200)))
    backend = _HistoryBackend(tmp_path, virtual_mode=True)
    page = backend.read('/history.txt', limit=1_200)
    assert len(page.file_data['content'].encode()) <= 10_000
    assert 0 < page.next_offset < 200
    next_page = backend.read('/history.txt', offset=page.next_offset, limit=1_200)
    assert next_page.start_line == page.end_line + 1
    assert next_page.file_data['content'].startswith(f'{page.next_offset:04d}')
