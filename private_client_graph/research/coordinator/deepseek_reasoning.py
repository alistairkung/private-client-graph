"""Direct thinking-mode reasoning for RSI's existing Coordinator packets."""

from collections.abc import Iterator
import asyncio
from contextlib import contextmanager
import json
import logging
import re
from decimal import Decimal
from functools import partial
from pathlib import Path
from time import monotonic
from typing import Literal

import httpx

from private_client_graph.research.benchmark_v5.providers import (
    CaseProvider, ModelRoute, Packet, ProviderResponse, RouteObservationError, _parse_content, packet_wire_input, wire_limit,
)
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.retained_inputs import value_digest

from .deepseek_stream import DeepSeekStreamError, StreamTiming, read_completion, read_completion_async


DirectReasoningProfile = Literal['deepseek-v4-pro-direct']
DIRECT_PROFILE: DirectReasoningProfile = 'deepseek-v4-pro-direct'
from .overnight_review import review_key

DIRECT_PROVIDER = 'deepseek-direct'
DIRECT_ROUTE = ModelRoute(
    model='deepseek-v4-pro', provider=DIRECT_PROVIDER, family='deepseek',
    input_limit=131072, output_limit=32768, timeout_seconds=240,
    input_usd_per_million=Decimal('1.32'), output_usd_per_million=Decimal('3.96'),
)
CACHED_INPUT_USD_PER_MILLION = Decimal('0.044')
_ENDPOINT = 'https://api.deepseek.com/chat/completions'


class DeepSeekReasoning:
    def __init__(self, client: httpx.Client, api_key: str):
        self.client = client
        self._api_key = api_key

    def __call__(self, packet: Packet, *, timing: StreamTiming | None = None) -> ProviderResponse:
        _validate_route(packet)
        body = _body(packet)
        if not direct_input_fits(packet, body):
            raise ValueError('The bounded DeepSeek reasoning context exceeds the approved input envelope')
        timing = timing if timing is not None else StreamTiming()
        timing.started_at = monotonic()
        try:
            observation = self._completion(packet, body, timing)
        except TimeoutError as error:
            timing.outcome = 'stream_deadline'
            raise DeepSeekStreamError('DeepSeek response reached its absolute deadline', kind='stream_deadline') from error
        except DeepSeekStreamError as error:
            timing.outcome = error.kind
            raise
        except httpx.HTTPStatusError:
            timing.outcome = 'http_status'
            raise
        except httpx.ReadTimeout:
            timing.outcome = 'transport_read_timeout'
            raise
        except httpx.TimeoutException:
            timing.outcome = 'transport_timeout'
            raise
        except httpx.TransportError:
            timing.outcome = 'transport_error'
            raise
        except RouteObservationError:
            timing.outcome = 'route_observation'
            raise
        else:
            timing.outcome = 'completed'
            return observation
        finally:
            timing.mark('finished')

    def _completion(self, packet: Packet, body: dict, timing: StreamTiming) -> ProviderResponse:
        seconds = packet.route.timeout_seconds
        deadline = timing.started_at + seconds
        headers = {'Authorization': f'Bearer {self._api_key}', 'Accept': 'text/event-stream'}
        if seconds > DIRECT_ROUTE.timeout_seconds:
            result = asyncio.run(self._extended_stream(packet, body, headers, deadline, timing))
        else:
            with self.client.stream('POST', _ENDPOINT, json=body, headers=headers,
                                    timeout=seconds, follow_redirects=False) as response:
                timing.http_status = response.status_code
                timing.mark('http_headers')
                response.raise_for_status()
                result = read_completion(response, route=packet.route, deadline=deadline, timing=timing)
        usage = result['usage']
        content, calls = result['content'], result['tool_calls']
        output, error = (({}, None) if packet.tools and not content and calls is not None else
                         _parse_content(content, unique_keys=True))
        observation = ProviderResponse(
            output=output, output_error=error, raw_content=content, tool_calls=calls if packet.tools else None,
            model=result.get('model'), provider=DIRECT_PROVIDER, generation_id=result.get('id'),
            finish_reason=result['finish_reason'], prompt_tokens=usage.get('prompt_tokens'),
            completion_tokens=usage.get('completion_tokens'),
            reasoning_tokens=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
            cached_prompt_tokens=usage.get('prompt_cache_hit_tokens'),
            uncached_prompt_tokens=usage.get('prompt_cache_miss_tokens'),
            reasoning_content=result['reasoning_content'] if packet.tools else None,
        )
        direct_reasoning_cost(packet.route, observation)
        return observation

    async def _extended_stream(self, packet: Packet, body: dict, headers: dict,
                               deadline: float, timing: StreamTiming) -> dict:
        seconds_left = deadline - monotonic()
        # Bound connect, header delivery and every blocked read by the same absolute deadline.
        async with asyncio.timeout(seconds_left):
            transport = httpx.AsyncHTTPTransport(retries=0, trust_env=False)
            async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
                async with client.stream('POST', _ENDPOINT, json=body, headers=headers,
                                         timeout=packet.route.timeout_seconds, follow_redirects=False) as response:
                    timing.http_status = response.status_code
                    timing.mark('http_headers')
                    response.raise_for_status()
                    return await read_completion_async(response, route=packet.route, deadline=deadline, timing=timing)


