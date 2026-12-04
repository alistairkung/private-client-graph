from decimal import Decimal
from types import SimpleNamespace

import pytest

from private_client_graph.models.canonical_graph import CanonicalGraph
from private_client_graph.research.agent_designs import HYBRID_RECONCILIATION, get_agent_design
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.run_plan import ObservationSlot, RunPlan
from private_client_graph.workbench.dense_experiment import (
    ARMS, _comparator_bundles, _matched_input_savings, _publication, _semantic_settled, _transitions,
)


def test_dense_progression_observes_loss_of_a_published_graph_and_recovery():
    sample = 'v4_A2_fresh_01'
    plan = RunPlan.model_construct(planned_slots=[ObservationSlot(observation_id=sample, sample_id=sample,
        case_id='A2', configuration='noop', repetition=1)])
    published = ResearchResult(sample_id=sample, case_id='A2', cohort='fresh',
        graph=CanonicalGraph(entities=[], relationships=[], evidence=[]))
    failed = ResearchResult(sample_id=sample, case_id='A2', cohort='fresh', status='provider_error')
    before = _publication(SimpleNamespace(plan=plan, results=lambda: [published.model_dump()]))
    after = _publication(SimpleNamespace(plan=plan, results=lambda: [failed.model_dump()]))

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
