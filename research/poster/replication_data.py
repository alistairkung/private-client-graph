"""Project the sealed Benchmark v4 replication into a separate, aggregate-only poster series."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
DATA = HERE / 'quantitative/data'
OVERLAY = DATA / 'v4-replication.json'
APPROVED_INVENTORY = '9879063217af30b37205854779b32b2189a8b4440606f0b48bb9861a988ca619'
DESIGNS = {
    'hybrid': 'hybrid-reconciliation',
    'bm25': 'bm25-hybrid-reconciliation',
    'hybrid-evidence-completeness': 'hybrid-evidence-completeness',
}
REFLECTOR_TIMING = {
    'Reflector + Recovery': 'parallel-discovery-reflector-evidence-recovery',
    'Reflector + Completeness': 'parallel-discovery-reflector-evidence-completeness',
}


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def point(value):
    return {'lower': value, 'upper': value}


def bounds_mean(bounds):
    return {key: mean(row[key] for row in bounds) for key in ('lower', 'upper')}


def project(root, baseline_file):
    review = root / 'separate-semantic-review'
    inventory_path = review / 'approval-inventory.json'
    if digest(inventory_path) != APPROVED_INVENTORY:
        raise ValueError('Expected the owner-approved semantic inventory')
    inventory = read(inventory_path)
    accounting_path = root / 'graph-accounting.json'
    historical_path = root / 'historical-reflector-runtime-overlay.json'
    graph = read(accounting_path)
    historical = read(historical_path)
    baseline = {row['design_id']: row for row in read(baseline_file)['architecture']['designs']}
    seal_path = review / 'semantic-settlement.json'
    settlement = read(seal_path)
    if (settlement['inventory_sha256'] != APPROVED_INVENTORY
            or settlement['attempts'] != inventory['distinct_novel_pairs']
            or settlement['unassigned_attempts'] != 0
            or set(settlement['score_reports']) != set(inventory['runs'])):
        raise ValueError('Semantic settlement must close the exact authorized inventory')
    replicates = []
    for name, identity in DESIGNS.items():
        original = baseline[identity]
        paired = [_verified_run(review, inventory, graph, settlement, f'{arm}-{name}') for arm in 'AB']
        replicates.append(_design_row(original, paired))
    archival_runtime = _historical_runtime(historical['timing'], baseline)
    pruning_path = root / 'child-canary-review.json'
    pruning = _pruning(read(pruning_path))
    return {
        'series': 'Benchmark v4 targeted replication · 5 December 2026',
        'canonical_projection_sha256': digest(baseline_file),
        'source_sha256': {'approved_semantic_inventory': APPROVED_INVENTORY,
                          'semantic_settlement': digest(seal_path), 'graph_accounting': digest(accounting_path),
                          'historical_reflector_runtime': digest(historical_path),
                          'child_canary_review': digest(pruning_path)},
        'paid_assessment': {key: settlement[key] for key in (
            'attempts', 'valid_judgments', 'unresolved_attempts', 'peak_reference_usd',
            'off_peak_reference_usd', 'judge_fingerprint', 'maximum_reservation_usd')},
        'quality_conditions_per_run': 34,
        'operational_conditions_per_run': 35,
        'designs': replicates,
        'archival_runtime': archival_runtime,
        'pruning_canary': pruning,
    }


def _verified_run(review, inventory, graph, settlement, name):
    approved = inventory['runs'][name]
    generating = graph['runs'][name]
    identity = generating['id']
    report_path = review / 'authorized-assessments' / identity / 'canonical-score-report.json'
    report = read(report_path)
    if (not generating['graph_complete'] or generating['fresh_usage']['unresolved']
            or generating['fresh_clocks']['covered_conditions'] != 35
            or _measurement_scope(generating) != (34, 35)
            or identity != approved['run_id'] or report['run_id'] != identity
            or report['extractor_manifest_sha256'] != approved['graph_manifest_sha256']
            or report['graph_f1'] != generating['qualified_graph']
            or report['state'] not in ('complete', 'complete_with_failures')
            or digest(report_path) != settlement['score_reports'][name]):
        raise ValueError(f'Replication quality and operations do not share the sealed graph run for {name}')
    operation = generating['whole_pipeline']
    if (operation['reference_usd']['lower'] != operation['reference_usd']['upper']
            or operation['reconstructed_seconds'] is None):
        raise ValueError(f'Incomplete operational coverage for {name}')
    scores = {key: {bound: value[bound] for bound in ('lower', 'upper')}
              for key, value in report['score_bounds'].items()}
    scores['graph_f1'] = point(generating['qualified_graph']['f1'])
    return {'run_id': identity, 'graph_manifest_sha256': approved['graph_manifest_sha256'],
            'score_report_sha256': digest(report_path), 'scores': scores,
            'published': generating['qualified_graph']['valid_graphs'], 'qualified_conditions': 34,
            'cache_aware_cost': operation['reference_usd'], 'reconstructed_seconds': operation['reconstructed_seconds']}


def _measurement_scope(row):
    return row['qualified_graph']['inputs'], row['operational_roster_graph']['inputs']


def _design_row(original, paired):
    return {
        **{key: original[key] for key in ('design_id', 'label', 'family')},
        'series': 'Replication',
        'arms': [row['run_id'] for row in paired],
        'run_observations': paired,
        'scores': {metric: bounds_mean([row['scores'][metric] for row in paired])
                   for metric in paired[0]['scores']},
        'published': sum(row['published'] for row in paired),
        'qualified_conditions': sum(row['qualified_conditions'] for row in paired),
        'cache_aware_cost': bounds_mean([row['cache_aware_cost'] for row in paired]),
        'reconstructed_seconds': mean(row['reconstructed_seconds'] for row in paired),
    }


def _historical_runtime(rows, baseline):
    result = {}
    for name, identity in REFLECTOR_TIMING.items():
        pair = sorted((row for row in rows if row['design'] == name), key=lambda row: row['benchmark_run'])
        if ([row['run_id'] for row in pair] != baseline[identity]['arms']
                or [row['benchmark_run'] for row in pair] != ['A', 'B']):
            raise ValueError(f'Historical timing cannot be attached to a different run for {name}')
        result[identity] = mean(row['reconstructed_seconds'] for row in pair)
    return result


def _pruning(review):
    canary = [review[f'{arm}-hybrid-pruning'] for arm in 'AB']
    if any(record['remainder_admitted'] for record in canary):
        raise ValueError('The Pruning remainder must remain paused')
    outcomes = [row for record in canary for row in record['findings'].values()]
    return {'conditions': len(outcomes), 'published': sum(row['graph_available'] for row in outcomes),
            'confirmed_true_positives_removed': sum(row['true_positives_removed'] for row in outcomes),
            'status': 'Paused after failed canary'}


def load_overlay(path=OVERLAY):
    if not path.exists():
        return {'designs': [], 'archival_runtime': {}}
    overlay = read(path)
    if overlay['canonical_projection_sha256'] != digest(DATA / 'quantitative.json'):
        raise ValueError('Replication overlay is bound to a different historical projection')
    return overlay


def archive_timing(rows, overlay):
    return [{**row, 'reconstructed_seconds': overlay['archival_runtime'][row['design_id']]}
            if row['design_id'] in overlay['archival_runtime'] else row for row in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('campaign', type=Path)
    parser.add_argument('--output', type=Path, default=OVERLAY)
    args = parser.parse_args()
    data = project(args.campaign, DATA / 'quantitative.json')
    args.output.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