@contextmanager
def retain_stream_timing(reason: CaseProvider, directory: Path) -> Iterator[CaseProvider]:
    """Keep optional diagnostics separate from the native response and accounting seals."""
    if not isinstance(reason, DeepSeekReasoning):
        yield reason
        return
    timing = StreamTiming()
    try:
        yield partial(reason, timing=timing)
    finally:
        if timing.milestones_ms:
            try:
                put_record(directory / 'stream-timing.json', timing.record())
            except (OSError, ValueError):
                logging.getLogger(__name__).warning('DeepSeek stream timing could not be retained')


def direct_reasoning_cost(route: ModelRoute, response: ProviderResponse) -> Decimal:
    """Settle at committed peak rates from direct API usage, which has no USD charge field."""
    if response.model != route.model or response.provider != DIRECT_PROVIDER:
        raise RouteObservationError('DeepSeek returned a different model from the committed route', response)
    prompt, output = response.prompt_tokens, response.completion_tokens
    if ((prompt is not None and prompt > route.input_limit)
            or (output is not None and output > route.output_limit)
            or (output is not None and (response.reasoning_tokens or 0) > output)):
        raise RouteObservationError('DeepSeek usage exceeds the committed envelope', response)
    if not response.generation_id or prompt is None or output is None:
        return route.reservation
    hit, miss = response.cached_prompt_tokens, response.uncached_prompt_tokens
    verified_hit = hit if hit is not None and miss is not None and hit + miss == prompt else 0
    return ((prompt - verified_hit) * route.input_usd_per_million
            + verified_hit * CACHED_INPUT_USD_PER_MILLION
            + output * route.output_usd_per_million) / 1_000_000


def direct_input_fits(packet: Packet, body: dict | None = None) -> bool:
    wire_body = _body(packet) if body is None else body
    return len(json.dumps(wire_body, ensure_ascii=False).encode()) + 512 <= wire_limit(packet.route)


def verify_reason_request(turn: Path, packet: Packet) -> None:
    """Verify the original wire input and earlier history against the paid reservation."""
    try:
        path = turn.parents[1] / 'capacity' / f'{review_key(turn)}.json'
        if not turn.name.isdecimal() or path.resolve() != path:
            raise ValueError('Invalid reasoning reservation custody')
        hold = read_record(path)
        if hold['kind'] != 'reasoning' or hold['digest'] != value_digest(packet.model_dump(mode='json')):
            raise ValueError('Unbound reasoning request')
    except (OSError, ValueError, KeyError) as error:
        raise JournalIntegrityError('Retained reasoning request differs from its paid commitment') from error


def sealed_reason_completion(root: Path, turn: Path, response: ProviderResponse) -> tuple[dict, str]:
    """Read the completed provider attempt bound to this exact reasoning response."""
    try:
        authorization = read_record(turn.parents[1] / 'reason-authority.json')['authorization']
        if re.fullmatch(r'external-[0-9a-f]{32}', authorization) is None or not turn.name.isdecimal():
            raise ValueError('Invalid reasoning operation identity')
        attempt = review_key(turn)
        path = root / 'external-invocations' / authorization / 'attempts' / f'{attempt}.finished.json'
        if path.resolve() != path:
            raise ValueError('Relocated reasoning completion')
        raw = path.read_bytes()
        receipt = json.loads(raw)
        if (receipt['authorization'] != authorization or receipt['attempt_id'] != attempt
                or receipt['outcome'] != 'completed'
                or receipt['artifact_sha256'] != value_digest(response.model_dump(mode='json'))):
            raise ValueError('Unbound reasoning completion')
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise JournalIntegrityError('Retained reasoning response differs from its sealed provider completion') from error
    return receipt, checksum(raw)


