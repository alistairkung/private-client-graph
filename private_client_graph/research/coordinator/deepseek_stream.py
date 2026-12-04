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


class DeepSeekStreamError(ValueError):
    """An incomplete or inconsistent response cannot authorize a research action."""


def read_completion(response: httpx.Response, *, route: ModelRoute, deadline: float) -> dict:
    media_type = response.headers.get('content-type', '').split(';', 1)[0].strip().lower()
    if media_type != 'text/event-stream':
        raise DeepSeekStreamError('DeepSeek reasoning expected an event-stream response')
    completion = _Completion()
    for data in _events(response, deadline):
        if data == b'[DONE]':
            return completion.completed()
        frame, error = _parse_content(data, unique_keys=True)
        if error or frame.get('error') is not None:
            raise DeepSeekStreamError('DeepSeek returned an invalid or failed stream event')
        model = frame.get('model')
        if isinstance(model, str) and model != route.model:
            raise RouteObservationError('DeepSeek returned a different model from the committed route',
                                        ProviderResponse(output={}, model=model, provider=route.provider))
        completion.add(frame)
    raise DeepSeekStreamError('DeepSeek stream ended before its terminal event')


def _events(response: httpx.Response, deadline: float) -> Iterator[bytes]:
    pending = bytearray()
    data: list[bytes] = []
    size = 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > _MAX_STREAM_BYTES or monotonic() >= deadline:
            raise DeepSeekStreamError('DeepSeek stream exceeded its response envelope')
        pending.extend(chunk)
        start = 0
        while (end := pending.find(b'\n', start)) != -1:
            line = bytes(pending[start:end]).removesuffix(b'\r')
            start = end + 1
            if not line:
                if data:
                    yield b'\n'.join(data)
                    data.clear()
            elif line.startswith(b'data:'):
                data.append(line[5:].removeprefix(b' '))
            elif not line.startswith(b':'):
                raise DeepSeekStreamError('Unexpected field in the DeepSeek data-only stream')
        del pending[:start]


@dataclass
class _Completion:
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

    def _add_choice(self, choice: object) -> None:
        if (self.finish is not None or not isinstance(choice, dict)
                or type(choice.get('index')) is not int or choice['index'] != 0):
            raise DeepSeekStreamError('DeepSeek sent an unexpected assistant choice')
        delta = choice.get('delta')
        if not isinstance(delta, dict) or delta.get('role') not in (None, 'assistant'):
            raise DeepSeekStreamError('DeepSeek returned a malformed assistant delta')
        _append_text(self.reasoning, delta.get('reasoning_content'))
        _append_text(self.content, delta.get('content'))
        fragments = delta.get('tool_calls')
        if fragments is not None:
            if not isinstance(fragments, list):
                raise DeepSeekStreamError('DeepSeek returned malformed tool deltas')
            for fragment in fragments:
                self._add_tool(fragment)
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
