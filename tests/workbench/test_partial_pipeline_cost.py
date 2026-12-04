"""Read-time cost coverage keeps quoted ceilings apart from observed usage."""
from types import SimpleNamespace

import pytest

from private_client_graph.research import fixtures
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v4_run import VerifiedV4Run
from private_client_graph.research.evidence_stage import AGENT_PEAK_PRICING
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.workbench import partial_pipeline_cost as view


def _bundle(tmp_path):
    plan = RunPlan(inputs=fixtures.load_inputs()[:1], pricing=AGENT_PEAK_PRICING)
    return Bundle.create(tmp_path / 'run', plan, task_ledger=tmp_path / 'ledger')


def _attempt(identity, usage=None):
    return {'attempt_id': identity, 'authorization': 'run-first',
            **({'response': {'usage': usage}} if usage is not None else {})}


def test_partial_cost_includes_inherited_subtotal_and_verified_envelope(tmp_path, monkeypatch):
    bundle = _bundle(tmp_path)
    known = _attempt('inherited', {'input_tokens': 1000, 'cached_tokens': 0, 'output_tokens': 100})
    inherited = SimpleNamespace(attempts=[known], pricing=AGENT_PEAK_PRICING)
    retained = VerifiedV4Run(evaluation=None, results={}, predictions={}, origin=inherited)
    monkeypatch.setattr(view, 'accounted_run_attempts', lambda selected: ([_attempt('own')], []))
    monkeypatch.setattr(view, 'read_run_authorization', lambda selected, invocation: {
        'graph_provider_context_tokens': 10000, 'graph_output_tokens': 2000,
    } if invocation == 'first' else {})
    detail = view.describe_partial_pipeline_cost(bundle, retained, None)
    assert detail.model_dump() == {
        'known_subtotal': pytest.approx(.00042), 'currency': 'USD', 'unpriced_attempts': 1,
        'unknown_usage_attempts': 1, 'upper_bound': pytest.approx(.00522), 'basis': 'frozen_rates',
    }


def test_reference_subtotal_has_no_frozen_bound_and_counts_unknown_usage_separately(tmp_path, monkeypatch):
    bundle = _bundle(tmp_path)
    known = _attempt('inherited', {'input_tokens': 1000, 'cached_tokens': 0, 'output_tokens': 100})
    inherited = SimpleNamespace(attempts=[known, _attempt('unknown')], pricing=None)
    retained = VerifiedV4Run(evaluation=None, results={}, predictions={}, origin=inherited)
    monkeypatch.setattr(view, 'accounted_run_attempts', lambda selected: ([], []))
    detail = view.describe_partial_pipeline_cost(bundle, retained, AGENT_PEAK_PRICING)
    assert detail.known_subtotal == pytest.approx(.00042)
    assert detail.unpriced_attempts == detail.unknown_usage_attempts == 1
    assert detail.upper_bound is None
    assert detail.basis == 'reference_rate'

    no_reference = view.describe_partial_pipeline_cost(bundle, retained, None)
    assert no_reference.known_subtotal is None
    assert no_reference.unpriced_attempts == 2
    assert no_reference.unknown_usage_attempts == 1
    assert no_reference.upper_bound is None
