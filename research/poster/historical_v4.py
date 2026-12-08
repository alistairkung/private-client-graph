"""Retain paired historical studies alongside the adopted Workbench comparison."""
from decimal import Decimal
from statistics import mean

from private_client_graph.workbench.dense_experiment import _mean_deltas

from sources import select


def historical_studies(sources, root, board_arms, evaluator) -> dict:
    reports = root / 'reports'
    recovery_path = reports / 'evidence-recovery-full-benchmark-v4/results.json'
    recovery = sources.read(recovery_path)
    recovery_rows = []
    for arm in recovery['arms']:
        row = arm['runs']['recovery']
        manifest = sources.read(root / row['run_id'] / 'manifest.json', row['manifest_sha256'])
        lineage = manifest['plan']['retained_recovery_lineage']
        if lineage['run_id'] != row['retained_origin_run_id']:
            raise ValueError('Recovery Run lineage differs from the paired outcome')
        if row['scope_sha256'] != evaluator['roster_sha256'] or row['scoring_sha256'] != evaluator['scorer_sha256']:
            raise ValueError('Recovery graph scoring scope differs from the poster cohort')
        recovery_rows.append({
            **{name: row[name] for name in (
                'run_id', 'manifest_sha256', 'retained_origin_run_id', 'qualified_graph', 'operations',
                'u8_graph_diagnostic', 'u8_evidence_diagnostic', 'exact_evidence')},
            'architecture': 'parallel-discovery-reflector-evidence-recovery', 'family': 'Reflection',
            'arm': 'AB'[arm['arm'] - 1], 'semantic_state': 'exact_only',
            'origin_plan_sha256': lineage['plan_digest'], 'discovery_run_id': lineage['discovery_run_id'],
            'conditions': row['conditions'], 'source': sources.label(recovery_path),
            'operational_reconstructed_seconds': row['operations']['full_pipeline_seconds'],
            'observed_wall_seconds': None,
        })

    completeness = reports / 'evidence-completeness/full-matched-v4'
    execution = completeness / 'execution'
    graph = sources.sealed(execution, 'results.json')
    replay = select(completeness, '**/fault-isolation-v3')
    replay_check = sources.read(replay / 'execution/sealed-replay-verification-v3.json')
    settlement = sources.read(replay / 'execution/continuation-v3-execution-summary.json',
                              replay_check['execution_summary_sha256'])
    completeness_rows = []
    for arm in graph['arms']:
        arm_label = 'AB'[arm['arm'] - 1]
        identity = arm['run_id']
        parent = next(row for row in board_arms if row['run_id'] == arm['parent_run_id'])
        paired = settlement['paired'][str(arm['arm'])]
        path = f'execution/phase-{arm["arm"] + 2}/score-report.json'
        projection = sources.read(replay / path)
        manifest_sha = projection['report']['extractor_manifest_sha256']
        manifest = sources.read(root / identity / 'manifest.json', manifest_sha)
        lineage = manifest['plan']['retained_completeness_lineage']
        if lineage['run_id'] != parent['run_id']:
            raise ValueError('Completeness Run lineage differs from the paired outcome')
        if (identity != paired['treatment_run_id'] or identity != projection['run_id']
                or parent['run_id'] != paired['control_run_id'] or projection['bounds'] != paired['treatment']
                or projection['report']['evaluator']['prompt_sha256'] != evaluator['prompt_sha256']):
            raise ValueError('Historical Completeness pair differs from the reproduced canonical settlement')
        receipts = [row for row in graph['receipts'] if row['arm'] == arm['arm']]
        charge = {'known_incremental_usd': sum(Decimal(row['peak_or_bound_usd']) for row in receipts
                                               if row['cost_is_estimated_from_usage']),
                  'unknown_incremental_upper_usd': sum(Decimal(row['peak_or_bound_usd']) for row in receipts
                                                       if not row['cost_is_estimated_from_usage'])}
        parent_cost = parent['cost']
        incremental = float(charge['known_incremental_usd'])
        completeness_rows.append({
            'architecture': 'parallel-discovery-reflector-evidence-completeness', 'family': 'Reflection',
            'arm': arm_label, 'run_id': identity, 'retained_origin_run_id': parent['run_id'],
            'manifest_sha256': manifest_sha, 'origin_plan_sha256': lineage['plan_digest'],
            'discovery_run_id': lineage['discovery_run_id'],
            'qualified_graph': parent['qualified_graph'], 'semantic_bounds': projection['bounds'],
            'matched_control_bounds': paired['control'], 'matched_delta': paired['matched_delta'],
            'warnings': [{'comparison_id': row['id'], 'status': row['status']} for row in projection['warnings']],
            'progression': settlement['historical_progression'], 'documentary_gates': graph['gates'],
            'documentary_review': arm['review'], 'u8_reference': arm['u8_treatment_evidence'],
            'graph_receipt_attempts': len(receipts), 'incremental_cost': {k: float(v) for k, v in charge.items()},
            'whole_graph_cost_usd': {
                'lower': parent_cost['lower'] + incremental,
                'upper': parent_cost['upper'] + incremental + float(charge['unknown_incremental_upper_usd']),
            },
            'observed_wall_seconds': None, 'operational_reconstructed_seconds': None,
            'retained_parent_seconds': parent['timing']['seconds'],
            'incremental_provider_seconds': sum(row['latency'] for row in receipts if row['latency'] is not None),
            'conditions': [{name: row[name] for name in ('condition', 'parent_graph_outcome', 'child_graph_outcome',
                            'graph_counts', 'status', 'review', 'published')}
                           for row in graph['conditions'] if row['arm'] == arm['arm']],
            'graph_source': sources.label(execution / 'results.json'),
            'source': sources.label(replay / path),
        })
    return {
        'full_roster_arms': recovery_rows + completeness_rows,
        'supplementary_designs': [_aggregate('Reflector + Recovery', recovery_rows),
                                  _aggregate('Reflector + Completeness', completeness_rows)],
        'supplementary_completeness_accounting': settlement['accounting'],
        'reflector_variants': _reflector_variants(sources, root),
        'selector_verdicts': _selector_verdicts(sources, reports),
    }


