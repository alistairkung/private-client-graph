"""Case provider boundary with explicit per-request model and routing commitments."""
import json
from decimal import Decimal
from typing import Any, Protocol

import httpx2
from pydantic import Field

from .contracts import Contract, ModelRoute, Stage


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


class CaseProvider(Protocol):
    def __call__(self, packet: Packet) -> ProviderResponse: ...


class OpenRouter:
    def __init__(self, api_key: str):
        if not api_key:
            raise ValueError('OpenRouter credentials are required for authorized live execution')
        self._api_key = api_key

    def __call__(self, packet: Packet) -> ProviderResponse:
        route = packet.route
        data = json.dumps({'documentary_input': packet.payload, 'required_json_schema': packet.output_schema},
                          ensure_ascii=False)
        # A byte budget with protocol headroom bounds ordinary textual inputs conservatively.
        if len((packet.prompt + data).encode()) + 512 > route.input_limit:
            raise ValueError('Case request exceeds its authorized input envelope')
        body = {
            'model': route.model,
            'provider': {'only': [route.provider], 'allow_fallbacks': False, 'require_parameters': True},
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
        if result['model'] != route.model:
            raise ValueError('OpenRouter returned a different model from the committed route')
        content = result['choices'][0]['message']['content']
        try:
            answer = json.loads(content)
        except (ValueError, TypeError):
            answer = None
        return ProviderResponse(output=answer if isinstance(answer, dict) else {},
                                raw_content=content if isinstance(content, str) else None, model=result['model'], provider=result.get('provider'),
                                generation_id=result['id'], prompt_tokens=usage.get('prompt_tokens'),
                                completion_tokens=usage.get('completion_tokens'), usd=usage.get('cost'))
