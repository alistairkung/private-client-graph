"""Tests for the poster's deterministic projection and preserved missingness."""
import json
from pathlib import Path

import pytest

from latency import reconstruct
from other_populations import _worker_timing
from sources import Sources

HERE = Path(__file__).resolve().parent


def test_reconstruct_includes_one_local_pass_and_inherited_parallel_time(tmp_path):
    directory = tmp_path / 'run' / 'dense-timings'
    directory.mkdir(parents=True)
    for phase in ('pre_dispatch_verification', 'execution_roster_replay'):
        (directory / f'{phase}.json').write_text(json.dumps({
            'phase': phase, 'wall_seconds': 8,
            'conditions': {'v4_a0': {'passage_encoding_seconds': 2, 'verification_seconds': 8}},
        }))
    graph = {'incremental': {'provider_seconds': 7}, 'reconciliation': {'provider_seconds': 4, 'attempts': 1},
             'inherited_extraction': {'provider_seconds': 18}, 'parallel_pair_seconds': 10,
             'evidence_assessment': {'attempts': 1, 'provider_seconds': 3}, 'full_pipeline_seconds': 18}
    result = reconstruct(graph, 'dense-hybrid-reconciliation', directory.parent, Sources(tmp_path))
    assert result['seconds'] == 17
    assert result['stages']['parallel_discovery'] == 10
    assert result['stages']['retrieval'] == 2
    assert result['stages']['local_graph'] == 1
    assert result['observed_end_to_end_seconds'] is None
    assert result['research_retrieval_phase_wall_seconds'] == {'execution_roster_replay': [8]}
    (directory / 'pre_dispatch_verification.json').unlink()
    result = reconstruct(graph, 'dense-hybrid-reconciliation', directory.parent, Sources(tmp_path))
    assert result['seconds'] is None


def test_worker_elapsed_uses_timestamp_span_or_longest_concurrent_call():
    workers = [
        {'started_at': '2026-12-04T14:00:00+00:00', 'ended_at': '2026-12-04T14:00:05+00:00',
         'provider_elapsed_seconds': 5},
        {'started_at': '2026-12-04T14:00:01+00:00', 'ended_at': '2026-12-04T14:00:07+00:00',
         'provider_elapsed_seconds': 6},
    ]
    assert _worker_timing(workers) == (7, 'worker receipt timestamp span')
    assert _worker_timing([{'provider_elapsed_seconds': row['provider_elapsed_seconds']} for row in workers]) == (
        6, 'longest paired provider call (component proxy)')
    assert _worker_timing([workers[0], {}]) == (None, None)


def test_export_reconciles_graph_delivery_and_preserves_three_populations():
    data = json.loads((HERE / 'data/poster.json').read_text())
    v4, v5, u8 = data['benchmark_v4'], data['benchmark_v5'], data['live_u8']
    assert len(v4['arms']) == len(v4['designs']) * 2
    for arm in v4['arms']:
        cases = [row for row in v4['conditions'] if row['run_id'] == arm['run_id']]
        qualified = [row for row in cases if row['scope'] == 'qualified']
        assert len(qualified) == arm['qualified_graph']['inputs']
        assert sum(row['published'] for row in qualified) == arm['qualified_graph']['valid_graphs']
        assert len(cases) == len(qualified) + 1
        assert arm['timing']['observed_end_to_end_seconds'] is None
        for bound in arm['metrics'].values():
            assert 0 <= bound['lower'] <= bound['upper'] <= 1

    failed, = [row for row in u8['arms'] if not row['completed']]
    assert failed['exact_reference_citations'] is None
    assert failed['completed_off_peak_usd'] is None
    assert failed['attempted_off_peak_usd'] > 0
    assert len({row['source_digest'] for row in u8['arms']}) == 1
    assert all(row.get('promotions') == 0 for row in v5['rsi_trajectory'])


def test_sources_rejects_wrong_commitment(tmp_path):
    path = tmp_path / 'artifact.json'
    path.write_text('{}')
    with pytest.raises(ValueError, match='digest differs'):
        Sources(tmp_path).read(path, '0' * 64)
