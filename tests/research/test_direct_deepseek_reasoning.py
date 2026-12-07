import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from types import SimpleNamespace

import httpx

import pytest

from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse, RouteObservationError
from private_client_graph.research.benchmark_v5.storage import put_record
from private_client_graph.research.coordinator.agent import _decode, _definition
from private_client_graph.research.coordinator.authority import reasoning_charge
from private_client_graph.research.coordinator.deepseek_reasoning import (
    DIRECT_PROVIDER, DIRECT_ROUTE, DeepSeekReasoning, with_previous_tool,
)
from private_client_graph.research.coordinator.deepseek_stream import DeepSeekStreamError, StreamTiming


def test_direct_reasoning_release_requires_evidenced_cache_hits_and_complete_usage():
    result = ProviderResponse(output={}, generation_id='completed', provider=DIRECT_PROVIDER, model=DIRECT_ROUTE.model,
                              prompt_tokens=1000, completion_tokens=100, reasoning_tokens=90,
                              cached_prompt_tokens=700, uncached_prompt_tokens=300)
    assert reasoning_charge(DIRECT_ROUTE, result).usd == Decimal('0.0008228')
    unverified_cache = result.model_copy(update={'uncached_prompt_tokens': 301})
    assert reasoning_charge(DIRECT_ROUTE, unverified_cache).usd == Decimal('0.001716')
    missing_meter = result.model_copy(update={'completion_tokens': None})
    assert reasoning_charge(DIRECT_ROUTE, missing_meter).usd == DIRECT_ROUTE.reservation


@pytest.mark.parametrize('update', [{'model': 'deepseek-flash'}, {'reasoning_tokens': 101},
                                    {'prompt_tokens': 131073}, {'completion_tokens': 32769}])
def test_reject_direct_reasoning_route_or_usage_outside_grant(update):
    response = ProviderResponse(output={}, generation_id='completed', provider=DIRECT_PROVIDER,
                                model=DIRECT_ROUTE.model, prompt_tokens=1000, completion_tokens=100)
    with pytest.raises(RouteObservationError):
        reasoning_charge(DIRECT_ROUTE, response.model_copy(update=update))


def test_new_conversation_when_complete_history_exceeds_the_bound(tmp_path):
    prior = tmp_path / '000000'
    current = tmp_path / '000001'
    packet = Packet(stage='coordinate', prompt='Select an approved tool.', route=DIRECT_ROUTE,
                    payload={'last_tool_result': 'Prepared observation'}, output_schema={})
    reply = ProviderResponse(output={}, reasoning_content='a' * DIRECT_ROUTE.input_limit, tool_calls=[
        {'id': 'completed-call', 'type': 'function',
         'function': {'name': 'inspect_document', 'arguments': '{}'}},
    ])
    put_record(prior / 'request.json', packet.model_dump(mode='json'))
    put_record(prior / 'response.json', reply.model_dump(mode='json'))
    previous = {'status': 'accepted', 'tool': 'inspect_document'}
    assert with_previous_tool(packet, current, previous) == packet


class _NetworkFragments(httpx.SyncByteStream):
    def __init__(self, wire):
        self.wire = wire

    def __iter__(self):
        for offset in range(0, len(self.wire), 7):
            yield self.wire[offset:offset + 7]


def _native_events():
    envelope = {'id': 'generation', 'model': DIRECT_ROUTE.model}

    def delta(fragment, finish=None):
        return _event({**envelope, 'choices': [{'index': 0, 'delta': fragment, 'finish_reason': finish}]})

    chunks = [
        b': keep-alive\r\n\r\n',
        delta({'role': 'assistant', 'reasoning_content': 'Zoë '}),
        delta({'reasoning_content': '→ continuity', 'content': 'a', 'tool_calls': [
            {'index': 0, 'id': 'tool-1', 'type': 'function',
             'function': {'name': 'inspect_notebook', 'arguments': '{"tu'}},
        ]}),
        delta({'content': 'b', 'tool_calls': [{'index': 0, 'function': {'arguments': 'rn":0}'}}]}, 'tool_calls'),
        _event({**envelope, 'choices': [], 'usage': {'prompt_tokens': 100, 'completion_tokens': 20,
                'completion_tokens_details': {'reasoning_tokens': 15}, 'total_tokens': 120}}),
        b'data: [DONE]\n\n',
    ]
    return chunks


