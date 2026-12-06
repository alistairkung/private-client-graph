"""Retain a safe projection of OpenRouter HTTP errors."""
import json
import re
from email.utils import parsedate_to_datetime
from math import ceil
from typing import TypeGuard

import httpx2


_MAX_ERROR_BYTES = 16_384
_REQUEST_ID = re.compile(r'(?:req[-_]|gen-|chatcmpl-)[A-Za-z0-9_-]{1,96}|[a-fA-F0-9-]{36}')
_RAY_ID = re.compile(r'[a-fA-F0-9]{16,32}-[A-Z]{3}')
_ERROR_TYPES = frozenset({
    'authentication', 'authorization', 'access_denied', 'bad_gateway', 'content_filter', 'invalid_request',
    'invalid_prompt', 'model_not_found', 'no_available_providers', 'not_found', 'overloaded',
    'payment_required', 'precondition_failed', 'provider_error', 'rate_limit_exceeded', 'server',
    'service_unavailable', 'timeout', 'unsupported_parameter',
})
_NO_ENDPOINT = ('no endpoints found', 'no endpoints support', 'no available providers')
_LIMIT_SOURCES = frozenset({'openrouter_free_tier_per_minute', 'openrouter_free_tier_daily',
                            'openrouter_in_flight_budget', 'upstream_provider_shared_pool'})
_PROVIDER_NAMES = frozenset({'deepinfra', 'openai', 'anthropic', 'google ai studio'})
_NON_TRANSIENT_LIMIT = re.compile(r'quota|bill(?:ing|ed)|spend|credits?|balance|payment|daily|monthly|'
                                  r'insufficient|hard.limit|permission|access.denied|rate.limit.*(?:day|month)')
_CASE_ENDPOINT = 'https://openrouter.ai/api/v1/chat/completions'
_GENERATION_EVIDENCE = re.compile(r'(?i)\b(?:gen-|chatcmpl-)[\w-]+|"(?:choices|usage|generation_id)"\s*:')
MAX_RATE_LIMIT_DELAY = 60


def rate_limit_retry_delay(diagnostic: dict) -> int | None:
    if diagnostic.get('rate_limit_rejection') != 'eligible_with_retry_after':
        return None
    delay = diagnostic.get('retry_after_seconds')
    if delay is not None:
        return delay if delay <= MAX_RATE_LIMIT_DELAY else None
    # OpenRouter identifies this upstream capacity rejection even without a reset header.
    if not diagnostic.get('retry_after_present') and diagnostic.get('limit_source') == 'upstream_provider_shared_pool':
        return 15
    return None


def http_error_diagnostics(error: httpx2.HTTPStatusError, *, observed_at: float) -> dict:
    """Never copy arbitrary messages, metadata, input, or headers into the journal."""
    response = error.response
    secret = error.request.headers.get('authorization', '').removeprefix('Bearer ')
    ids: dict[str, str] = {}
    for name in ('x-request-id', 'x-openrouter-request-id', 'cf-ray'):
        pattern = _RAY_ID if name == 'cf-ray' else _REQUEST_ID
        value = response.headers.get(name, '')
        if _public_id(value, pattern, secret):
            ids[name] = value
    diagnostic: dict = {'http_status': response.status_code, 'request_ids': ids}
    retry_after = response.headers.get('retry-after')
    if retry_after is not None:
        diagnostic['retry_after_present'] = True
        delay = _retry_after_seconds(retry_after, observed_at)
        if delay is not None:
            diagnostic['retry_after_seconds'] = delay
    try:
        content = response.content
    except httpx2.ResponseNotRead:
        return {**diagnostic, 'body': 'unread'}
    if len(content) > _MAX_ERROR_BYTES:
        return {**diagnostic, 'body': 'oversize'}
    try:
        body = json.loads(content)
    except (ValueError, RecursionError):
        return {**diagnostic, 'body': 'non_json'}
    if not isinstance(body, dict):
        return {**diagnostic, 'body': 'non_object'}

    for name in ('id', 'request_id'):
        identifier = body.get(name)
        if _public_id(identifier, _REQUEST_ID, secret):
            ids[name] = identifier
    return {**diagnostic, 'body': 'json', **_error_fields(body), **_routing_fields(body),
            **_rate_limit_fields(error, body, ids)}


