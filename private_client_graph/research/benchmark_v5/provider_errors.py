"""Retain a safe projection of OpenRouter HTTP errors."""
import json
import re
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


def http_error_diagnostics(error: httpx2.HTTPStatusError) -> dict:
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
    return {**diagnostic, 'body': 'json', **_error_fields(body), **_routing_fields(body)}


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