def _event(value):
    return f'data: {json.dumps(value, ensure_ascii=False)}\r\n\r\n'.encode()


def _reason_from_wire(wire):
    packet = Packet(stage='coordinate', prompt='Choose the typed action.', route=DIRECT_ROUTE,
                    payload={}, tools=(_definition('inspect_notebook'),), output_schema={})

    def respond(request):
        body = json.loads(request.content)
        assert body['stream'] is True
        assert body['stream_options'] == {'include_usage': True}
        return httpx.Response(200, headers={'content-type': 'text/event-stream; charset=utf-8'},
                              stream=_NetworkFragments(wire))

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        return DeepSeekReasoning(http, 'provider-free')(packet)


def test_stream_reconstructs_exact_reasoning_assistant_text_and_native_call():
    observed = _reason_from_wire(b''.join(_native_events()))
    assert observed.reasoning_content == 'Zoë → continuity'
    assert observed.raw_content == 'ab'
    assert observed.finish_reason == 'tool_calls'
    assert observed.tool_calls == [{'id': 'tool-1', 'type': 'function',
                                   'function': {'name': 'inspect_notebook', 'arguments': '{"turn":0}'}}]
    name, action = _decode(observed, ('inspect_notebook',))
    assert name == 'inspect_notebook' and action.model_dump() == {'turn': 0}
    assert observed.reasoning_tokens == 15
    assert reasoning_charge(DIRECT_ROUTE, observed).usd == Decimal('0.0002112')


@pytest.mark.parametrize(('mutate', 'error'), [
    (lambda events: events[:-1], 'before its terminal event'),
    (lambda events: events[:-2] + events[-1:], 'verifiable final usage'),
    (lambda events: [*events[:2], b'data: [{"choices":[]}]\n\n', *events[3:]], 'invalid or failed'),
    (lambda events: events[:3] + [events[3].replace(b'"index": 0', b'"index": 7')] + events[4:], 'unexpected assistant'),
    (lambda events: [*events[:-2], events[-2].replace(b'120', b'121'), events[-1]], 'totals do not reconcile'),
    (lambda events: events[:-1] + [events[-2], events[-1]], 'after final usage'),
    (lambda events: [*events[:-2], events[-2].replace(b'"generation"', b'"other"'), events[-1]],
     'changed or malformed an identity'),
    (lambda events: [*events[:-2], events[-2].replace(b'"generation"', b'null'), events[-1]], 'lacks its completion'),
    (lambda events: [*events[:2], events[2].replace(b'"tool-1"', b'""'), *events[3:]], 'malformed an identity'),
    (lambda events: [*events[:3], events[3].replace(b'"finish_reason": "tool_calls"', b'"finish_reason": "stop"'),
                     *events[4:]], 'without its tool finish reason'),
])
def test_stream_refuses_incomplete_or_inconsistent_provider_transcripts(mutate, error):
    with pytest.raises(DeepSeekStreamError, match=error):
        _reason_from_wire(b''.join(mutate(_native_events())))


def test_metered_provider_abort_cannot_authorize_an_action():
    events = _native_events()
    events[3] = events[3].replace(b'"finish_reason": "tool_calls"', b'"finish_reason": "aborted"')
    observed = _reason_from_wire(b''.join(events))
    assert observed.finish_reason == 'aborted'
    assert reasoning_charge(DIRECT_ROUTE, observed).usd == Decimal('0.0002112')
    with pytest.raises(ValueError, match='complete native tool call'):
        _decode(observed, ('inspect_notebook',))



def test_final_event_can_carry_finish_and_meter_together():
    events = _native_events()
    events[3] = events[3].replace(b'"finish_reason": "tool_calls"', b'"finish_reason": null')
    usage = json.loads(events[4].split(b'data: ', 1)[1])['usage']
    finish = {'id': 'generation', 'model': DIRECT_ROUTE.model,
              'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls'}], 'usage': usage}
    events[4] = _event(finish)
    name, action = _decode(_reason_from_wire(b''.join(events)), ('inspect_notebook',))
    assert name == 'inspect_notebook' and action.model_dump() == {'turn': 0}


