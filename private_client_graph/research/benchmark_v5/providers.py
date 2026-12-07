"""Case provider boundary with explicit per-request model and routing commitments."""
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol

import httpx2
from pydantic import Field

from .contracts import AUTHOR_OUTPUT_LIMIT, REVIEW_OUTPUT_LIMIT, Contract, InputContextPolicy, ModelRoute, Qualification, Stage


# Reviewed text-only routes. OpenRouter enforces the same price ceilings when routing.
PRICE_POLICY = 'pcg-openrouter-text-v1'
CONSTRUCTION_MODEL = 'openai/gpt-5.5'
CONSTRUCTION_REASONING = 'high'
CONSTRUCTION_OUTPUT = 24576
FrontierProfile = Literal['gpt-5.5', 'deepseek-v4-pro']
_INPUT_CEILING = Decimal('1.5')
_OUTPUT_CEILING = Decimal('7.5')
_REVIEWED_CONTEXT_WINDOW = {'deepseek': 1048576, 'openai': 400000, 'anthropic': 200000, 'google': 1048576}


@dataclass(frozen=True)
class _FrontierContract:
    route: ModelRoute
    serving_labels: tuple[str, ...]
    context_window: int
    cross_family_panel: bool = False
    tool_choice: Literal['required', 'auto'] = 'required'


_FRONTIER: dict[FrontierProfile, _FrontierContract] = {
    'gpt-5.5': _FrontierContract(
        ModelRoute(model=CONSTRUCTION_MODEL, provider='openai', family='openai',
                   output_limit=CONSTRUCTION_OUTPUT, timeout_seconds=240,
                   input_usd_per_million=Decimal('6'), output_usd_per_million=Decimal('36')),
        ('openai',), 1050000),
    'deepseek-v4-pro': _FrontierContract(
        ModelRoute(model='deepseek/deepseek-v4-pro', provider='deepinfra/fp8', family='deepseek',
                   output_limit=CONSTRUCTION_OUTPUT, timeout_seconds=240,
                   input_usd_per_million=_INPUT_CEILING, output_usd_per_million=_OUTPUT_CEILING),
        ('deepinfra',), 1048576, cross_family_panel=True, tool_choice='auto'),
}


def _identity(route: ModelRoute) -> tuple[str, str, str]:
    return route.model, route.provider, route.family


_FRONTIER_BY_ROUTE = {_identity(contract.route): contract for contract in _FRONTIER.values()}
_APPROVED_ROUTES = {
    ('deepseek/deepseek-v4-flash', 'deepinfra', 'deepseek'): ('deepinfra',),
    ('openai/gpt-5-mini', 'openai', 'openai'): ('openai',),
    ('openai/gpt-6.1-terra', 'openai', 'openai'): ('openai',),
    ('anthropic/claude-haiku-4.5', 'anthropic', 'anthropic'): ('anthropic',),
    ('google/gemini-3.8-flash', 'google-ai-studio', 'google'): ('google ai studio', 'google-ai-studio'),
    **{identity: contract.serving_labels for identity, contract in _FRONTIER_BY_ROUTE.items()},
}


def resolve_route(route: ModelRoute) -> ModelRoute:
    _serving_labels(route)
    contract = _FRONTIER_BY_ROUTE.get(_identity(route))
    input_rate, output_rate = ((contract.route.input_usd_per_million, contract.route.output_usd_per_million)
                               if contract else (_INPUT_CEILING, _OUTPUT_CEILING))
    return route.model_copy(update={'input_usd_per_million': input_rate, 'output_usd_per_million': output_rate})


def construction_route(profile: FrontierProfile = 'gpt-5.5') -> ModelRoute:
    return _FRONTIER[profile].route


def supports_frontier_artifacts(route: ModelRoute) -> bool:
    return _identity(route) in _FRONTIER_BY_ROUTE


def committed_construction_route(route: ModelRoute) -> bool:
    contract = _FRONTIER_BY_ROUTE.get(_identity(route))
    return contract is not None and resolve_route(route) == contract.route


def requires_cross_family_panel(route: ModelRoute) -> bool:
    contract = _FRONTIER_BY_ROUTE.get(_identity(route))
    return contract is not None and contract.cross_family_panel


def construction_repair_route(designer: ModelRoute | None = None) -> ModelRoute:
    contract = _FRONTIER_BY_ROUTE.get(_identity(designer or construction_route()))
    if contract is None:
        raise ValueError('Direct repair requires a committed frontier route')
    return contract.route.model_copy(update={'output_limit': 8192})


