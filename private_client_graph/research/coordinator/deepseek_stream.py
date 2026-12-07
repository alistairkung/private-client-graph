"""Reconstruct one metered DeepSeek Chat Completions response from SSE deltas."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from time import monotonic

import httpx

from private_client_graph.research.benchmark_v5.providers import (
    ModelRoute, ProviderResponse, RouteObservationError, _parse_content,
)


# Includes SSE framing overhead for up to 32,768 completion tokens.
_MAX_STREAM_BYTES = 24 * 1024 * 1024


@dataclass
class StreamTiming:
    """Content-free measurements relative to the start of the provider request."""

    started_at: float = 0.0
    milestones_ms: dict[str, int] = field(default_factory=dict)
    http_status: int | None = None
    body_chunks: int = 0
    body_bytes: int = 0
    outcome: str = 'unfinished'

    def mark(self, event: str) -> None:
        if event not in self.milestones_ms:
            self.milestones_ms[event] = self._elapsed_ms(monotonic())

    def observe_body(self, length: int, at: float) -> None:
        elapsed = self._elapsed_ms(at)
        self.milestones_ms.setdefault('first_body_bytes', elapsed)
        self.milestones_ms['last_body_bytes'] = elapsed
        self.body_chunks += 1
        self.body_bytes += length

    def _elapsed_ms(self, at: float) -> int:
        return round((at - self.started_at) * 1000)

    def record(self) -> dict:
        return {'version': 1, 'outcome': self.outcome, 'http_status': self.http_status,
                'milestones_ms': self.milestones_ms, 'body_chunks': self.body_chunks, 'body_bytes': self.body_bytes}


class DeepSeekStreamError(ValueError):
    """An incomplete or inconsistent response cannot authorize a research action."""

    def __init__(self, message: str, *, kind: str = 'stream_protocol'):
        super().__init__(message)
        self.kind = kind


def read_completion(response: httpx.Response, *, route: ModelRoute, deadline: float, timing: StreamTiming) -> dict:
    reader = StreamCompletion(response, route, deadline, timing)
    for chunk in response.iter_bytes():
        if (result := reader.feed(chunk)) is not None:
            return result
    raise DeepSeekStreamError('DeepSeek stream ended before its terminal event', kind='stream_ended')


async def read_completion_async(response: httpx.Response, *, route: ModelRoute, deadline: float,
                                timing: StreamTiming) -> dict:
    reader = StreamCompletion(response, route, deadline, timing)
    async for chunk in response.aiter_bytes():
        if (result := reader.feed(chunk)) is not None:
            return result
    raise DeepSeekStreamError('DeepSeek stream ended before its terminal event', kind='stream_ended')


class StreamCompletion:
    def __init__(self, response: httpx.Response, route: ModelRoute, deadline: float, timing: StreamTiming):
        media_type = response.headers.get('content-type', '').split(';', 1)[0].strip().lower()
        if media_type != 'text/event-stream':
            raise DeepSeekStreamError('DeepSeek reasoning expected an event-stream response')
        self.completion = _Completion(timing)
        self.timing = timing
        self.route = route
        self.deadline = deadline
        self.pending = bytearray()
        self.data: list[bytes] = []

    def feed(self, chunk: bytes) -> dict | None:
        at = monotonic()
        if chunk:
            self.timing.observe_body(len(chunk), at)
        if at >= self.deadline:
            raise DeepSeekStreamError('DeepSeek response reached its absolute deadline', kind='stream_deadline')
        if self.timing.body_bytes > _MAX_STREAM_BYTES:
            raise DeepSeekStreamError('DeepSeek stream exceeded its response envelope', kind='stream_byte_limit')
        for data in self._events(chunk):
            self.timing.mark('first_sse_event')
            if data == b'[DONE]':
                self.timing.mark('stream_done')
                return self.completion.completed()
            frame, error = _parse_content(data, unique_keys=True)
            if error or frame.get('error') is not None:
                raise DeepSeekStreamError('DeepSeek returned an invalid or failed stream event')
            model = frame.get('model')
            if isinstance(model, str) and model != self.route.model:
                raise RouteObservationError('DeepSeek returned a different model from the committed route',
                                            ProviderResponse(output={}, model=model, provider=self.route.provider))
            self.completion.add(frame)
        return None

    def _events(self, chunk: bytes) -> Iterator[bytes]:
        self.pending.extend(chunk)
        start = 0
        while (end := self.pending.find(b'\n', start)) != -1:
            line = bytes(self.pending[start:end]).removesuffix(b'\r')
            start = end + 1
            if not line:
                if self.data:
                    yield b'\n'.join(self.data)
                    self.data.clear()
            elif line.startswith(b'data:'):
                self.data.append(line[5:].removeprefix(b' '))
            elif not line.startswith(b':'):
                raise DeepSeekStreamError('Unexpected field in the DeepSeek data-only stream')
        del self.pending[:start]


@dataclass
class _Completion:
    timing: StreamTiming
    identity: str | None = None
    model: str | None = None
    finish: str | None = None
    usage: dict | None = None
    reasoning: list[str] = field(default_factory=list)
    content: list[str] = field(default_factory=list)
    calls: dict[int, '_ToolCall'] = field(default_factory=dict)

    def add(self, frame: dict) -> None:
        if self.usage is not None:
            raise DeepSeekStreamError('DeepSeek sent a data event after final usage')
        if frame.get('id') is None or frame.get('model') is None:
            raise DeepSeekStreamError('DeepSeek stream event lacks its completion or model identity')
        self.identity = _same_value(self.identity, frame['id'])
        self.model = _same_value(self.model, frame['model'])
        choices = frame.get('choices')
        if not isinstance(choices, list) or len(choices) > 1:
            raise DeepSeekStreamError('DeepSeek must stream one assistant choice')
        if choices:
            self._add_choice(choices[0])
        if frame.get('usage') is not None:
            if self.finish is None:
                raise DeepSeekStreamError('DeepSeek supplied usage before the choice finished')
            self.usage = _meter(frame['usage'])
            self.timing.mark('terminal_usage')

    def _add_choice(self, choice: object) -> None:
        if (self.finish is not None or not isinstance(choice, dict)
                or type(choice.get('index')) is not int or choice['index'] != 0):
            raise DeepSeekStreamError('DeepSeek sent an unexpected assistant choice')
        delta = choice.get('delta')
        if not isinstance(delta, dict) or delta.get('role') not in (None, 'assistant'):
            raise DeepSeekStreamError('DeepSeek returned a malformed assistant delta')
        _append_text(self.reasoning, delta.get('reasoning_content'))
        if delta.get('reasoning_content'):
            self.timing.mark('first_reasoning_delta')
        _append_text(self.content, delta.get('content'))
        if delta.get('content'):
            self.timing.mark('first_content_delta')
        fragments = delta.get('tool_calls')
        if fragments is not None:
            if not isinstance(fragments, list):
                raise DeepSeekStreamError('DeepSeek returned malformed tool deltas')
            for fragment in fragments:
                self._add_tool(fragment)
                self.timing.mark('first_tool_delta')
        if choice.get('finish_reason') is not None:
            self.finish = _same_value(None, choice['finish_reason'])

    def _add_tool(self, fragment: object) -> None:
        if (not isinstance(fragment, dict) or type(fragment.get('index')) is not int
                or not 0 <= fragment['index'] <= len(self.calls)):
            raise DeepSeekStreamError('DeepSeek returned an invalid tool index')
        index = fragment['index']
        if index not in self.calls:
            self.calls[index] = _ToolCall()
        self.calls[index].add(fragment)

    def completed(self) -> dict:
        if not self.identity or not self.model or not self.finish or self.usage is None:
            raise DeepSeekStreamError('DeepSeek stream lacks a finished choice and verifiable final usage')
        reported_reasoning = (self.usage.get('completion_tokens_details') or {}).get('reasoning_tokens')
        if reported_reasoning and not any(self.reasoning):
            raise DeepSeekStreamError('DeepSeek reported reasoning usage without its reasoning text')
        tool_calls = [self.calls[index].completed() for index in range(len(self.calls))]
        if self.finish == 'tool_calls' and not tool_calls:
            raise DeepSeekStreamError('DeepSeek finished a tool choice without a tool call')
        if self.finish == 'stop' and tool_calls:
            raise DeepSeekStreamError('DeepSeek returned a tool call without its tool finish reason')
        return {'id': self.identity, 'model': self.model, 'usage': self.usage, 'finish_reason': self.finish,
                'content': ''.join(self.content) if self.content else None,
                'reasoning_content': ''.join(self.reasoning) if self.reasoning else None,
                'tool_calls': tool_calls or None}


@dataclass
class _ToolCall:
    identity: str | None = None
    kind: str | None = None
    name: str | None = None
    arguments: list[str] = field(default_factory=list)

    def add(self, fragment: dict) -> None:
        self.identity = _same_value(self.identity, fragment.get('id'))
        self.kind = _same_value(self.kind, fragment.get('type'))
        function = fragment.get('function')
        if not isinstance(function, dict):
            raise DeepSeekStreamError('DeepSeek returned a malformed function delta')
        self.name = _same_value(self.name, function.get('name'))
        _append_text(self.arguments, function.get('arguments'))

    def completed(self) -> dict:
        if not self.identity or not self.name or self.kind != 'function' or not self.arguments:
            raise DeepSeekStreamError('DeepSeek stream contains an incomplete tool call')
        return {'id': self.identity, 'type': self.kind,
                'function': {'name': self.name, 'arguments': ''.join(self.arguments)}}


def _same_value(current: str | None, incoming: object) -> str | None:
    if incoming is None:
        return current
    if not isinstance(incoming, str) or not incoming.strip() or (current is not None and incoming != current):
        raise DeepSeekStreamError('DeepSeek stream changed or malformed an identity or terminal field')
    return incoming


def _append_text(parts: list[str], fragment: object) -> None:
    if fragment is not None:
        if not isinstance(fragment, str):
            raise DeepSeekStreamError('DeepSeek stream contains a non-text delta')
        parts.append(fragment)


def _meter(usage: object) -> dict:
    if not isinstance(usage, dict) or any(type(usage.get(key)) is not int or usage[key] < 0
                                         for key in ('prompt_tokens', 'completion_tokens')):
        raise DeepSeekStreamError('DeepSeek stream lacks prompt and completion usage')
    if ('total_tokens' in usage and (type(usage['total_tokens']) is not int
            or usage['total_tokens'] != usage['prompt_tokens'] + usage['completion_tokens'])):
        raise DeepSeekStreamError('DeepSeek stream usage totals do not reconcile')
    details = usage.get('completion_tokens_details')
    if details is not None and not isinstance(details, dict):
        raise DeepSeekStreamError('DeepSeek stream contains malformed completion usage')
    optional = (usage.get('prompt_cache_hit_tokens'), usage.get('prompt_cache_miss_tokens'),
                (details or {}).get('reasoning_tokens'))
    if any(value is not None and (type(value) is not int or value < 0) for value in optional):
        raise DeepSeekStreamError('DeepSeek stream contains malformed token usage')
    return usage
