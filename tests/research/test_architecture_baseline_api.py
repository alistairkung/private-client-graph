"""Read-only delivery of the sealed Benchmark v4 architecture campaign."""
import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from private_client_graph.research.artifacts import benchmark_v4_scoring_digest, benchmark_v4_scoring_identity
from private_client_graph.research.agent_designs import EVIDENCE_RECOVERY, agent_design_catalogue, get_agent_design
from private_client_graph.research.benchmark_v4 import load_roster
from private_client_graph.research.evidence_stage import PAIR_EVIDENCE_CONTRACT, RELIABILITY_POLICY
from private_client_graph.workbench.api import create_app
from private_client_graph.workbench.architecture_baseline_api import (
    APPROVED_PROMPT_SHA256, BASELINE_DESIGNS, ArchitectureBaselineRow, ArchitectureLeaderboard, read_architecture_baseline,
)
from private_client_graph.workbench.dense_leaderboard import append_dense_characterization


URL = '/api/research/v2/benchmark-v4/architecture-baseline'


def _capsule(directory: Path, report: dict | None = None) -> None:
    directory.mkdir(mode=0o700)
    roster = load_roster()
    matrix_sha256 = 'a' * 64
    report = report or {
        'state': 'complete',
        'evaluation': {
            'contract': PAIR_EVIDENCE_CONTRACT,
            'policy': RELIABILITY_POLICY,
            'prompt_sha256': APPROVED_PROMPT_SHA256,
            'roster_sha256': roster.sha256,
            'qualified_reference_sha256': roster.definition.qualified.private_register_sha256,
            'scorer_sha256': benchmark_v4_scoring_identity(benchmark_v4_scoring_digest()),
        },
        'roster': {
            'qualified_conditions': 34,
            'formal_targets': 71,
            'multi_source_targets': 30,
            'u8': 'U8',
        },
        'rows': _rows(),
        'campaign': {
            'reserved_attempts': 232,
            'maximum_attempts': 232,
            'bound_usd': '7.34976',
            'authorized_usd': '7.34976',
            'stop': None,
            'matrix_sha256': matrix_sha256,
            'unique_reused_prior': 223,
            'retained_unresolved_prior': 1,
            'upstream_attempts': 0,
            'automatic_retries': 0,
        },
        'comparisons': [],
    }
    raw = json.dumps(report, sort_keys=True, separators=(',', ':')).encode()
    (directory / 'consolidated-results.json').write_bytes(raw)
    (directory / 'consolidated-results-sha256.json').write_text(json.dumps(hashlib.sha256(raw).hexdigest()))
    (directory / 'campaign-authority.json').write_text(json.dumps({
        'approval': 'approved-baseline-campaign',
        'matrix_sha256': matrix_sha256,
        'maximum_attempts': report['campaign']['maximum_attempts'],
        'maximum_usd': report['campaign']['authorized_usd'],
    }))
    for path in directory.iterdir():
        path.chmod(0o600)


def _row(run_id: str = 'run-a', arm: str = 'A', architecture: str = 'extractor-v1',
         label: str = 'Hackathon Baseline', version: int = 1) -> dict:
    stage = {
        'attempts': 1,
        'estimated_cost': 0.01,
        'currency': 'USD',
        'unpriced_attempts': 0,
        'tokens': {'input_tokens': 20, 'output_tokens': 5, 'cached_tokens': 2},
        'provider_seconds': 1.5,
    }
    return {
        'architecture': architecture,
        'label': label,
        'version': version,
        'arm': arm,
        'run_id': run_id,
        'qualified_graph': {
            'inputs': 34,
            'valid_graphs': 32,
            'without_graph': 2,
            'exact_graphs': 1,
            'counts': {'tp': 3, 'fp': 0, 'fn': 1},
            'precision': 1.0,
            'recall': 0.75,
            'f1': 0.8571428571428571,
            'outcomes': {'scored': 32, 'validation_failure': 2},
        },
        'u8': {
            'outcome': 'scored',
            'f1': 1.0,
            'matched_citations': 6,
            'reference_citations': 6,
        },
        'semantic': {
            'state': 'complete_with_failures',
            'score_bounds': {
                key: {'lower': 0.5, 'upper': 0.75, 'determinate': False}
                for key in ('evidence_support', 'proof_completion', 'multi_source_coverage',
                            'evidence_adjusted_f1')
            },
            'warnings': [{
                'comparison_id': 'pair-a', 'condition': 'A0', 'status': 'provider_failed',
                'message': 'The sealed judgment is unavailable.',
            }],
            'campaign_stop': None,
        },
        'operations': {
            'graph': {
                'origin_run_id': None,
                'incremental': stage,
                'inherited_extraction': None,
                'full_pipeline': stage,
                'full_pipeline_seconds': 1.5,
            },
            'judge': {
                'reserved_attempts': 2,
                'sealed_attempts': 1,
                'unknown_usage': 1,
                'tokens': {'input_tokens': 120, 'output_tokens': 15, 'cached_tokens': 12},
                'provider_seconds': 4.0,
                'estimated_peak_usd': '0.0002',
                'known_uncached_peak_usd': '0.0002',
                'bound_usd': '0.03188',
            },
            'reference_rate_cost': {
                'incremental': {
                    'known_estimated_usd': 0.01,
                    'usage_unknown': [],
                },
                'inherited': {
                    'known_estimated_usd': 0.0,
                    'usage_unknown': [],
                },
            },
        },
        'matters': _matters(),
    }


