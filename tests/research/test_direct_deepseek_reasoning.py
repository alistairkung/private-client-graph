from decimal import Decimal

import pytest

from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse, RouteObservationError
from private_client_graph.research.benchmark_v5.storage import put_record
from private_client_graph.research.coordinator.authority import reasoning_charge
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_PROVIDER, DIRECT_ROUTE, with_previous_tool


def test_direct_reasoning_release_requires_evidenced_cache_hits_and_complete_usage():
    result = ProviderResponse(output={}, generation_id='completed', provider=DIRECT_PROVIDER, model=DIRECT_ROUTE.model,
                              prompt_tokens=1000, completion_tokens=100, reasoning_tokens=90,
                              cached_prompt_tokens=700, uncached_prompt_tokens=300)
    assert reasoning_charge(DIRECT_ROUTE, result).usd == Decimal('0.0008228')
    unverified_cache = result.model_copy(update={'uncached_prompt_tokens': 301})
    assert reasoning_charge(DIRECT_ROUTE, unverified_cache).usd == Decimal('0.001716')
    missing_meter = result.model_copy(update={'completion_tokens': None})
    assert reasoning_charge(DIRECT_ROUTE, missing_meter).usd == DIRECT_ROUTE.reservation


@pytest.mark.parametrize('update', [{'model': 'deepseek-flash'}, {'reasoning_tokens': 101},
                                    {'prompt_tokens': 131073}, {'completion_tokens': 32769}])
def test_reject_direct_reasoning_route_or_usage_outside_grant(update):
    response = ProviderResponse(output={}, generation_id='completed', provider=DIRECT_PROVIDER,
                                model=DIRECT_ROUTE.model, prompt_tokens=1000, completion_tokens=100)
    with pytest.raises(RouteObservationError):
        reasoning_charge(DIRECT_ROUTE, response.model_copy(update=update))


def test_new_conversation_when_complete_history_exceeds_the_bound(tmp_path):
    prior = tmp_path / '000000'
    current = tmp_path / '000001'
    packet = Packet(stage='coordinate', prompt='Select an approved tool.', route=DIRECT_ROUTE,
                    payload={'last_tool_result': 'Prepared observation'}, output_schema={})
    reply = ProviderResponse(output={}, reasoning_content='a' * DIRECT_ROUTE.input_limit, tool_calls=[
        {'id': 'completed-call', 'type': 'function',
         'function': {'name': 'inspect_document', 'arguments': '{}'}},
    ])
    put_record(prior / 'request.json', packet.model_dump(mode='json'))
    put_record(prior / 'response.json', reply.model_dump(mode='json'))
    previous = {'status': 'accepted', 'tool': 'inspect_document'}
    assert with_previous_tool(packet, current, previous) == packet