def resolve_qualification(profile: Qualification) -> Qualification:
    return profile.model_copy(update={
        'designer': resolve_route(profile.designer),
        'author': _stage_route(profile.author, output_limit=AUTHOR_OUTPUT_LIMIT),
        'adjudicator': resolve_route(profile.adjudicator),
        'seats': tuple(seat.model_copy(update={'route': _stage_route(seat.route, output_limit=REVIEW_OUTPUT_LIMIT)})
                       for seat in profile.seats),
    })


def _stage_route(route: ModelRoute, *, output_limit: int) -> ModelRoute:
    if 'output_limit' not in route.model_fields_set:
        route = route.model_copy(update={'output_limit': output_limit})
    return resolve_route(route)


def _serving_labels(route: ModelRoute) -> tuple[str, ...]:
    labels = _APPROVED_ROUTES.get(_identity(route))
    if labels is None:
        raise ValueError('Model, serving provider and family must match an approved OpenRouter route')
    return labels


class Packet(Contract):
    stage: Stage
    prompt: str
    payload: dict[str, Any]
    output_schema: dict[str, Any]
    route: ModelRoute
    response_mode: Literal['json_object', 'json_schema'] = 'json_object'
    tools: tuple[dict[str, Any], ...] = Field(default=(), exclude_if=lambda value: not value)
    tool_choice: Literal['auto'] | None = Field(default=None, exclude_if=lambda value: value is None)
    native_history: tuple[dict[str, Any], ...] = Field(default=(), exclude_if=lambda value: not value)
    reasoning_effort: Literal['high', 'low'] | None = Field(default=None, exclude_if=lambda value: value is None)


OutputError = Literal['invalid_json', 'expected_object', 'duplicate_json_key']


class ProviderResponse(Contract):
    output: dict[str, Any]
    raw_content: str | None = None
    model: str | None = None
    provider: str | None = None
    generation_id: str | None = None
    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    usd: Decimal | None = Field(default=None, ge=0)
    finish_reason: str | None = None
    native_finish_reason: str | None = None
    reasoning_tokens: int | None = Field(default=None, ge=0)
    output_error: OutputError | None = None
    tool_calls: Any = Field(default=None, exclude_if=lambda value: value is None)
    cached_prompt_tokens: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    uncached_prompt_tokens: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    reasoning_content: str | None = Field(default=None, exclude_if=lambda value: value is None)


class RouteObservationError(ValueError):
    def __init__(self, reason: str, response: ProviderResponse):
        super().__init__(reason)
        self.response = response


class CaseProvider(Protocol):
    def __call__(self, packet: Packet) -> ProviderResponse: ...


class OpenRouter:
    def __init__(self, api_key: str):
        if not api_key:
            raise ValueError('OpenRouter credentials are required for authorized live execution')
        self._api_key = api_key

    def __call__(self, packet: Packet) -> ProviderResponse:
        route = packet.route
        if resolve_route(route) != route:
            raise ValueError('OpenRouter call does not use the committed price policy')
        data, response_format = packet_wire_input(packet)
        native_schema = packet.response_mode == 'json_schema'
        if not input_fits(packet, data, response_format):
            raise ValueError('Case request exceeds its authorized input envelope')
        body = {
            'model': route.model,
            'provider': {
                'only': [route.provider], 'allow_fallbacks': False, 'require_parameters': True,
                'max_price': {'prompt': float(route.input_usd_per_million),
                              'completion': float(route.output_usd_per_million), 'request': 0},
            },
            'messages': [{'role': 'system', 'content': packet.prompt}, {'role': 'user', 'content': data}],
            'max_tokens': route.output_limit,
        }
        if packet.tools:
            body.update(response_format)
        else:
            body['response_format'] = response_format
        frontier = supports_frontier_artifacts(route)
        if frontier:
            effort = 'low' if packet.stage == 'diagnose_development' else CONSTRUCTION_REASONING
            body['reasoning'] = {'effort': effort, 'exclude': True}
        elif packet.stage == 'verify_construction' and native_schema and route.family == 'google':
            body['reasoning'] = {'effort': 'low', 'exclude': True}
        if native_schema or packet.tools or frontier:
            body['plugins'] = [{'id': 'response-healing', 'enabled': False}, {'id': 'web', 'enabled': False}]
        if route.temperature is not None:
            body['temperature'] = route.temperature
        response = httpx2.post('https://openrouter.ai/api/v1/chat/completions', json=body,
                               headers=self._headers(), timeout=route.timeout_seconds)
        response.raise_for_status()
        result = response.json()
        usage = result.get('usage') or {}
        choice = (result.get('choices') or [{}])[0]
        message = choice.get('message') or {}
        content, tool_calls = message.get('content'), message.get('tool_calls')
        output, error = (({}, None) if packet.tools and not content and tool_calls is not None else
                         _parse_content(content, unique_keys=native_schema or bool(packet.tools)))
        observation = ProviderResponse(
            output=output, output_error=error,
            finish_reason=choice.get('finish_reason'), native_finish_reason=choice.get('native_finish_reason'),
            reasoning_tokens=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
            raw_content=content if isinstance(content, str) else None,
            model=result.get('model'), provider=result.get('provider'), generation_id=result.get('id'),
            prompt_tokens=usage.get('prompt_tokens'), completion_tokens=usage.get('completion_tokens'),
            usd=usage.get('cost'),
            tool_calls=tool_calls if packet.tools else None,
        )
        _verify_observation(route, observation)
        return observation

    def _headers(self) -> dict[str, str]:
        return {'Authorization': f'Bearer {self._api_key}', 'X-OpenRouter-Metadata': 'enabled'}