def _app_for(monkeypatch, tmp_path, capsule: Path | None) -> TestClient:
    custody = tmp_path / 'custody'
    custody.mkdir(mode=0o700)
    artifacts = tmp_path / 'artifacts'
    artifacts.mkdir(mode=0o700)
    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(custody))
    monkeypatch.setenv('PCG_RESEARCH_ARTIFACTS', str(artifacts))
    if capsule is None:
        monkeypatch.delenv('PCG_BENCHMARK_V4_ARCHITECTURE_BASELINE', raising=False)
    else:
        monkeypatch.setenv('PCG_BENCHMARK_V4_ARCHITECTURE_BASELINE', str(capsule))
    return TestClient(create_app(show_exploratory=False), client=('127.0.0.1', 50000))


def test_private_route_serves_typed_sealed_architecture_baseline(monkeypatch, tmp_path):
    capsule = tmp_path / 'capsule'
    _capsule(capsule)
    read_architecture_baseline(capsule)
    client = _app_for(monkeypatch, tmp_path, capsule)

    response = client.get(URL)

    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    report = response.json()
    assert report['state'] == 'complete'
    assert report['evaluation']['contract'] == PAIR_EVIDENCE_CONTRACT
    assert report['roster'] == {
        'qualified_conditions': 34, 'formal_targets': 71, 'multi_source_targets': 30, 'u8': 'U8',
    }
    assert report['rows'][0]['operations']['graph']['incremental']['attempts'] == 1
    assert report['rows'][0]['semantic']['score_bounds']['proof_completion']['determinate'] is False
    assert report['rows'][0]['matters'][0]['worst_failure_conditions'][0]['outcome'] == 'validation_failure'


def test_sealed_architecture_baseline_survives_new_selectable_designs(tmp_path):
    assert EVIDENCE_RECOVERY in {design.id for design in agent_design_catalogue()}
    capsule = tmp_path / 'capsule'
    _capsule(capsule)

    report = read_architecture_baseline(capsule)
    assert len(report.rows) == 14
    assert all(row.architecture != EVIDENCE_RECOVERY for row in report.rows)


def test_route_is_private_and_returns_not_found_without_operator_capsule(monkeypatch, tmp_path):
    client = _app_for(monkeypatch, tmp_path, None)

    assert client.get(URL).status_code == 404

    remote = TestClient(client.app, client=('192.0.2.8', 50000))
    assert remote.get(URL).status_code == 403


def test_route_rejects_a_consolidated_results_seal_mismatch(monkeypatch, tmp_path):
    capsule = tmp_path / 'capsule'
    _capsule(capsule)
    (capsule / 'consolidated-results-sha256.json').write_text(json.dumps('0' * 64))
    client = _app_for(monkeypatch, tmp_path, capsule)

    response = client.get(URL)

    assert response.status_code == 409


