"""Case provider boundary with explicit per-request model and routing commitments."""
import json
from decimal import Decimal
from typing import Any, Protocol

import httpx2
from pydantic import Field

from .contracts import Contract, ModelRoute, Qualification, Stage


# Reviewed text-only routes. These envelopes include headroom over listed rates;
# OpenRouter applies the same ceilings to routing so price changes fail closed.
PRICE_POLICY = 'pcg-openrouter-text-v1'
_APPROVED_ROUTES = {
    ('deepseek/deepseek-v4-flash', 'deepinfra', 'deepseek'): ('deepinfra',),
    ('openai/gpt-5-mini', 'openai', 'openai'): ('openai',),
    ('anthropic/claude-haiku-4.5', 'anthropic', 'anthropic'): ('anthropic',),
    ('google/gemini-3.8-flash', 'google-ai-studio', 'google'): ('google ai studio', 'google-ai-studio'),
}
_INPUT_CEILING = Decimal('1.5')
_OUTPUT_CEILING = Decimal('7.5')


def resolve_route(route: ModelRoute) -> ModelRoute:
    _serving_labels(route)
    return route.model_copy(update={'input_usd_per_million': _INPUT_CEILING,
                                    'output_usd_per_million': _OUTPUT_CEILING})


def resolve_qualification(profile: Qualification) -> Qualification:
    return profile.model_copy(update={
        'designer': resolve_route(profile.designer),
        'author': resolve_route(profile.author),
        'adjudicator': resolve_route(profile.adjudicator),
        'seats': tuple(seat.model_copy(update={'route': resolve_route(seat.route)}) for seat in profile.seats),
    })


def _serving_labels(route: ModelRoute) -> tuple[str, ...]:
    labels = _APPROVED_ROUTES.get((route.model, route.provider, route.family))
    if labels is None:
        raise ValueError('Model, serving provider and family must match an approved OpenRouter route')
    return labels


class Packet(Contract):
    stage: Stage
    prompt: str
    payload: dict[str, Any]
    output_schema: dict[str, Any]
    route: ModelRoute


class ProviderResponse(Contract):
    output: dict[str, Any]
    raw_content: str | None = None
    model: str | None = None
    provider: str | None = None
    generation_id: str | None = None
    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    usd: Decimal | None = Field(default=None, ge=0)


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
        data = json.dumps({'documentary_input': packet.payload, 'required_json_schema': packet.output_schema},
                          ensure_ascii=False)
        # A byte budget with protocol headroom bounds ordinary textual inputs conservatively.
        if len((packet.prompt + data).encode()) + 512 > route.input_limit:
            raise ValueError('Case request exceeds its authorized input envelope')
        body = {
            'model': route.model,
            'provider': {
                'only': [route.provider], 'allow_fallbacks': False, 'require_parameters': True,
                'max_price': {'prompt': float(route.input_usd_per_million),
                              'completion': float(route.output_usd_per_million), 'request': 0},
            },
            'messages': [{'role': 'system', 'content': packet.prompt}, {'role': 'user', 'content': data}],
            'response_format': {'type': 'json_object'},
            'max_tokens': route.output_limit,
        }
        if route.temperature is not None:
            body['temperature'] = route.temperature
        response = httpx2.post('https://openrouter.ai/api/v1/chat/completions', json=body,
                               headers={'Authorization': f'Bearer {self._api_key}'},
                               timeout=route.timeout_seconds)
        response.raise_for_status()
        result = response.json()
        usage = result.get('usage') or {}
        content = result['choices'][0]['message']['content']
        try:
            answer = json.loads(content)
        except (ValueError, TypeError):
            answer = None
        observation = ProviderResponse(
            output=answer if isinstance(answer, dict) else {},
            raw_content=content if isinstance(content, str) else None,
            model=result.get('model'), provider=result.get('provider'), generation_id=result.get('id'),
            prompt_tokens=usage.get('prompt_tokens'), completion_tokens=usage.get('completion_tokens'),
            usd=usage.get('cost'),
        )
        _verify_observation(route, observation)
        return observation


def _verify_observation(route: ModelRoute, observation: ProviderResponse) -> None:
    if observation.model != route.model:
        raise RouteObservationError('OpenRouter returned a different model from the committed route', observation)
    if observation.provider is None or observation.provider.casefold() not in _serving_labels(route):
        raise RouteObservationError('OpenRouter serving provider differs from the committed route', observation)
    if ((observation.prompt_tokens or 0) > route.input_limit
            or (observation.completion_tokens or 0) > route.output_limit
            or (observation.usd or Decimal(0)) > route.reservation):
        raise RouteObservationError('OpenRouter usage exceeds the committed envelope', observation)
