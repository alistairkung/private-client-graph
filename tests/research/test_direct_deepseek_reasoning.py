from decimal import Decimal

import pytest

from private_client_graph.research.benchmark_v5.providers import ProviderResponse, RouteObservationError
from private_client_graph.research.coordinator.authority import reasoning_charge
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_PROVIDER, DIRECT_ROUTE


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
                                    {'prompt_tokens': 65537}, {'completion_tokens': 32769}])
def test_reject_direct_reasoning_route_or_usage_outside_grant(update):
    response = ProviderResponse(output={}, generation_id='completed', provider=DIRECT_PROVIDER,
                                model=DIRECT_ROUTE.model, prompt_tokens=1000, completion_tokens=100)
    with pytest.raises(RouteObservationError):
        reasoning_charge(DIRECT_ROUTE, response.model_copy(update=update))