def test_loader_rejects_duplicate_run_ids_and_capsule_authority_mismatch(tmp_path):
    from private_client_graph.workbench.architecture_baseline_api import read_architecture_baseline

    capsule = tmp_path / 'duplicate-runs'
    rows = _rows()
    rows[1]['run_id'] = rows[0]['run_id']
    report = {
        **_base_report(),
        'rows': rows,
    }
    _capsule(capsule, report)

    with pytest.raises(ValueError, match='Run'):
        read_architecture_baseline(capsule)

    capsule2 = tmp_path / 'authority-mismatch'
    _capsule(capsule2)
    authority_path = capsule2 / 'campaign-authority.json'
    authority = json.loads(authority_path.read_text())
    authority['maximum_attempts'] += 1
    authority_path.write_text(json.dumps(authority))

    with pytest.raises(ValueError, match='authority'):
        read_architecture_baseline(capsule2)


def _base_report() -> dict:
    roster = load_roster()
    return {
        'state': 'complete',
        'evaluation': {
            'contract': PAIR_EVIDENCE_CONTRACT,
            'policy': RELIABILITY_POLICY,
            'prompt_sha256': APPROVED_PROMPT_SHA256,
            'roster_sha256': roster.sha256,
            'qualified_reference_sha256': roster.definition.qualified.private_register_sha256,
            'scorer_sha256': benchmark_v4_scoring_identity(benchmark_v4_scoring_digest()),
        },
        'roster': {'qualified_conditions': 34, 'formal_targets': 71, 'multi_source_targets': 30, 'u8': 'U8'},
        'rows': _rows(),
        'campaign': {
            'reserved_attempts': 232, 'maximum_attempts': 232, 'bound_usd': '7.34976',
            'authorized_usd': '7.34976', 'stop': None, 'matrix_sha256': 'a' * 64,
            'unique_reused_prior': 223, 'retained_unresolved_prior': 1,
            'upstream_attempts': 0, 'automatic_retries': 0,
        },
        'comparisons': [],
    }


def _rows() -> list[dict]:
    designs = [get_agent_design(identity, version=version).label for identity, version in BASELINE_DESIGNS]
    return [
        _row(f'{design.id}-{arm}', arm, design.id, design.name, design.version)
        for design in designs
        for arm in ('A', 'B')
    ]


def _matters() -> list[dict]:
    roster = load_roster()
    first = roster.inputs[0]
    counts = Counter(item.matter for item in roster.inputs[:-1])
    return [
        {
            'matter': matter,
            'conditions': count,
            'published': count,
            'graph_f1': 0.8,
            'graph_f1_delta': None,
            'publication_delta': None,
            'worst_failure_conditions': ([{'condition': first.id, 'outcome': 'validation_failure'}]
                                         if matter == first.matter else []),
        }
        for matter, count in counts.items()
    ]


