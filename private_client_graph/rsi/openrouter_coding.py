"""Frozen Anthropic route behind the owner-side RSI chat relay."""

from decimal import Decimal, InvalidOperation
import json
from typing import Any

from private_client_graph.research.artifacts import BudgetExceeded
from private_client_graph.research.provider import TokenUsage

from .contracts import FRONTIER_CODING_MODEL
from .live_authority import Allowance

URL = 'https://openrouter.ai/api/v1/chat/completions'
_REASONING = {'effort': 'high'}
_PRICE = {'prompt': 4, 'completion': 20}


def route_parameters() -> dict[str, Any]:
    return {
        'reasoning': dict(_REASONING),
        'provider': {'only': ['anthropic'], 'ignore': ['anthropic/fast'], 'allow_fallbacks': False,
                     'require_parameters': True, 'max_price': dict(_PRICE)},
        'plugins': [{'id': name, 'enabled': False} for name in ('response-healing', 'web')],
    }


def message_for_route(message: object) -> dict[str, Any]:
    """Keep the native SDK's signed reasoning and admit only text content."""
    if not isinstance(message, dict) or message.get('role') not in ('system', 'user', 'assistant', 'tool'):
        raise BudgetExceeded('OpenRouter coding permits text chat roles only')
    role = message['role']
    content = message.get('content')
    if isinstance(content, list) and content:
        if any(not isinstance(part, dict) or part.get('type') != 'text' or not isinstance(part.get('text'), str)
               or set(part) - {'type', 'text', 'cache_control'} for part in content):
            raise BudgetExceeded('OpenRouter coding permits text chat content only')
        for part in content:
            if 'cache_control' in part:
                _check_cache(part['cache_control'])
    elif not isinstance(content, str) and not (role == 'assistant' and content is None):
        raise BudgetExceeded('OpenRouter coding permits text chat content only')
    retained = {key: message[key] for key in ('role', 'content', 'name', 'cache_control') if key in message}
    if 'cache_control' in message:
        _check_cache(message['cache_control'])
    if role == 'assistant':
        retained.update({key: message[key] for key in ('tool_calls', 'reasoning', 'reasoning_details') if key in message})
    if role == 'tool':
        retained['tool_call_id'] = message.get('tool_call_id')
    return retained


def _check_cache(value: object) -> None:
    if (not isinstance(value, dict) or set(value) - {'type', 'ttl'} or value.get('type') != 'ephemeral'
            or value.get('ttl', '5m') not in ('5m', '1h')):
        raise BudgetExceeded('OpenRouter coding requires bounded ephemeral caching')


def routed_usage(payload: bytes, limits: Allowance, output_limit: int) -> tuple[TokenUsage, Decimal]:
    """Validate one complete streaming generation before releasing any exposure."""
    frames = [line[5:].strip() for line in payload.splitlines() if line.startswith(b'data:')]
    if not frames or frames.pop() != b'[DONE]':
        raise ValueError('The routed stream has no terminal frame')
    records = [json.loads(frame, parse_float=Decimal) for frame in frames]
    _check_stream_choices(records)
    providers = {row['provider'] for row in records if isinstance(row.get('provider'), str)}
    identifiers = {row['id'] for row in records if isinstance(row.get('id'), str) and row['id']}
    models = {row['model'] for row in records if isinstance(row.get('model'), str)}
    rows = [row for row in records if row.get('usage') is not None]
    if providers != {'Anthropic'} or models != {FRONTIER_CODING_MODEL} or len(identifiers) != 1 or len(rows) != 1:
        raise ValueError('Routed usage must identify one authorized Anthropic generation')
    row = rows[0]
    usage = row['usage']
    if not isinstance(row.get('id'), str) or row['id'] not in identifiers or not isinstance(usage, dict):
        raise ValueError('Usage must belong to the authorized generation')
    prompt, completion = (usage.get(key) for key in ('prompt_tokens', 'completion_tokens'))
    if (type(prompt) is not int or type(completion) is not int or not 0 <= prompt <= limits.input_limit
            or not 0 <= completion <= output_limit or usage.get('total_tokens') != prompt + completion):
        raise ValueError('Routed token totals must fit the authorized request')
    details = usage.get('prompt_tokens_details')
    if details is None:
        details = {}
    if not isinstance(details, dict):
        raise ValueError('Invalid routed cache accounting')
    cached, written = (details.get(key, 0) for key in ('cached_tokens', 'cache_write_tokens'))
    if type(cached) is not int or type(written) is not int or min(cached, written) < 0 or cached + written > prompt:
        raise ValueError('Routed cache accounting must reconcile to total input')
    read = Decimal('0.20')
    # OpenRouter reports the verified charge. Bound it by uncached, cache-write and output tariffs.
    maximum = (read * cached + limits.input_rate * written
               + _PRICE['prompt'] * (prompt - cached - written) + limits.output_rate * completion) / 1_000_000
    raw_cost = usage.get('cost')
    if not isinstance(raw_cost, (Decimal, str, int)) or isinstance(raw_cost, bool) or usage.get('is_byok'):
        raise ValueError('The routed generation did not report a verified gateway charge')
    try:
        cost = Decimal(raw_cost)
    except InvalidOperation as error:
        raise ValueError('Invalid routed charge') from error
    if not cost.is_finite() or not 0 <= cost <= maximum or (cost == 0 and prompt + completion > 0):
        raise ValueError('The verified charge must fit the frozen Anthropic tariffs')
    return TokenUsage(input_tokens=prompt, output_tokens=completion, cached_tokens=cached), cost


