"""Provider-free boundary cases for the bound GPT-5.5 decision rules."""

from fractions import Fraction

import pytest

from private_client_graph.research.coordinator.standalone_execution import (
    _cohort_states, _decision, _preservation, _proof_diagnostics, _signal, retained_round,
)


@pytest.mark.parametrize(('delta', 'expected'), [
    ('-0.001001', 'disconfirm_range'), ('-0.001', 'disconfirm_range'), ('-0.000999', 'between'),
    ('0.009999', 'between'), ('0.01', 'support_range'), ('0.010001', 'support_range'),
])
def test_graph_thresholds_resolve_decimal_boundaries(delta, expected):
    plan = retained_round()
    assert _signal(Fraction(delta), Fraction(str(plan.outcome.support_at_least)),
                   Fraction(str(plan.outcome.disconfirm_at_most))) == expected


def group(*pairs):
    return [{'parent_false_positive_edges': list(range(opportunities)),
             'rate': str(Fraction(removed, opportunities)) if opportunities else None}
            if opportunities is not None else {'parent_false_positive_edges': None, 'rate': None}
            for removed, opportunities in pairs]


@pytest.mark.parametrize(('removed', 'expected'), [
    (49, 'disconfirm_range'), (50, 'disconfirm_range'), (51, 'between'),
    (59, 'between'), (60, 'support_range'), (61, 'support_range'),
])
def test_cohort_thresholds_resolve_decimal_boundaries(removed, expected):
    states, _, _ = _cohort_states(group((removed, 100), (removed, 100)),
                                  group((50, 100), (50, 100)), comparable=True)
    assert states['cohort_signal'] == expected


@pytest.mark.parametrize(('opportunities', 'expected'), [(101, 'below'), (100, 'at'), (99, 'above')])
def test_opportunity_imbalance_is_inclusive_at_two(opportunities, expected):
    states, _, _ = _cohort_states(group((150, 200), (150, 200)),
                                  group((1, opportunities), (1, opportunities)), comparable=True)
    assert states['imbalance'] == expected


@pytest.mark.parametrize(('mechanism', 'controls', 'expected'), [
    (((0, 0), (1, 1)), ((1, 1), (1, 1)), ('one_zero', 'both_positive')),
    (((1, 1), (1, 1)), ((0, 0), (1, 1)), ('both_positive', 'one_zero')),
    (((0, 0), (0, 0)), ((1, 1), (1, 1)), ('both_zero', 'both_positive')),
    (((1, 1), (1, 1)), ((0, 0), (0, 0)), ('both_positive', 'both_zero')),
    (((0, 0), (0, 0)), ((0, 0), (0, 0)), ('both_zero', 'both_zero')),
    (((0, None), (1, 1)), ((1, 1), (1, 1)), ('unmeasured', 'both_positive')),
])
def test_zero_and_unknown_opportunities_are_distinct(mechanism, controls, expected):
    states, imbalance, delta = _cohort_states(group(*mechanism), group(*controls), comparable=True)
    assert (states['mechanism_opportunity'], states['control_opportunity']) == expected
    assert imbalance is delta is None and states['cohort_signal'] == 'undefined'


def test_each_history_has_equal_weight_even_when_pooling_would_reverse_the_sign():
    _, _, delta = _cohort_states(group((6, 6), (3, 10)), group((5, 8), (5, 8)), comparable=True)
    assert delta == Fraction(1, 40)
    assert Fraction(9, 16) - Fraction(10, 16) < 0


@pytest.mark.parametrize(('overrides', 'expected'), [
    ({}, ('supports', 'supports')),
    ({'preservation': 'breach', 'lineage': 'invalid_or_unverified'}, ('invalid_lineage', 'inconclusive')),
    ({'preservation': 'breach', 'enrollment': 'incomplete'}, ('incomplete_enrollment', 'inconclusive')),
    ({'preservation': 'breach', 'formal_evidence': 'withheld_or_insufficient', 'paired_delivery': 'incomplete'},
     ('preservation_breach', 'disconfirms')),
    ({'graph_signal': 'disconfirm_range', 'paired_delivery': 'incomplete'}, ('graph_disconfirmation', 'disconfirms')),
    ({'paired_delivery': 'incomplete'}, ('paired_delivery_incomplete_no_prior_breach', 'inconclusive')),
    ({'formal_evidence': 'withheld_or_insufficient'}, ('formal_evidence_not_comparable', 'inconclusive')),
    ({'imbalance': 'above', 'cohort_signal': 'disconfirm_range'}, ('imbalance_above_boundary', 'inconclusive')),
    ({'cohort_signal': 'disconfirm_range'}, ('cohort_disconfirmation', 'disconfirms')),
])
def test_authored_precedence_resolves_overlapping_outcomes(overrides, expected):
    states = {'enrollment': 'complete', 'lineage': 'valid', 'paired_delivery': 'complete',
              'formal_evidence': 'comparable', 'preservation': 'met', 'mechanism_opportunity': 'both_positive',
              'control_opportunity': 'both_positive', 'imbalance': 'at', 'cohort_signal': 'support_range',
              'graph_signal': 'support_range'} | overrides
    result = _decision(retained_round(), states)
    assert (result['rule'], result['verdict']) == expected


def test_proof_degradation_uncertainty_and_supported_edge_losses_are_separate():
    edge = ['Mary Rose', 'trustee_of', 'Alder Trust']
    before = {'edge': edge, 'target_id': 'proof', 'coverage_bounds': {'lower': 1, 'upper': 1, 'determinate': True}}
    degraded = before | {'coverage_bounds': {'lower': 0, 'upper': 0, 'determinate': True}}
    unresolved = before | {'coverage_bounds': {'lower': 0, 'upper': 1, 'determinate': False}}
    assert _proof_diagnostics({'baseline_proofs': [before], 'treatment_proofs': [degraded]}, []) == (['proof'], [])
    assert _proof_diagnostics({'baseline_proofs': [before], 'treatment_proofs': [unresolved]}, []) == ([], ['proof'])
    assert _proof_diagnostics({'baseline_proofs': [before], 'treatment_proofs': [degraded]}, [edge]) == ([], [])
    assert _preservation([{'supported_edge_removals': [edge], 'new_unavailable': False}], {}, paired=False) == 'breach'
    assert _preservation([{'supported_edge_removals': None, 'new_unavailable': True}], {}, paired=False) == 'breach'
    assert _preservation([], {'lower': -0.1, 'upper': 0.1}, paired=True) == 'unknown'
