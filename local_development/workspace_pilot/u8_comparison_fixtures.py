"""Substitute HTTP responses without replacing the serialized request boundary."""
import json
from collections.abc import Callable

import httpx

from private_client_graph.research.provider import ModelRequest, ModelResponse


def replay_wire(replay: Callable[..., ModelResponse]) -> Callable[[ModelRequest, httpx.Request], httpx.Response]:
    def respond(request: ModelRequest, wire: httpx.Request) -> httpx.Response:
        fixture_request = request if request.stage != 'extraction' else request.model_copy(update={'stage': 'graph_worker'})
        response = replay(fixture_request, max_output_tokens=8192)
        fixture = response.payload
        if fixture is None:
            raise ValueError('Substituted payload is unavailable')
        if request.stage == 'extraction':
            fixture = {'relationships': fixture['relationships'][:1]}
        tools = json.loads(wire.content).get('tools', [])
        if tools:
            message = {'role': 'assistant', 'content': None, 'tool_calls': [{
                'id': 'fixture-tool-1', 'type': 'function', 'function': {
                    'name': tools[0]['function']['name'], 'arguments': json.dumps(fixture),
                },
            }]}
        else:
            message = {'role': 'assistant', 'content': json.dumps(fixture)}
        return httpx.Response(200, json={
            'id': 'fixture-' + request.stage, 'object': 'chat.completion', 'created': 0, 'model': 'deepseek-flash',
            'system_fingerprint': 'provider-free-fixture',
            'choices': [{'index': 0, 'message': message, 'finish_reason': 'tool_calls' if tools else 'stop'}],
            'usage': {'prompt_tokens': 100, 'completion_tokens': 100, 'total_tokens': 200,
                      'prompt_cache_hit_tokens': 0, 'prompt_cache_miss_tokens': 100,
                      'prompt_tokens_details': {'cached_tokens': 0}},
        })
    return respond