def _check_stream_choices(records: list) -> None:
    finished_at = None
    finish = None
    tool_deltas = []
    for position, row in enumerate(records):
        if not isinstance(row, dict) or row.get('error') or row.get('is_byok'):
            raise ValueError('The routed stream did not complete successfully')
        choices = row.get('choices', [])
        if not isinstance(choices, list) or len(choices) > 1:
            raise ValueError('The routed stream requires a single coding choice')
        if not choices:
            continue
        choice = choices[0]
        if not isinstance(choice, dict) or type(choice.get('index')) is not int or choice['index'] != 0:
            raise ValueError('The routed stream requires coding choice zero')
        reason, delta = choice.get('finish_reason'), choice.get('delta', {})
        if not isinstance(delta, dict):
            raise ValueError('Malformed routed choice delta')
        if finished_at is not None:
            # OpenRouter can echo the completion marker in its trailing usage frame.
            if (position != finished_at + 1 or position != len(records) - 1 or row.get('usage') is None
                    or records[finished_at].get('usage') is not None or reason != finish
                    or set(delta) - {'role', 'content'} or delta.get('role') not in (None, 'assistant')
                    or delta.get('content') not in (None, '')):
                raise ValueError('The routed stream changed its terminal coding choice')
            continue
        if reason is not None:
            if reason not in ('stop', 'tool_calls', 'length'):
                raise ValueError('The routed stream did not complete successfully')
            finish, finished_at = reason, position
        calls = delta.get('tool_calls')
        if calls is not None:
            if not isinstance(calls, list):
                raise ValueError('Malformed routed tool call delta')
            tool_deltas.extend(calls)
    if finish is None:
        raise ValueError('The routed stream lacks a completed coding choice')
    if bool(tool_deltas) != (finish == 'tool_calls'):
        raise ValueError('Routed tool calls disagree with the terminal coding choice')
    if tool_deltas:
        _check_tool_calls(tool_deltas)


def _check_tool_calls(deltas: list) -> None:
    identifiers: set[str] = set()
    arguments: dict[int, list[str]] = {}
    for delta in deltas:
        if not isinstance(delta, dict) or type(delta.get('index')) is not int:
            raise ValueError('Malformed routed tool call index')
        index, function = delta['index'], delta.get('function')
        if not isinstance(function, dict) or not isinstance(function.get('arguments', ''), str):
            raise ValueError('Malformed routed tool function')
        if index not in arguments:
            identifier, name = delta.get('id'), function.get('name')
            if (index != len(arguments) or not isinstance(identifier, str) or not identifier
                    or identifier in identifiers or delta.get('type') != 'function'
                    or not isinstance(name, str) or not name):
                raise ValueError('Malformed routed tool call identity')
            identifiers.add(identifier)
            arguments[index] = []
        elif (delta.get('id') is not None or delta.get('type') is not None or function.get('name') is not None):
            raise ValueError('Routed tool call identity changed during streaming')
        arguments[index].append(function.get('arguments', ''))
    for fragments in arguments.values():
        if not isinstance(json.loads(''.join(fragments)), dict):
            raise ValueError('Routed tool arguments must be a JSON object')