def test_leaderboard_extends_sealed_baseline_with_bm25_in_both_arms(monkeypatch, tmp_path):
    baseline = tmp_path / 'baseline'
    _capsule(baseline)
    extension = tmp_path / 'characterization'
    extension.mkdir(mode=0o700)
    before = (baseline / 'consolidated-results.json').read_bytes()
    originals = json.loads(before)
    design = 'bm25-hybrid-reconciliation'
    rows = []
    comparisons = []
    for arm in ('A', 'B'):
        control = next(row for row in originals['rows']
                       if row['arm'] == arm and row['architecture'] == 'hybrid-reconciliation')
        row = _row(f'bm25-{arm.lower()}', arm, design, get_agent_design(design).label.name)
        row['semantic']['state'] = 'pending'
        rows.append(row)
        comparisons.append({'arm': arm, 'architecture': design, 'left_run_id': control['run_id'],
                            'right_run_id': row['run_id'], 'shared_upstream': True, 'comparable': False})
    payload = {'baseline_sha256': hashlib.sha256(before).hexdigest(),
               'graph_report_sha256': 'b' * 64, 'state': 'pending_judgments', 'progression': 'failed',
               'rows': rows, 'comparisons': comparisons}
    artifact_path = extension / 'projection.json'
    seal_path = extension / 'projection-sha256.json'

    def seal():
        artifact_path.write_text(json.dumps(payload))
        seal_path.write_text(json.dumps(hashlib.sha256(artifact_path.read_bytes()).hexdigest()))
        artifact_path.chmod(0o600)
        seal_path.chmod(0o600)

    seal()
    monkeypatch.setenv('PCG_BENCHMARK_V4_BM25_CHARACTERIZATION', str(extension))
    client = _app_for(monkeypatch, tmp_path, baseline)

    data = client.get(URL).raise_for_status().json()
    assert len(data['rows']) == 16
    assert [row['run_id'] for row in data['rows'][-2:]] == ['bm25-a', 'bm25-b']
    assert [row['left_run_id'] for row in data['comparisons'][-2:]] == [row['left_run_id'] for row in comparisons]
    assert data['characterization']['state'] == 'pending_judgments'
    assert data['characterization']['progression'] == 'failed'
    assert data['campaign'] == originals['campaign']
    assert (baseline / 'consolidated-results.json').read_bytes() == before

    payload['state'] = 'complete'
    seal()
    assert client.get(URL).status_code == 409
    payload['state'] = 'pending_judgments'

    paired_control = comparisons[0]['left_run_id']
    payload['comparisons'][0]['left_run_id'] = comparisons[1]['left_run_id']
    seal()
    assert client.get(URL).status_code == 409
    payload['comparisons'][0]['left_run_id'] = paired_control
    payload['baseline_sha256'] = 'c' * 64
    seal()
    assert client.get(URL).status_code == 409
    payload['baseline_sha256'] = hashlib.sha256(before).hexdigest()

    historical = originals['rows'][0]
    revised = json.loads(json.dumps(historical['semantic']))
    revised['score_bounds']['evidence_support'] = {'lower': 0.6, 'upper': 0.6, 'determinate': True}
    payload['baseline_semantic_updates'] = {historical['run_id']: revised}
    seal()
    revised_row = client.get(URL).raise_for_status().json()['rows'][0]
    assert revised_row['semantic']['score_bounds']['evidence_support']['lower'] == 0.6
    assert revised_row['qualified_graph'] == historical['qualified_graph']

    revised['score_bounds']['evidence_support'] = {'lower': 0.4, 'upper': 0.4, 'determinate': True}
    seal()
    assert client.get(URL).status_code == 409


