"""Provider transport kept in the trusted process behind the live ledger."""
from contextlib import AbstractContextManager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic
from typing import Literal, Protocol

import httpx

from private_client_graph.research.artifacts import BudgetExceeded, write_json_once
from private_client_graph.research.provider import TokenUsage
from private_client_graph.research.provider_funding import RollingFunds
from private_client_graph.research.retained_inputs import value_digest

from .contracts import CodingProfile
from .live_authority import Allowance, Phase, allowance

URL = 'https://api.deepseek.com/chat/completions'
_FRAMING = 4096
_MAX_RESPONSE = 2 * 1024 * 1024
_KEYS = {'messages', 'tools', 'tool_choice', 'parallel_tool_calls', 'response_format',
         'temperature', 'top_p', 'stop', 'frequency_penalty', 'presence_penalty'}
_ROLES = {'system', 'user', 'assistant', 'tool'}


@dataclass(frozen=True)
class RelayResponse:
    attempt: str
    payload: bytes


class RelayLedger(Protocol):
    @property
    def root(self) -> Path: ...

    @property
    def coding_profile(self) -> CodingProfile | None: ...

    def serial_dispatch(self) -> AbstractContextManager: ...

    def reserve(self, phase: Phase, request: dict) -> str: ...

    def finish(self, phase: Phase, attempt: str, *, outcome: Literal['completed', 'failed', 'uncertain'],
               usage: TokenUsage | None = None, response_sha256: str | None = None) -> None: ...

    def stop(self, reason: str) -> None: ...


class CodingContextOverflow(BudgetExceeded):
    """An undispatched request exceeded the local byte envelope."""


class DeepSeekRelay:
    def __init__(self, client: httpx.Client, api_key: str, ledger: RelayLedger, funds: RollingFunds | None = None):
        if not api_key.strip():
            raise ValueError('The trusted DeepSeek credential is missing')
        self.client = client
        self._authorization = {'Authorization': f'Bearer {api_key}'}
        self.ledger = ledger
        self.funds = funds

    def send(self, phase: Phase, packet: dict, *, deadline: float) -> RelayResponse:
        with self.ledger.serial_dispatch():
            if monotonic() >= deadline:
                raise BudgetExceeded('Phase deadline reached')
            body = constrained_request(phase, packet, self.ledger.coding_profile,
                                       expanded_context=getattr(self.ledger, 'expanded_context', False))
            limits = allowance(phase, self.ledger.coding_profile,
                               expanded_context=getattr(self.ledger, 'expanded_context', False))

            def check() -> None:
                if monotonic() >= deadline:
                    raise BudgetExceeded('Phase deadline reached before the provider dispatch')

            try:
                hold = (self.funds.reserve('deepseek', value_digest([str(self.ledger.root), phase, body]),
                                           limits.reserve_usd, check=check) if self.funds else None)
            except BudgetExceeded as error:
                self.ledger.stop(str(error))
                raise
            try:
                attempt = self.ledger.reserve(phase, body)
            except ValueError as error:
                if self.funds and hold is not None:
                    self.funds.release_unsent(hold, str(error))
                raise
            payload = self._receive(phase, attempt, body, deadline, hold, limits)
            return RelayResponse(attempt, payload)

    def _receive(self, phase: Phase, attempt: str, body: dict, deadline: float,
                 hold: Path | None, limits: Allowance) -> bytes:
        try:
            payload = self._post(body, deadline)
            usage = response_usage(payload, stream=body['stream'], model=body['model'])
        except httpx.HTTPStatusError:
            self.ledger.finish(phase, attempt, outcome='failed')
            self.ledger.stop('Provider returned a non-success response')
            raise BudgetExceeded('Provider rejected the reserved request') from None
        except (httpx.HTTPError, ValueError, TimeoutError):
            self.ledger.finish(phase, attempt, outcome='uncertain')
            self.ledger.stop('Provider outcome or usage is uncertain')
            raise BudgetExceeded('Unable to reconcile the reserved request') from None
        write_json_once(self.ledger.root / 'receipts' / f'{attempt}.response.json',
                        {'body': payload.decode(), 'stream': body['stream']})
        self.ledger.finish(phase, attempt, outcome='completed', usage=usage,
                           response_sha256=sha256(payload).hexdigest())
        assert usage.input_tokens is not None and usage.output_tokens is not None
        if usage.input_tokens > limits.input_limit or usage.output_tokens > limits.output_limit:
            self.ledger.stop('Reported usage exceeded the reserved token envelope')
            raise BudgetExceeded('Reported usage exceeded the reserved token envelope')
        if hold is not None and self.funds:
            if 0 <= (usage.cached_tokens or 0) <= usage.input_tokens:
                self.funds.settle(hold, limits.usd(usage), evidence_sha256=sha256(payload).hexdigest())
        return payload

    def _post(self, body: dict, deadline: float) -> bytes:
        seconds = min(10.0, max(0.01, deadline - monotonic()))
        payload = bytearray()
        with self.client.stream('POST', URL, headers=self._authorization, json=body,
                                timeout=seconds, follow_redirects=False) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                if monotonic() >= deadline or len(payload) + len(chunk) > _MAX_RESPONSE:
                    raise TimeoutError('Provider response exceeded its envelope')
                payload.extend(chunk)
        return bytes(payload)


