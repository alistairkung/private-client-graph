"""Build the A0 chart and table input from the M1/M2 data and retained comparisons."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

from private_client_graph.research.agent_designs import get_agent_design
from private_client_graph.research.evidence_stage import AGENT_PEAK_PRICING
from private_client_graph.research.metrics import estimate_cost
from private_client_graph.research.provider import TokenUsage
from private_client_graph.research.retrieval_progression import Bounds, cache_aware_saving
from private_client_graph.workbench.dense_experiment import _mean_deltas

from extract import write_csv
from quantitative_studies import authoring, rsi_studies, successful_u8
from sources import Sources, select
from decimal import Decimal

HERE = Path(__file__).resolve().parent
GRAPH = 'graph_f1'
EAF = 'evidence_adjusted_f1'
PROOF = 'proof_completion'
MULTI = 'multi_source_coverage'
SUPPORT = 'evidence_support'
AVAIL = 'availability'
CANONICAL = (GRAPH, EAF, PROOF, MULTI, SUPPORT)
HYBRID = 'hybrid-reconciliation'
RECOVERY = 'parallel-discovery-reflector-evidence-recovery'
COMPLETENESS = 'parallel-discovery-reflector-evidence-completeness'
RETRIEVAL = (HYBRID, 'bm25-hybrid-reconciliation', 'dense-hybrid-reconciliation', 'lexical-dense-hybrid-reconciliation')
COLLABORATION = ('extractor-v1', 'parallel-discovery', 'reasoned-reconciliation', HYBRID)

FAMILY_MAP = {
    'Single-pass': 'Single-pass Extraction', 'Resolution': 'Prompt Chaining',
    'Discovery': 'Parallelization & Multi-Agent Collaboration',
    'Reconciliation': 'Parallelization & Multi-Agent Collaboration',
    'Reflection': 'Reflection', 'Retrieval': 'Knowledge Retrieval',
}
LABELS = {
    'extractor-v1': 'Hackathon Baseline', 'extractor-v2': 'Evidence-Focused Extraction',
    'extractor-v1-generative-resolver': 'Extraction + Name Resolution',
    'parallel-discovery': 'Parallel Discovery', 'reasoned-reconciliation': 'Reasoned Reconciliation',
    HYBRID: 'Hybrid Reconciliation', 'parallel-discovery-reflector': 'Exact-Edge Reflector',
    RETRIEVAL[1]: 'BM25 Hybrid', RETRIEVAL[2]: 'Dense RAG', RETRIEVAL[3]: 'Lexical–Dense RRF',
    'hybrid-pruning': 'Hybrid + Pruning', 'hybrid-evidence-completeness': 'Hybrid + Evidence Completeness',
    RECOVERY: 'Reflector + Recovery', COMPLETENESS: 'Reflector + Completeness',
}


def build(base, sources):
    v4 = base['benchmark_v4']
    designs, arms = architectures(v4)
    indexed = {arm['run_id']: arm for arm in arms}
    reflection = reflection_pairs(v4, indexed, sources)
    retrieval = retrieval_pairs(v4, indexed, designs)
    rsi, checkpoints = rsi_studies(sources)
    return {
        'architecture': {'designs': designs, 'arms': arms, 'evaluation_contract': v4['evaluation_contract']},
        'reflection': {'pairs': reflection, 'means': equal_arm_pairs(reflection)},
        'retrieval': {'pairs': retrieval, 'means': equal_arm_pairs(retrieval), 'savings': v4['retrieval_savings']},
        'live_u8': {'successful_pair': successful_u8(base['live_u8'], sources)},
        'authoring': {'studies': base['benchmark_v5']['authoring_studies'],
                      'attempts': authoring(base['benchmark_v5'], sources)},
        'rsi': {'trajectory': rsi, 'checkpoints': checkpoints},
        'additional_source_sha256': sources.digests,
    }


def point(value):
    return {'lower': value, 'upper': value}


def bounded(value):
    if value is None:
        return point(None)
    return {key: float(value[key]) if value.get(key) is not None else None for key in ('lower', 'upper')}


def architectures(v4):
    raw = v4['arms']
    historic = v4['historical_studies']['full_roster_arms']
    projected = [_project_arm(arm) for arm in raw + historic]
    designs = []
    prior = {row['architecture']: row for row in v4['designs'] + v4['historical_studies']['supplementary_designs']}
    for identity in LABELS:
        pair = sorted((arm for arm in projected if arm['design_id'] == identity), key=lambda arm: arm['arm'])
        a, b = pair
        if (a['arm'], b['arm']) != ('A', 'B'):
            raise ValueError(f'Poster arms differ for {identity}')
        qualified = mean(arm['qualified_graph']['f1'] for arm in pair)
        if qualified != prior[identity]['graph_f1']:
            raise ValueError(f'Graph F1 differs from M1/M2 for {identity}')
        metrics = {GRAPH: point(qualified), AVAIL: point(
            sum(arm['qualified_graph']['valid_graphs'] for arm in pair)
            / sum(arm['qualified_graph']['inputs'] for arm in pair))}
        metrics.update(_mean_deltas(*[{k: x for k, x in arm['scores'].items() if x['lower'] is not None}
                                     for arm in pair]))
        for key, expected in prior[identity]['metrics'].items():
            if metrics[key] != bounded(expected):
                raise ValueError(f'M1/M2 {key} differs for {identity}')
        designs.append({
            **{key: a[key] for key in ('design_id', 'canonical_name', 'label', 'family', 'comparison_scope')},
            'arms': [arm['run_id'] for arm in pair], 'scores': metrics,
            'cache_aware_cost': _mean_bounds([arm['cache_aware_cost'] for arm in pair]),
            'uncached_reference_usd': _mean_or_missing([arm['uncached_reference_usd'] for arm in pair]),
            'reconstructed_seconds': _mean_or_missing([arm['reconstructed_seconds'] for arm in pair]),
            'retrieval_seconds': _mean_or_missing([arm['retrieval_seconds'] for arm in pair]),
            'published': sum(arm['qualified_graph']['valid_graphs'] for arm in pair),
            'qualified_conditions': sum(arm['qualified_graph']['inputs'] for arm in pair),
            'reconciliation_input_by_arm': {arm['arm']: arm['reconciliation_input_tokens'] for arm in pair},
        })
    return designs, projected


def _project_arm(raw):
    identity = raw['architecture']
    historical = 'origin_run_id' not in raw
    if identity in ('hybrid-pruning', 'hybrid-evidence-completeness'):
        name = raw['design_commitment']['name']
    else:
        name = get_agent_design(identity, version=raw.get('version')).label.name
    operations = raw.get('operations', {})
    native_recovery = operations.get('full_pipeline', {}) if identity == RECOVERY else {}
    usage = raw.get('architecture_usage', native_recovery)
    tokens = usage.get('tokens', {})
    timing = raw.get('timing', {})
    cost = raw.get('cost') or raw.get('whole_graph_cost_usd')
    if cost is None:
        cost = point(native_recovery.get('estimated_cost')) if not native_recovery.get('unpriced_attempts') else point(None)
    stage = operations.get('graph', {}).get('reconciliation') or {}
    return {
        'design_id': identity, 'canonical_name': name, 'design_version': raw.get('version'), 'label': LABELS[identity],
        'family': FAMILY_MAP[raw['family']], 'comparison_scope': 'supplementary' if historical else 'workbench',
        'run_id': raw['run_id'], 'arm': raw['arm'], 'origin_run_id': raw.get('origin_run_id') or raw.get('retained_origin_run_id'),
        'qualified_graph': raw['qualified_graph'], 'scores': {metric: bounded(bound) for metric, bound in
                                                              (raw.get('metrics') or raw.get('semantic_bounds') or {}).items()},
        'semantic_state': raw.get('semantic_state'), 'exact_evidence': raw.get('exact_evidence'),
        'unresolved_warnings': raw.get('semantic_warnings') or raw.get('warnings'), 'cache_aware_cost': bounded(cost),
        'uncached_reference_usd': _uncached(tokens),
        'unpriced_attempts': cost.get('unpriced_attempts', native_recovery.get('unpriced_attempts')),
        'tokens': tokens, 'reconciliation_input_tokens': stage.get('tokens', {}).get('input_tokens'),
        'reconstructed_seconds': timing.get('seconds') if not historical else None,
        'partial_or_native_timing': raw.get('operational_reconstructed_seconds') or timing.get('measured_parent_seconds'),
        'retrieval_seconds': timing.get('stages', {}).get('retrieval') if identity in RETRIEVAL[1:] else None,
        'observed_end_to_end_seconds': raw.get('observed_wall_seconds') or timing.get('observed_end_to_end_seconds'),
        'timing_basis': timing.get('basis'), 'retrieval_timing_observations': timing.get('retrieval_records'),
        'native_judge_provider_seconds': timing.get('native_judge_provider_seconds'),
        'target_detail_source': raw.get('target_source'), 'source': raw['source'],
        'lineage_source': raw.get('lineage_source'), 'manifest_sha256': raw.get('manifest_sha256'),
    }


def _uncached(tokens):
    if not tokens:
        return None
    pricing = AGENT_PEAK_PRICING.model_copy(update={'cached_input_per_million': AGENT_PEAK_PRICING.input_per_million})
    return estimate_cost(TokenUsage.model_validate(tokens), pricing)


def _mean_or_missing(values):
    return None if None in values else mean(values)


def _mean_bounds(bounds):
    return {edge: _mean_or_missing([item[edge] for item in bounds]) for edge in ('lower', 'upper')}


def _delta(left, right, evidence, basis, source):
    if left['arm'] != right['arm']:
        raise ValueError('Treatment and control must have the same arm')
    before, after = left['qualified_graph'], right['qualified_graph']
    if before['inputs'] != after['inputs']:
        raise ValueError('Treatment and control must share the same qualified denominator')
    return {
        'design_id': right['design_id'], 'label': right['label'], 'control': left['label'], 'arm': right['arm'],
        'treatment_run_id': right['run_id'], 'control_run_id': left['run_id'], 'evidence_basis': basis,
        'scores': {GRAPH: point(after['f1'] - before['f1']),
                   AVAIL: point((after['valid_graphs'] - before['valid_graphs']) / before['inputs']),
                   **{key: bounded(value) for key, value in evidence.items()}},
        'published_delta': after['valid_graphs'] - before['valid_graphs'], 'source': source,
    }


def reflection_pairs(v4, indexed, sources):
    root = sources.runs
    child_root = select(root, 'hybrid-child-semantic-final-*')
    child_file = 'full-evaluation-final.json'
    child = sources.sealed(child_root, child_file)
    recovery_path = select(root, 'parallel-discovery-2026-11-30/reports/evidence-recovery-full-benchmark-v4/results.json')
    recovery = sources.read(recovery_path)
    pairs = []
    for row in v4['paired_comparisons']:
        if row['architecture'] == 'parallel-discovery-reflector' and row['comparable']:
            left, right = indexed[row['left_run_id']], indexed[row['right_run_id']]
            pairs.append(_delta(left, right, row['paired_bounds'], 'canonical semantic', right['source']))
    for row in child['runs']:
        left, right = indexed[row['parent']], indexed[row['id']]
        pairs.append(_delta(left, right, row['semantic_delta_bounds'], 'canonical semantic',
                            sources.label(child_root / child_file)))
    for pair in recovery['arms']:
        control, treatment = (pair['runs'][name] for name in ('reflector', 'recovery'))
        left, right = indexed[control['run_id']], indexed[treatment['run_id']]
        if right['origin_run_id'] != left['run_id']:
            raise ValueError('Recovery comparator differs from the retained Reflector parent')
        left_exact, right_exact = control['exact_evidence'], treatment['exact_evidence']
        fields = {EAF: (EAF,), PROOF: (PROOF, 'rate'), MULTI: ('multi_source_evidence_coverage', 'mean')}
        deltas = {key: point(_lookup(right_exact, *field) - _lookup(left_exact, *field))
                  for key, field in fields.items()}
        pairs.append(_delta(left, right, deltas, 'exact-only Evidence', sources.label(recovery_path)))
    for row in v4['historical_studies']['full_roster_arms']:
        if row['architecture'] == COMPLETENESS:
            pairs.append(_delta(indexed[row['retained_origin_run_id']], indexed[row['run_id']],
                                row['matched_delta'], 'supplementary paired semantic', row['source']))
    return pairs


def _lookup(row, *keys):
    for key in keys:
        row = row[key]
    return row


def equal_arm_pairs(pairs):
    means = []
    for identity in dict.fromkeys(row['design_id'] for row in pairs):
        a, b = sorted((row for row in pairs if row['design_id'] == identity), key=lambda row: row['arm'])
        if a['evidence_basis'] != b['evidence_basis'] or [a['arm'], b['arm']] != ['A', 'B']:
            raise ValueError('Invalid equal-arm comparison')
        means.append({**{k: a[k] for k in ('design_id', 'label', 'control', 'evidence_basis')},
                      'scores': _mean_deltas(a['scores'], b['scores']),
                      'published_delta': a['published_delta'] + b['published_delta']})
    return means


def retrieval_pairs(v4, indexed, designs):
    comparisons = {(row['left_run_id'], row['right_run_id']): row for row in v4['paired_comparisons']
                   if row['comparable']}
    design_index = {row['design_id']: row for row in designs}
    risk_notes = {
        RETRIEVAL[1]: 'B: A2 unavailable after provider connection failure',
        RETRIEVAL[2]: 'B: B0 unavailable after reconciliation rejection; Multi-Source floor missed',
        RETRIEVAL[3]: 'A: AG001 unresolved-claim conflict; B: B0 unsupported endpoint correction',
    }
    pairs = []
    for design in RETRIEVAL[1:]:
        treatment = design_index[design]
        control = design_index[HYBRID]
        for before, after in zip(control['arms'], treatment['arms'], strict=True):
            row = comparisons[(before, after)]
            delta = _delta(indexed[before], indexed[after], row['paired_bounds'], 'canonical semantic',
                           indexed[after]['source'])
            verdict, = [row for row in v4['progression'] if row['architecture'] == design]
            delta.update({'progression': verdict, 'progression_note': risk_notes[design],
                          'whole_architecture_cache_saving': _whole_saving(indexed[before], indexed[after])})
            pairs.append(delta)
    return pairs


def _whole_saving(left, right):
    costs = [row['cache_aware_cost'] for row in (left, right)]
    if any(None in cost.values() for cost in costs):
        return point(None)
    saving = cache_aware_saving(*(Bounds(Decimal(str(cost['lower'])), Decimal(str(cost['upper']))) for cost in costs))
    return {'lower': float(saving.lower), 'upper': float(saving.upper)} if saving else point(None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--m1', type=Path, default=HERE / 'data/poster.json')
    parser.add_argument('--runs', type=Path, default=HERE.parents[1] / 'runs')
    parser.add_argument('--output', type=Path, default=HERE / 'quantitative/data')
    args = parser.parse_args()
    raw = args.m1.read_bytes()
    data = build(json.loads(raw), Sources(args.runs.resolve()))
    data['m1_sha256'] = sha256(raw).hexdigest()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'quantitative.json').write_text(json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + '\n')
    for section in ('architecture', 'reflection', 'retrieval', 'live_u8', 'authoring', 'rsi'):
        for name, rows in data[section].items():
            if isinstance(rows, list):
                write_csv(args.output / f'{section}_{name}.csv', rows)


if __name__ == '__main__':
    main()