def test_positive_reasoning_in_meter_requires_reasoning_text_for_continuation():
    events = _native_events()
    for index in (1, 2):
        frame = json.loads(events[index].split(b'data: ', 1)[1])
        del frame['choices'][0]['delta']['reasoning_content']
        events[index] = _event(frame)
    with pytest.raises(DeepSeekStreamError, match='without its reasoning text'):
        _reason_from_wire(b''.join(events))


def test_extended_stream_accepts_active_reasoning_after_four_minutes(monkeypatch):
    from private_client_graph.research.coordinator import deepseek_reasoning, deepseek_stream

    elapsed = [1000.0]
    monkeypatch.setattr(deepseek_reasoning, 'monotonic', lambda: elapsed[0])
    monkeypatch.setattr(deepseek_stream, 'monotonic', lambda: elapsed[0])

    class SlowActiveStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for index, chunk in enumerate(_native_events()):
                if index == 2:
                    elapsed[0] += 600
                yield chunk

    def respond(request):
        body = json.loads(request.content)
        assert request.extensions['timeout']['read'] == 1800
        assert body['reasoning_effort'] == 'low'
        assert body['max_tokens'] == 32768
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=SlowActiveStream())

    monkeypatch.setattr(httpx, 'AsyncHTTPTransport', lambda **_: httpx.MockTransport(respond))
    route = DIRECT_ROUTE.model_copy(update={'timeout_seconds': 1800})
    packet = Packet(stage='coordinate', prompt='Choose the typed action.', route=route,
                    payload={}, tools=(_definition('inspect_notebook'),), output_schema={}, reasoning_effort='low')
    timing = StreamTiming()
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail('Unexpected legacy transport'))) as http:
        response = DeepSeekReasoning(http, 'provider-free')(packet, timing=timing)
    assert response.finish_reason == 'tool_calls'
    assert timing.outcome == 'completed'
    assert timing.milestones_ms['first_tool_delta'] == 600_000
    assert timing.milestones_ms['terminal_usage'] == 600_000


def test_extended_stream_absolute_deadline_cancels_a_blocked_read(monkeypatch):
    class StalledStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b': keep-alive\n\n'
            await asyncio.Event().wait()

    def respond(_):
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=StalledStream())

    original_timeout = asyncio.timeout

    def accelerated_timeout(seconds):
        assert 1700 < seconds <= 1800
        return original_timeout(0.02)

    monkeypatch.setattr(asyncio, 'timeout', accelerated_timeout)
    monkeypatch.setattr(httpx, 'AsyncHTTPTransport', lambda **_: httpx.MockTransport(respond))
    route = DIRECT_ROUTE.model_copy(update={'timeout_seconds': 1800})
    packet = Packet(stage='coordinate', prompt='Choose the typed action.', route=route, payload={}, output_schema={})
    timing = StreamTiming()
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail('Unexpected legacy transport'))) as http:
        with pytest.raises(DeepSeekStreamError, match='absolute deadline'):
            DeepSeekReasoning(http, 'provider-free')(packet, timing=timing)
    assert timing.outcome == 'stream_deadline'
    assert 'terminal_usage' not in timing.milestones_ms


def test_insufficient_extended_dispatch_window_leaves_no_new_native_request(tmp_path):
    from private_client_graph.research.coordinator.agent import _reason
    from private_client_graph.research.coordinator.authority import Budget, CapacityError

    route = DIRECT_ROUTE.model_copy(update={'timeout_seconds': 1800})
    packet = Packet(stage='coordinate', prompt='Choose the typed action.', route=route, payload={}, output_schema={})
    study = SimpleNamespace(check_dispatch=lambda: None, deadline=datetime.now(timezone.utc) + timedelta(seconds=600))
    turn = tmp_path / '000000'
    with pytest.raises(CapacityError, match='deadline cannot cover'):
        _reason(study, turn, packet, lambda _: pytest.fail('Unexpected paid dispatch'), Budget())
    assert not turn.exists()
