"""Select one paired Benchmark v4 observation per Agent Design for the main poster."""
from argparse import ArgumentParser
import json
from math import isfinite
from pathlib import Path

from replication_data import DATA, OVERLAY, archive_timing, digest, load_overlay, read

HISTORICAL = DATA / 'quantitative.json'
SELECTED = DATA / 'v4-selected-observations.json'
POLICY = ('Use the complete targeted replication when available. Otherwise use the historical paired observation '
          'with its retained measurement qualifications.')
METRICS = ('graph_f1', 'evidence_adjusted_f1', 'proof_completion', 'multi_source_coverage', 'evidence_support')
FIELDS = ('design_id', 'label', 'family', 'arms', 'scores', 'cache_aware_cost', 'reconstructed_seconds',
          'published', 'qualified_conditions')


def project(historical, overlay):
    """Select whole observations, with same-run archival timing where verified."""
    replicas = {row['design_id']: row for row in overlay['designs']}
    historical_ids = {row['design_id'] for row in historical}
    if len(historical_ids) != len(historical):
        raise ValueError('Historical projection must have one paired observation per Agent Design')
    if len(replicas) != len(overlay['designs']) or not replicas.keys() <= historical_ids:
        raise ValueError('Replication must supply one observation for each recognized Agent Design')
    archive = archive_timing(historical, overlay)
    selected = []
    for original in archive:
        replication = replicas.get(original['design_id'])
        row = replication if replication is not None and _complete_replication(original, replication) else original
        selected.append(_public_row(row))
    return selected


def _complete_replication(historical, replication):
    cost = replication['cache_aware_cost']
    time = replication['reconstructed_seconds']
    if (replication['family'] != historical['family'] or replication['label'] != historical['label']
            or replication['qualified_conditions'] != historical['qualified_conditions']
            or set(replication['arms']) & set(historical['arms'])):
        raise ValueError(f"Incompatible targeted replication for {historical['design_id']}")
    return (len(set(replication['arms'])) == 2 and cost['lower'] is not None
            and cost['lower'] == cost['upper'] and isfinite(cost['lower'])
            and time is not None and isfinite(time)
            and 0 <= replication['published'] <= replication['qualified_conditions']
            and all(key in replication['scores'] and replication['scores'][key]['lower'] is not None
                    and replication['scores'][key]['upper'] is not None for key in METRICS))


def _public_row(row):
    cost = row['cache_aware_cost']
    if cost['lower'] is None:
        cost_qualification = 'Unavailable'
    elif cost['upper'] is None:
        cost_qualification = 'Known subtotal with no verified upper bound'
    elif cost['lower'] != cost['upper']:
        cost_qualification = 'Bounded reference-rate provider estimate'
    else:
        cost_qualification = 'Complete reference-rate provider estimate'
    return {
        **{key: row[key] for key in FIELDS},
        'series': 'Targeted replication' if row.get('series') == 'Replication' else 'Historical',
        'cost_qualification': cost_qualification,
        'runtime_qualification': 'Reconstructed' if row['reconstructed_seconds'] is not None else 'Unavailable',
        'evidence_qualification': 'Canonical score bounds' if 'evidence_adjusted_f1' in row['scores'] else 'Exact-only',
    }


def build_dataset():
    historical = read(HISTORICAL)['architecture']['designs']
    overlay = load_overlay()
    headline_ids = {'extractor-v1', 'hybrid-reconciliation'}
    return {
        'selection_policy': POLICY,
        'source_sha256': {path.name: digest(path) for path in (HISTORICAL, OVERLAY)},
        'qualified_conditions_per_run': overlay['quality_conditions_per_run'],
        'operational_conditions_per_run': overlay['operational_conditions_per_run'],
        'pruning_canary': overlay['pruning_canary'],
        'headline_comparison': {
            'series': 'Historical',
            'run_ids': {row['design_id']: row['arms'] for row in historical if row['design_id'] in headline_ids},
        },
        'designs': project(historical, overlay),
    }


def load_selected():
    selected = read(SELECTED)
    if selected != build_dataset():
        raise ValueError('The selected-observation dataset differs from its source projection')
    return selected


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=SELECTED)
    args = parser.parse_args()
    args.output.write_text(json.dumps(build_dataset(), ensure_ascii=False, sort_keys=True, indent=2) + '\n',
                           encoding='utf-8')


if __name__ == '__main__':
    main()