def constrained_request(phase: Phase, packet: dict, coding_profile: CodingProfile | None = None, *,
                        expanded_context: bool = False) -> dict:
    limits = allowance(phase, coding_profile, expanded_context=expanded_context)
    if packet.get('model') != limits.model:
        raise BudgetExceeded('The model differs from its approved phase')
    messages = packet.get('messages')
    if (not isinstance(messages, list) or not 0 < len(messages) <= (256 if expanded_context else 128)
            or any(not _text_message(message) for message in messages)):
        raise BudgetExceeded('The pilot admits only text chat messages')
    tools = packet.get('tools', [])
    if (not isinstance(tools, list) or len(tools) > 32
            or any(not isinstance(tool, dict) or tool.get('type') != 'function' for tool in tools)):
        raise BudgetExceeded('The pilot admits only caller-supplied function tools')
    stream = phase == 'coding'
    body = {key: value for key, value in packet.items() if key in _KEYS}
    body['messages'] = [{key: value for key, value in message.items() if key != 'reasoning_content'}
                        for message in messages]
    output = min(limits.output_limit, 2200) if phase == 'coding' and expanded_context and not tools else limits.output_limit
    body.update(model=limits.model, max_tokens=output, stream=stream,
                thinking={'type': 'disabled'})
    if stream:
        body['stream_options'] = {'include_usage': True}
    serialized_bytes = len(json.dumps(body, ensure_ascii=True, allow_nan=False).encode())
    if serialized_bytes + _FRAMING > limits.input_limit:
        if phase == 'coding' and coding_profile:
            failure = CodingContextOverflow if expanded_context else BudgetExceeded
            raise failure(
                f'Coding context exceeds the reserved envelope ({serialized_bytes} serialized bytes plus '
                f'{_FRAMING} framing, limit {limits.input_limit}). Use smaller file ranges or compact earlier.'
            )
        raise BudgetExceeded('The request exceeds the conservative text and framing envelope')
    return body


def _text_message(message: object) -> bool:
    return (isinstance(message, dict) and isinstance(message.get('role'), str) and message['role'] in _ROLES
            and (isinstance(message.get('content'), str)
                 or message.get('role') == 'assistant' and message.get('content') is None)
            and set(message) <= {'role', 'content', 'name', 'tool_calls', 'tool_call_id', 'reasoning_content'})


def response_usage(payload: bytes, *, stream: bool, model: str) -> TokenUsage:
    if stream:
        frames = [line[5:].strip() for line in payload.splitlines() if line.startswith(b'data:')]
        if not frames or frames.pop() != b'[DONE]':
            raise ValueError('Streaming response lacks a terminal frame')
        records = [json.loads(frame) for frame in frames]
    else:
        records = [json.loads(payload)]
    observations = [row for row in records if isinstance(row, dict) and row.get('usage') is not None]
    if len(observations) != 1 or observations[0].get('model') != model:
        raise ValueError('Expected usage for the authorized model')
    usage = observations[0]['usage']
    if not isinstance(usage, dict) or any(type(usage.get(key)) is not int
                                          for key in ('prompt_tokens', 'completion_tokens')):
        raise ValueError('Missing provider token accounting')
    if 'total_tokens' in usage and usage['total_tokens'] != usage['prompt_tokens'] + usage['completion_tokens']:
        raise ValueError('Provider token totals do not reconcile')
    return TokenUsage(input_tokens=usage['prompt_tokens'], output_tokens=usage['completion_tokens'],
                      cached_tokens=usage.get('prompt_cache_hit_tokens'))