def packet_wire_input(packet: Packet) -> tuple[str, dict[str, Any]]:
    user_input = {'documentary_input': packet.payload}
    if packet.tools:
        frontier = _FRONTIER_BY_ROUTE.get(_identity(packet.route))
        # DeepSeek thinking mode requires automatic tool choice. Native validators still require one typed action.
        choice = packet.tool_choice or (frontier.tool_choice if frontier else 'required')
        return json.dumps(user_input, ensure_ascii=False), {'tools': list(packet.tools), 'tool_choice': choice}
    response_format: dict[str, Any] = {'type': packet.response_mode}
    native_schema = packet.response_mode == 'json_schema'
    if native_schema:
        response_format['json_schema'] = {
            'name': f'pcg_case_{packet.stage}', 'strict': True, 'schema': packet.output_schema,
        }
    else:
        user_input['required_json_schema'] = packet.output_schema
    data = json.dumps(user_input, ensure_ascii=False)
    return data, response_format


def input_fits(packet: Packet, data: str, response_format: dict) -> bool:
    return input_wire_bytes(packet, data, response_format) <= wire_limit(packet.route)


def input_wire_bytes(packet: Packet, data: str, response_format: dict) -> int:
    # Include the structural schema and protocol headroom in the text budget.
    format_bytes = len(json.dumps(response_format, ensure_ascii=False).encode())
    return len((packet.prompt + data).encode()) + format_bytes + 512


def wire_limit(route: ModelRoute) -> int:
    return route.wire_byte_limit or route.input_limit


def context_routes(route: ModelRoute, policy: InputContextPolicy) -> tuple[ModelRoute, ...]:
    resolved = resolve_route(route)
    contract = _FRONTIER_BY_ROUTE.get(_identity(resolved))
    window = contract.context_window if contract else _REVIEWED_CONTEXT_WINDOW[resolved.family]
    if route.input_limit + route.output_limit > window:
        raise ValueError('The committed input and output budgets exceed the reviewed provider context window')
    return (route, *(route.model_copy(update={'input_limit': tier.input_tokens, 'wire_byte_limit': tier.wire_bytes})
                     for tier in policy.tiers if tier.wire_bytes > wire_limit(route)
                     and tier.input_tokens >= route.input_limit
                     and tier.input_tokens + route.output_limit <= window))


class _DuplicateKey(ValueError):
    pass


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    values = dict(pairs)
    if len(pairs) != len(values):
        raise _DuplicateKey
    return values


def _parse_content(content: Any, *, unique_keys: bool) -> tuple[dict, OutputError | None]:
    try:
        answer = json.loads(content, object_pairs_hook=_unique_object if unique_keys else None)
    except _DuplicateKey:
        return {}, 'duplicate_json_key'
    except (ValueError, TypeError):
        return {}, 'invalid_json'
    if not isinstance(answer, dict):
        return {}, 'expected_object'
    return answer, None


def _verify_observation(route: ModelRoute, observation: ProviderResponse) -> None:
    if observation.model != route.model:
        raise RouteObservationError('OpenRouter returned a different model from the committed route', observation)
    if observation.provider is None or observation.provider.casefold() not in _serving_labels(route):
        raise RouteObservationError('OpenRouter serving provider differs from the committed route', observation)
    if ((observation.prompt_tokens or 0) > route.input_limit
            or (observation.completion_tokens or 0) > route.output_limit
            or (observation.usd or Decimal(0)) > route.reservation):
        raise RouteObservationError('OpenRouter usage exceeds the committed envelope', observation)