def test_dense_projection_preserves_both_same_arm_controls_and_the_sealed_verdict(tmp_path):
    baseline = tmp_path / 'baseline'
    _capsule(baseline)
    base = read_architecture_baseline(baseline).model_dump()
    rows = base['rows']
    dense_rows, comparisons, inspections = [], [], []
    for index, arm in enumerate(('A', 'B'), start=1):
        hybrid = next(row for row in rows if row['arm'] == arm and row['architecture'] == 'hybrid-reconciliation')
        bm25 = get_agent_design('bm25-hybrid-reconciliation').label
        lexical = _row(f'bm25-{arm}', arm, bm25.id, bm25.name)
        dense = get_agent_design('dense-hybrid-reconciliation').label
        vector = _row(f'{index:032x}', arm, dense.id, dense.name)
        for row in (hybrid, lexical, vector):
            row['operations']['graph']['origin_run_id'] = f'origin-{arm}'
        rows.append(lexical)
        dense_rows.append(vector)
        comparisons.extend({'arm': arm, 'architecture': dense.id, 'left_run_id': control['run_id'],
            'right_run_id': vector['run_id'], 'shared_upstream': True, 'comparable': True,
            'paired_bounds': {key: {'lower': -0.1, 'upper': 0.1, 'determinate': False}
                              for key in vector['semantic']['score_bounds']}} for control in (hybrid, lexical))
        inspections.append({'run_id': vector['run_id'], 'experiment_id': 'a' * 32, 'local_retrieval': [],
            'availability': [{'comparator': label, 'newly_unavailable': [], 'newly_available': []}
                             for label in ('Full-context Hybrid', 'BM25')],
            'proof_coverage': {'proof_targets': 60, 'excerpts_complete': 37, 'worker_quotations_complete': 19,
                               'combined_complete': 42, 'u8_retrieved_reference_quotes': 68}})
    board = ArchitectureLeaderboard.model_validate(base)
    projection = tmp_path / 'dense'
    projection.mkdir(mode=0o700)
    report = json.dumps({'dense_q8': {'outcome': 'failed', 'failed': ['B availability'], 'inconclusive': []}}).encode()
    payload = {'bm25_projection_sha256': 'b' * 64, 'paired_report_sha256': hashlib.sha256(report).hexdigest(),
        'progression': 'failed', 'failed_gates': ['B availability'], 'inconclusive_gates': [],
        'rows': dense_rows, 'comparisons': comparisons, 'runs': inspections}

    def seal():
        raw = json.dumps(payload).encode()
        files = {'projection.json': raw, 'projection-sha256.json': json.dumps(hashlib.sha256(raw).hexdigest()).encode(),
                 'paired-report.json': report}
        for name, data in files.items():
            path = projection / name
            path.write_bytes(data)
            path.chmod(0o600)

    seal()
    verified = append_dense_characterization(board, projection, bm25_projection_sha256='b' * 64)
    assert verified.rows[:-2] == board.rows
    assert [row.arm for row in verified.rows[-2:]] == ['A', 'B']
    assert [row.left_run_id for row in verified.comparisons[-4:]] == [row['left_run_id'] for row in comparisons]
    assert verified.dense_characterization.failed_gates == ['B availability']

    pinned_digest = hashlib.sha256((projection / 'projection.json').read_bytes()).hexdigest()
    evidence_bound = comparisons[0]['paired_bounds']['evidence_adjusted_f1']
    evidence_bound['lower'] = -0.2
    seal()
    append_dense_characterization(board, projection, bm25_projection_sha256='b' * 64)
    with pytest.raises(ValueError, match='pinned dense projection'):
        append_dense_characterization(board, projection, bm25_projection_sha256='b' * 64,
                                      expected_projection_sha256=pinned_digest)
    evidence_bound['lower'] = -0.1
    seal()

    with pytest.raises(ValueError, match='original sealed comparators'):
        append_dense_characterization(board, projection, bm25_projection_sha256='c' * 64)
    payload['failed_gates'] = []
    seal()
    with pytest.raises(ValueError, match='retained Q8 verdict'):
        append_dense_characterization(board, projection, bm25_projection_sha256='b' * 64)
    payload['failed_gates'] = ['B availability']
    inspections[0]['proof_coverage']['combined_complete'] = 61
    seal()
    with pytest.raises(ValueError, match='target population'):
        append_dense_characterization(board, projection, bm25_projection_sha256='b' * 64)
    inspections[0]['proof_coverage']['combined_complete'] = 42
    comparisons[0]['left_run_id'] = comparisons[2]['left_run_id']
    seal()
    with pytest.raises(ValueError, match='comparisons per arm'):
        append_dense_characterization(board, projection, bm25_projection_sha256='b' * 64)


