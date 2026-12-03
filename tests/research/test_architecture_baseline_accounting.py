from decimal import Decimal
from pathlib import Path
import runpy

from private_client_graph.research.provider import ModelResponse, TokenUsage
from private_client_graph.research.semantic_evidence.assessment import Receipt

ACCOUNTING = runpy.run_path(str(Path(__file__).resolve().parents[2]
    / 'research/results/benchmark-v4-architecture-baseline/consolidate.py'))['accounting']


def test_unknown_usage_retains_full_slot_bound():
    response = ModelResponse(usage=TokenUsage(input_tokens=100, output_tokens=20, cached_tokens=25))
    known = Receipt(request_sha256='fixture', latency_seconds=1, response=response)
    unknown = Receipt(request_sha256='second-fixture', latency_seconds=2, provider_error='ConnectionError')
    result = ACCOUNTING(2, [known, unknown])
    assert result['sealed_attempts'] == 2
    assert result['unknown_usage'] == 1
    assert result['tokens'] == {'input_tokens': 100, 'output_tokens': 20, 'cached_tokens': 25}
    assert result['provider_seconds'] == 3
    assert Decimal(result['estimated_peak_usd']) == Decimal('0.00017930')
    assert result['bound_usd'] == '0.0318912'


def test_provider_envelope_violation_retains_reported_cost_for_integrity_review():
    response = ModelResponse(usage=TokenUsage(input_tokens=12_001, output_tokens=4_001))
    result = ACCOUNTING(1, [Receipt(request_sha256='fixture', latency_seconds=1, response=response)])
    assert result['unknown_usage'] == 0
    assert result['bound_usd'] == '0.03168528'