def _reflector_variants(sources, root):
    result = []
    for variant, directory in (
        ('Original Reflector', 'reflector-full-campaign-dc2ee379'),
        ('Exact-Edge Reflector', 'exact-edge-reflector-full-campaign-75be6e9b'),
        ('No-echo ablation', 'no-echo-matched-full-campaign-7a9b5ab5'),
    ):
        path = root / directory / 'matched-results.json'
        report = sources.read(path)
        for row in report.get('pairs', report.get('runs', [])):
            run = row.get('reflector', row.get('metrics'))
            result.append({'variant': variant, 'arm': row.get('arm', row['order']),
                           'run_id': run['run_id'], 'graph': run['qualified_graph'],
                           'parent_run_id': row.get('parent_run_id') or row['parent']['run_id'],
                           'native_evidence_state': run['evidence_state'], 'native_evidence_metrics': run['evidence_metrics'],
                           'usage': row['usage'], 'observation_wall_clocks': row['wall'],
                           'source': sources.label(path)})
    return result


def _selector_verdicts(sources, reports):
    base = reports / 'evidence-completeness'
    result = []
    for path, field in (
        (base / 'full-matched-v4/execution/results.json', 'passes'),
        (base / 'live-pilot/results.json', 'feasibility_pass'),
        (base / 'selector-refinement/live-comparison/results.json', 'passed'),
        (base / 'documentary-justification/live-pilot/results.json', 'decision'),
    ):
        report = sources.read(path)
        result.append({'study': path.parent.parent.name, 'verdict': report[field],
                       'gates': report.get('gates', report.get('gate')), 'source': sources.label(path)})
    return result


def _aggregate(label, arms):
    left, right = arms
    if (left['arm'], right['arm']) != ('A', 'B'):
        raise ValueError(f'Historical matched arm order differs for {label}')
    return {
        'label': label, 'family': 'Reflection', 'architecture': left['architecture'],
        'run_ids': [row['run_id'] for row in arms],
        'graph_f1': mean(row['qualified_graph']['f1'] for row in arms),
        'metrics': _mean_deltas(left.get('semantic_bounds', {}), right.get('semantic_bounds', {})),
    }
