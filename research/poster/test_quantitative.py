"""Validate population identity and measurement contracts in the A0 export."""
from collections import Counter
import json
from pathlib import Path

import pytest

from quantitative_data import COMPLETENESS, EAF, GRAPH, HYBRID, RECOVERY, RETRIEVAL
from quantitative_tables import inventory

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope='module')
def data():
    return json.loads((HERE / 'quantitative/data/quantitative.json').read_text())


def test_full_roster_uses_m1_arm_means_and_preserves_missing_measurements(data):
    arms = {row['run_id']: row for row in data['architecture']['arms']}
    designs = {row['design_id']: row for row in data['architecture']['designs']}
    assert len(designs) == 14
    for row in designs.values():
        assert row['qualified_conditions'] == 68
        assert row['scores'][GRAPH]['lower'] == pytest.approx(
            sum(arms[key]['qualified_graph']['f1'] for key in row['arms']) / 2)
        assert all(arms[key]['observed_end_to_end_seconds'] is None for key in row['arms'])
    assert EAF not in designs[RECOVERY]['scores']
    for identity in ('hybrid-pruning', 'hybrid-evidence-completeness', RECOVERY, COMPLETENESS):
        assert designs[identity]['reconstructed_seconds'] is None
    assert designs[HYBRID]['uncached_reference_usd'] is None
    assert designs[HYBRID]['cache_aware_cost']['lower'] < designs[HYBRID]['cache_aware_cost']['upper']


def test_focused_pairs_keep_actual_parents_and_q8_verdicts(data):
    arms = {row['run_id']: row for row in data['architecture']['arms']}
    for row in data['reflection']['pairs']:
        assert arms[row['treatment_run_id']]['origin_run_id'] == row['control_run_id']
        if row['design_id'] == RECOVERY:
            assert row['evidence_basis'] == 'exact-only Evidence'
            assert row['scores'][EAF] == {'lower': 0, 'upper': 0}
    for row in data['retrieval']['pairs']:
        assert arms[row['control_run_id']]['design_id'] == HYBRID
        assert row['design_id'] in RETRIEVAL[1:]
        assert row['progression']['outcome'] == 'failed'


def test_successful_u8_uses_two_settled_arms_and_keeps_reviewer_outcome_missing(data):
    standard, dense = data['live_u8']['successful_pair']
    assert [row['arm'] for row in (standard, dense)] == ['standard', 'dense']
    assert dense['exact_reference_citations'] - standard['exact_reference_citations'] == 9
    assert standard['completed_off_peak_usd'] == pytest.approx(.000340548)
    assert dense['completed_off_peak_usd'] == pytest.approx(.008911842)
    assert dense['receipt_discovery_seconds'] == pytest.approx(9.024123)
    assert dense['receipt_discovery_basis'] == 'worker receipt timestamp span'
    assert standard['receipt_extraction_seconds'] < standard['observed_wall_seconds']
    for row in (standard, dense):
        assert row['adjudicated_recovered'] == row['adjudicated_reference'] == 6
        assert row['formal_proof_completion'] is None
        assert row['substantive_usefulness'] is None
        assert row['review_effort'] is None


def test_authoring_and_rsi_preserve_rejected_and_undelivered_outcomes(data):
    authoring = data['authoring']['attempts']
    assert len(authoring) == 16
    assert Counter(row['disposition'] for row in authoring)['admitted'] == 2
    objective, exploratory = [row for row in authoring if row['detailed_report']]
    assert not objective['reached_review_panel']
    assert exploratory['admitted'] and exploratory['goal_status'] == 'incomplete'
    assert exploratory['majority_support'] == 17
    rsi = data['rsi']['trajectory']
    assert len({row['snapshot'] for row in rsi}) == 1
    assessed = [row for row in rsi if 'candidate_score' in row]
    candidate, = assessed
    assert candidate['change']['lower'] == pytest.approx(-.05094262308)
    assert candidate['change']['upper'] == pytest.approx(-.05094262308)
    assert candidate['candidate_delivery']['scored'] == candidate['incumbent_delivery']['scored'] == 31
    assert candidate['scientific_verdict'] == 'refuted'
    assert candidate['delivery_transitions']
    assert 'candidate_score' not in rsi[-1]
    assert all(row.get('promotion_count', 0) == 0 for row in rsi)


def test_editable_table_cells_match_display_precision(data):
    tables = inventory(data)
    assert len(tables) == 9
    for table in tables.values():
        assert len(table.headers) == len(table.widths)
        assert all(len(row) == len(table.headers) for row in table.rows)
    u8 = tables['live-u8/paired_comparison'].rows
    assert u8[1][3:] == ('15/87', '+9', '22.56', '0.008912')


def test_retrieval_tables_focus_on_quality_and_resources(data):
    tables = inventory(data)
    comparison = tables['retrieval/comparison']
    savings = tables['retrieval/whole_provider_savings']
    assert len(comparison.rows) == 4
    assert comparison.headers[-1] == 'Local retrieval\n(s / arm)'
    assert savings.headers == ('Retrieval treatment', 'Arm A saving', 'Arm B saving', 'Equal-arm saving')
    assert [row[0] for row in savings.rows] == ['BM25 Hybrid', 'Dense RAG', 'Lexical–Dense RRF']