def with_previous_tool(packet: Packet, directory: Path, previous: dict, *, rejection_root: Path | None = None,
                       include_rejected_handoff: bool = False) -> Packet:
    """Continue validated native history, including complete calls explicitly rejected by the Coordinator."""
    status = previous.get('status')
    rejected = status == 'rejected' and rejection_root is not None and (include_rejected_handoff or any(
        issue['code'] in ('multiple_tool_calls', 'unavailable_tool', 'unknown_application_path')
        for issue in previous.get('validation_feedback', {}).get('issues', ())))
    if packet.route.provider != DIRECT_PROVIDER or (status not in ('accepted', 'retained_observation') and not rejected):
        return packet
    prior = directory.with_name(f'{int(directory.name) - 1:06d}')
    request, response = prior / 'request.json', prior / 'response.json'
    if not request.is_file() or not response.is_file():
        return packet
    retained = Packet.model_validate(read_record(request))
    observed = ProviderResponse.model_validate(read_record(response))
    if rejection_root is not None:
        verify_reason_request(prior, retained)
        sealed_reason_completion(rejection_root, prior, observed)
    calls = observed.tool_calls or []
    if (retained.route != packet.route or not observed.reasoning_content
            or observed.finish_reason not in (None, 'stop', 'tool_calls') or not 1 <= len(calls) <= 8):
        return packet
    batch = previous.get('result', {}).get('observations') if status == 'accepted' and len(calls) > 1 else None
    if batch is not None:
        if len(batch) != len(calls):
            return packet
    elif not rejected and (len(calls) != 1 or calls[0]['function']['name'] != previous.get('tool')):
        return packet
    ids = [call.get('id') for call in calls]
    if any(not isinstance(key, str) or not key for key in ids) or len(set(ids)) != len(ids):
        return packet
    user, _ = packet_wire_input(retained)
    results = batch if batch is not None else [packet.payload['last_tool_result']] * len(ids)
    continuation = packet.model_copy(update={'native_history': (
        *retained.native_history,
        {'role': 'user', 'content': user},
        {'role': 'assistant', 'content': observed.raw_content, 'reasoning_content': observed.reasoning_content,
         'tool_calls': calls},
        *({'role': 'tool', 'tool_call_id': call_id, 'content': json.dumps(result, ensure_ascii=False)}
          for call_id, result in zip(ids, results, strict=True)),
    )})
    return continuation if direct_input_fits(continuation) else packet


def _validate_route(packet: Packet) -> None:
    route = packet.route
    if (packet.stage not in ('coordinate', 'diagnose_development')
            or route != DIRECT_ROUTE.model_copy(update={'input_limit': route.input_limit,
                'wire_byte_limit': route.wire_byte_limit, 'output_limit': route.output_limit,
                'timeout_seconds': route.timeout_seconds})
            or route.input_limit > DIRECT_ROUTE.input_limit or route.output_limit > DIRECT_ROUTE.output_limit
            or not DIRECT_ROUTE.timeout_seconds <= route.timeout_seconds <= 3600):
        raise ValueError('Direct DeepSeek reasoning requires the committed RSI route and request bounds')


def _body(packet: Packet) -> dict:
    user, _ = packet_wire_input(packet)
    messages = [{'role': 'system', 'content': packet.prompt}, *packet.native_history]
    if not packet.tools:
        user = json.dumps({'documentary_input': packet.payload, 'required_json_schema': packet.output_schema},
                          ensure_ascii=False)
    messages.append({'role': 'user', 'content': user})
    body = {'model': packet.route.model, 'messages': messages, 'max_tokens': packet.route.output_limit,
            'thinking': {'type': 'enabled'}, 'reasoning_effort': packet.reasoning_effort or 'high',
            'stream': True, 'stream_options': {'include_usage': True}}
    if packet.tools:
        # The standard API accepts tool schemas. The Coordinator still validates the exact typed action locally.
        tools = [{'type': tool['type'], 'function': {key: value for key, value in tool['function'].items()
                                                    if key != 'strict'}} for tool in packet.tools]
        body.update(tools=tools, tool_choice='auto')
    else:
        messages[0]['content'] += '\nReturn one JSON object satisfying required_json_schema.'
        body['response_format'] = {'type': 'json_object'}
    return body