def _retry_after_seconds(value: str, observed_at: float) -> int | None:
    value = value.strip()
    if re.fullmatch(r'[0-9]{1,9}', value):
        return int(value)
    if len(value) > 64:
        return None
    try:
        date = parsedate_to_datetime(value)
        return max(0, ceil(date.timestamp() - observed_at)) if date.tzinfo else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _rate_limit_fields(error: httpx2.HTTPStatusError, body: dict, ids: dict[str, str]) -> dict:
    if error.response.status_code != 429 or str(error.request.url) != _CASE_ENDPOINT:
        return {}
    payload = body.get('error')
    identity = body.get('id')
    if (not isinstance(payload, dict) or payload.get('code') != 429 or body.get('choices') or body.get('usage')
            or isinstance(identity, str) and _GENERATION_EVIDENCE.search(identity)
            or any(_GENERATION_EVIDENCE.search(value) for value in ids.values())):
        return {}
    # Use the provider text only to rule out recovery. It may contain customer data.
    details = [payload.get('message')]
    metadata = payload.get('metadata')
    if isinstance(metadata, dict):
        raw = metadata.get('raw')
        if raw is not None and (not isinstance(raw, str) or _GENERATION_EVIDENCE.search(raw)):
            return {}
        details.extend(metadata.get(key) for key in ('raw', 'error_type', 'provider_code', 'limit_source', 'reason'))
    blocked = any(isinstance(value, str) and _NON_TRANSIENT_LIMIT.search(value.casefold()) for value in details)
    return {'rate_limit_rejection': 'blocked' if blocked else 'eligible_with_retry_after'}


def _public_id(value: object, pattern: re.Pattern[str], secret: str) -> TypeGuard[str]:
    return (isinstance(value, str) and len(value) <= 128 and bool(pattern.fullmatch(value))
            and (not secret or secret not in value))


def _error_fields(body: dict) -> dict:
    error = body.get('error')
    if not isinstance(error, dict):
        return {}
    data: dict[str, int | str] = {}
    code = error.get('code')
    if type(code) is int and 100 <= code <= 599:
        data['code'] = code
    metadata = error.get('metadata')
    if isinstance(metadata, dict):
        for key in ('error_type', 'provider_code'):
            value = metadata.get(key)
            if isinstance(value, str) and value in _ERROR_TYPES:
                data[key] = value
        limit_source = metadata.get('limit_source')
        if isinstance(limit_source, str) and limit_source in _LIMIT_SOURCES:
            data['limit_source'] = limit_source
        provider = metadata.get('provider_name')
        if isinstance(provider, str) and provider.casefold() in _PROVIDER_NAMES:
            data['provider_name'] = provider.casefold()
    message = error.get('message')
    if isinstance(message, str):
        text = message.casefold()
        if any(phrase in text for phrase in _NO_ENDPOINT):
            data['category'] = 'no_eligible_endpoint'
        elif 'tool_choice' in text and 'thinking mode' in text:
            data['category'] = 'unsupported_tool_choice'
    return data


def _routing_fields(body: dict) -> dict:
    metadata = body.get('openrouter_metadata')
    endpoints = metadata.get('endpoints') if isinstance(metadata, dict) else None
    if not isinstance(endpoints, dict):
        return {}
    data = {}
    total = endpoints.get('total')
    if type(total) is int and 0 <= total <= 10_000:
        data['total'] = total
    for key in ('available', 'excluded'):
        rows = endpoints.get(key)
        if isinstance(rows, list):
            data[key] = len(rows)
    if isinstance(endpoints.get('available'), list):
        selected = sum(isinstance(row, dict) and row.get('selected') is True for row in endpoints['available'])
        if selected:
            data['selected'] = selected
    return {'routing': data} if data else {}
