from decimal import Decimal
from types import SimpleNamespace

import pytest

from private_client_graph.models.canonical_graph import CanonicalGraph
from private_client_graph.research.agent_designs import HYBRID_RECONCILIATION, get_agent_design
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.evidence_stage import AGENT_PEAK_PRICING
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.workbench.architecture_baseline_api import ArchitectureReferenceRateStage, ArchitectureUnknownUsage
from private_client_graph.workbench.dense_experiment import (
    ARMS, _comparator_bundles, _cost_bounds, _matched_input_savings, _publication, _semantic_settled, _transitions,
)


def test_dense_progression_observes_loss_of_a_published_graph_and_recovery():
    sample = 'v4_A2_fresh_01'
    published = ResearchResult(sample_id=sample, case_id='A2', cohort='fresh',
        graph=CanonicalGraph(entities=[], relationships=[], evidence=[]))
    failed = ResearchResult(sample_id=sample, case_id='A2', cohort='fresh', status='provider_error')
    before = _publication(SimpleNamespace(observations=[SimpleNamespace(sample_id=sample, result=published, status='scored')]))
    after = _publication(SimpleNamespace(observations=[SimpleNamespace(sample_id=sample, result=failed,
        status='provider_failure')]))

    assert _transitions(before, after) == {'newly_unavailable': ['v4_A2'], 'newly_available': [],
        'outcome_transitions': {'v4_A2': ['completed', 'provider_error']}}
    assert _transitions(after, before)['newly_available'] == ['v4_A2']


@pytest.mark.parametrize('missing_side', ['control', 'treatment'])
def test_dense_progression_requires_both_sides_of_every_matched_usage(missing_side):
    control = {'a': {'response': {'usage': {'input_tokens': 100}}},
               'b': {'response': {'usage': {'input_tokens': 200}}}}
    treatment = {'a': {'response': {'usage': {'input_tokens': 80}}},
                 'b': {'response': {'usage': {'input_tokens': 160}}}}
    assert _matched_input_savings(control, treatment) == Decimal('0.2')

    side = control if missing_side == 'control' else treatment
    side['b'] = {'response': {'usage': {}}}
    assert _matched_input_savings(control, treatment) is None
    assert _matched_input_savings(control, treatment, frozenset({'b'})) == Decimal('0.2')


def test_dense_characterization_distinguishes_sealed_judge_failure_from_interruption():
    report = {'state': 'complete_with_failures', 'targets': [{'assessments': [{'status': 'provider_failed'}]}]}
    assert _semantic_settled(report)
    interrupted = {**report, 'targets': [{'assessments': [{'status': 'interrupted'}]}]}
    assert not _semantic_settled(interrupted)


def test_dense_characterization_rejects_a_substituted_same_origin_comparator(monkeypatch, tmp_path):
    arm = ARMS[0]
    exact_control = RunPlan.model_construct(run_id=arm.hybrid, experiment_id='experiment',
        agent_design=get_agent_design(HYBRID_RECONCILIATION).commit(), inputs=[])
    substitute = exact_control.model_copy(update={'run_id': 'different-run'})
    monkeypatch.setattr(Bundle, 'open', lambda path: SimpleNamespace(plan=substitute))

    with pytest.raises(ValueError, match='Sealed hybrid comparator identity'):
        _comparator_bundles(tmp_path, arm, exact_control)


def test_dense_comparison_uses_the_sealed_unknown_usage_ceiling_for_the_control():
    attempt_id = 'v4_x001_fresh_01-reconciliation'
    stage = ArchitectureReferenceRateStage(known_estimated_usd=0, usage_unknown=[ArchitectureUnknownUsage(
        attempt_id=attempt_id, stage='reconciliation', status='provider_error')],
        additional_unknown_usage_peak_bound_usd='0.3244032')
    attempts = {'v4_x001': {'attempt_id': attempt_id, 'status': 'provider_error'}}

    assert _cost_bounds(attempts, AGENT_PEAK_PRICING, stage).upper == Decimal('0.3244032')
    assert _cost_bounds(attempts, AGENT_PEAK_PRICING).upper == Decimal('0.3219456')
    with pytest.raises(ValueError, match='Historical unknown usage differs'):
        _cost_bounds({}, AGENT_PEAK_PRICING, stage)
