"""Native Evidence resource routing shared by Case and diagnostic execution."""
from collections.abc import Callable
from copy import deepcopy
from typing import Literal

import httpx2
from pydantic import BaseModel

from .contracts import Adjudication, Contract, ModelRoute, Triage
from .providers import (OpenRouter, Packet, ProviderResponse, _parse_content, _verify_observation,
                        input_fits, packet_wire_input, resolve_route)
from .remediation import OutputContractFailure, portable_schema, validate_stage_output

MODEL = 'google/gemini-3.8-flash'
PROVIDER = 'google-ai-studio'


class EvidenceResourcePolicy(Contract):
    version: Literal['pcg-v5-evidence-resources-v1'] = 'pcg-v5-evidence-resources-v1'
    reasoning_effort: Literal['low'] = 'low'
    adjudication: tuple[int, int] = (32_768, 65_536)
    triage: tuple[int, int] = (16_384, 32_768)


EVIDENCE_POLICY = EvidenceResourcePolicy()


class EvidencePacket(Packet):
    reasoning_effort: Literal['low']


class EvidenceOpenRouter(OpenRouter):
    """Use the versioned native wire format without changing archived Case packets."""

    def __call__(self, packet: Packet) -> ProviderResponse:
        if (not isinstance(packet, EvidencePacket) or packet.stage not in {'adjudicate', 'triage'}
                or packet.response_mode != 'json_schema' or packet.route.model != MODEL
                or packet.route.provider != PROVIDER or resolve_route(packet.route) != packet.route):
            raise ValueError('A native Evidence packet on the committed Gemini route is required')
        route = packet.route
        content, format_ = packet_wire_input(packet)
        if not input_fits(packet, content, format_):
            raise ValueError('Evidence request exceeds its committed input envelope')
        payload = {
            'model': route.model,
            'provider': {'only': [route.provider], 'allow_fallbacks': False, 'require_parameters': True,
                         'max_price': {'prompt': float(route.input_usd_per_million),
                                       'completion': float(route.output_usd_per_million), 'request': 0}},
            'messages': [{'role': 'system', 'content': packet.prompt}, {'role': 'user', 'content': content}],
            'response_format': format_, 'max_tokens': route.output_limit,
            'reasoning': {'effort': packet.reasoning_effort, 'exclude': True},
            'plugins': [{'id': 'response-healing', 'enabled': False}, {'id': 'web', 'enabled': False}],
        }
        if route.temperature is not None:
            payload['temperature'] = route.temperature
        response = httpx2.post('https://openrouter.ai/api/v1/chat/completions', json=payload,
                               headers=self._headers(), timeout=route.timeout_seconds)
        response.raise_for_status()
        result = response.json()
        usage = result.get('usage') or {}
        choice = (result.get('choices') or [{}])[0]
        raw = (choice.get('message') or {}).get('content')
        output, error = _parse_content(raw, unique_keys=True)
        observation = ProviderResponse(
            output=output, output_error=error, raw_content=raw if isinstance(raw, str) else None,
            model=result.get('model'), provider=result.get('provider'), generation_id=result.get('id'),
            prompt_tokens=usage.get('prompt_tokens'), completion_tokens=usage.get('completion_tokens'),
            reasoning_tokens=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
            usd=usage.get('cost'), finish_reason=choice.get('finish_reason'), native_finish_reason=choice.get('native_finish_reason'),
        )
        _verify_observation(route, observation)
        return observation


class CaseOpenRouter(EvidenceOpenRouter):
    def __call__(self, packet: Packet) -> ProviderResponse:
        if isinstance(packet, EvidencePacket):
            return super().__call__(packet)
        return OpenRouter.__call__(self, packet)


def native_evidence_route(route: ModelRoute) -> bool:
    return (route.model, route.provider, route.family) == (MODEL, PROVIDER, 'google')


def _truncated(response: ProviderResponse) -> bool:
    return (response.finish_reason == 'length'
            or response.finish_reason in {None, 'stop'} and response.native_finish_reason == 'MAX_TOKENS')


def attempt_evidence(slot: str, packet: Packet, send: Callable[[str, Packet], ProviderResponse],
                     retain: Callable[[str, dict], None], *, managed_context: bool = False,
                     allow_escalation: bool = True, contract: type[BaseModel] | None = None) -> ProviderResponse:
    caps: tuple[int, ...]
    if packet.stage == 'adjudicate':
        contract = contract or Adjudication
        caps = EVIDENCE_POLICY.adjudication
    elif packet.stage == 'triage':
        contract = contract or Triage
        caps = EVIDENCE_POLICY.triage
    else:
        raise ValueError('Only adjudication and triage may dispatch in Evidence continuation')
    if not allow_escalation:
        caps = caps[:1]
    schema = deepcopy(contract.model_json_schema())
    portable_schema(schema, explicit_fields=True)
    prompt = packet.prompt + '\nReturn the required JSON object directly. Use concise reasons and preserve all required judgments and evidence.'
    for index, output_limit in enumerate(caps, 1):
        route = packet.route.model_copy(update={'output_limit': output_limit})
        native = EvidencePacket(stage=packet.stage, prompt=prompt, payload=packet.payload,
                                output_schema=schema, route=route, response_mode='json_schema',
                                reasoning_effort=EVIDENCE_POLICY.reasoning_effort)
        if not managed_context and not input_fits(native, *packet_wire_input(native)):
            raise OutputContractFailure('Evidence packet exceeds the committed input envelope', retryable=False)
        attempt = f'{slot}-tier-{index}'
        response = send(attempt, native)
        truncated = _truncated(response)
        retain(f'{attempt}.resource-decision.json', {
            'output_limit': output_limit, 'finish_reason': response.finish_reason,
            'native_finish_reason': response.native_finish_reason, 'truncated': truncated,
            'next_output_limit': caps[index] if truncated and index < len(caps) else None,
        })
        if not truncated:
            validate_stage_output(response, contract)
            return response
    raise OutputContractFailure(f'{packet.stage} exceeded the final committed output tier', retryable=False)