def test_lexical_dense_projection_checks_controls_and_serves_sealed_pairs(tmp_path, monkeypatch):
    from private_client_graph.workbench import lexical_dense_leaderboard as closeout

    baseline = tmp_path / 'baseline'
    _capsule(baseline)
    data = read_architecture_baseline(baseline).model_dump()
    rows = data['rows']
    report = {'status': 'canonical_settled', 'arms': {}, 'run_ids': [],
              'lexical_dense_q8': {'outcome': 'failed', 'failed': ['A availability', 'B availability'], 'inconclusive': []}}
    treatments = []
    pair_ids = set()
    design = get_agent_design('lexical-dense-hybrid-reconciliation').label
    for index, arm in enumerate(closeout.ARMS, 1):
        treatment = _row(f'{index:032x}', arm.name, design.id, design.name)
        treatment['operations']['graph']['origin_run_id'] = arm.discovery
        treatments.append(treatment)
        typed = ArchitectureBaselineRow.model_validate(treatment)
        report['run_ids'].append(treatment['run_id'])
        scores, changes = {}, {}
        committed = {'qualified_graph_f1': {'lower': 0.8571428571428571, 'upper': 0.8571428571428571},
                     **treatment['semantic']['score_bounds']}
        for key, architecture in closeout.CONTROL_DESIGNS.items():
            if key == 'hybrid':
                control = next(row for row in rows if row['arm'] == arm.name and row['architecture'] == architecture)
            else:
                label = get_agent_design(architecture).label
                control = _row(f'{key}-{arm.name}', arm.name, label.id, label.name)
                rows.append(control)
            control['operations']['graph']['origin_run_id'] = arm.discovery
            pair_ids.add(frozenset((control['run_id'], treatment['run_id'])))
            scores[key] = committed
            changes[key] = {metric: {'lower': -0.25, 'upper': 0.25} for metric in committed}
        report['arms'][arm.name] = {
            'comparison': {
                'run_id': treatment['run_id'], 'semantic_settled': True, 'semantic_state': 'complete_with_failures',
                'condition_count': 35, 'operations': {'lexical_dense': typed.operations.graph.model_dump(mode='json')},
                'scores': {**scores, 'lexical_dense': committed}, 'deltas': changes,
                'availability': {key: {'newly_unavailable': ['v4_b0'], 'newly_available': []} for key in scores},
                'retrieval': {'u8': {'reference_quotes': {'lexical_dense': {'excerpt_quotes': 68}}}},
            },
            'local_timing_summary': {},
            'retrieval_summary': {'scope': {'target_count': 60}, 'coverage': {'lexical_dense': {
                mode: {'complete_targets': count}
                for mode, count in (('excerpt', 38), ('worker', 19), ('union', 43))}}},
        }

    raw_report = json.dumps(report).encode()
    report_digest = hashlib.sha256(raw_report).hexdigest()
    monkeypatch.setattr(closeout, 'PAIRED_REPORT_SHA256', report_digest)
    monkeypatch.setattr(closeout, 'DENSE_PROJECTION_SHA256', 'd' * 64)
    monkeypatch.setattr(closeout, 'SEALED_PAIR_IDS', pair_ids)
    payload = {'dense_projection_sha256': 'd' * 64, 'paired_report_sha256': report_digest, 'rows': treatments}
    directory = tmp_path / 'lexical-dense'
    directory.mkdir(mode=0o700)

    def seal():
        raw_projection = json.dumps(payload).encode()
        for name, content in {'projection.json': raw_projection, 'paired-report.json': raw_report,
            'projection-sha256.json': json.dumps(hashlib.sha256(raw_projection).hexdigest()).encode()}.items():
            path = directory / name
            path.write_bytes(content)
            path.chmod(0o600)

    seal()
    monkeypatch.setattr(closeout, 'PROJECTION_SHA256', hashlib.sha256((directory / 'projection.json').read_bytes()).hexdigest())
    base = ArchitectureLeaderboard.model_validate(data)
    board = closeout.append_lexical_dense_characterization(base, directory, dense_projection_sha256='d' * 64)
    assert board.rows[:-2] == base.rows
    assert len(board.comparisons) == 6
    assert board.lexical_dense_characterization.progression == 'failed'
    assert board.lexical_dense_characterization.runs[0].proof_coverage.combined_complete == 43
    monkeypatch.setenv(closeout.LEXICAL_DENSE_CHARACTERIZATION_ENV, str(directory))
    monkeypatch.setattr(closeout, 'configured_architecture_leaderboard', lambda: board)
    pair = closeout.read_sealed_semantic_comparison('bm25-A', report['run_ids'][0])
    assert pair.paired_bounds.proof_completion.lower == -0.25
    assert closeout.read_sealed_semantic_comparison(report['run_ids'][1], 'bm25-A') is None

    def missing_capsule():
        raise ValueError('Optional lexical–dense projection is unavailable')

    monkeypatch.setattr(closeout, 'configured_architecture_leaderboard', missing_capsule)
    assert closeout.read_sealed_semantic_comparison('earlier-study-a', 'earlier-study-b') is None

    with pytest.raises(ValueError, match='original sealed comparators'):
        closeout.append_lexical_dense_characterization(base, directory, dense_projection_sha256='x' * 64)

    tampered = treatments[0]['semantic']['score_bounds']['proof_completion']
    tampered['lower'] = 0.55
    seal()
    with pytest.raises(ValueError, match='projection seal does not match'):
        closeout.append_lexical_dense_characterization(base, directory, dense_projection_sha256='d' * 64)
    monkeypatch.setattr(closeout, 'PROJECTION_SHA256', hashlib.sha256((directory / 'projection.json').read_bytes()).hexdigest())
    with pytest.raises(ValueError, match='scores differ from the paired report'):
        closeout.append_lexical_dense_characterization(base, directory, dense_projection_sha256='d' * 64)
