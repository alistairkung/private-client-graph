"""Project canonical Benchmark v4 outputs into the read-only campaign report."""
from collections import Counter
from decimal import Decimal
from typing import Mapping

from private_client_graph.research.agent_designs import get_agent_design
from private_client_graph.research.semantic_evidence.assessment import Receipt
from private_client_graph.research.semantic_evidence.comparison import compare_reports

SLOT_CEILING = Decimal('0.03168')
RATES = Decimal('1.32'), Decimal('3.96')
CACHED_RATE = Decimal('0.044')


def accounting(reserved: int, receipts: list[Receipt]) -> dict:
    tokens: Counter[str] = Counter(input_tokens=0, output_tokens=0, cached_tokens=0)
    known = 0
    for receipt in receipts:
        if receipt.response is None:
            continue
        usage = receipt.response.usage
        if (usage.input_tokens is None or usage.output_tokens is None
                or usage.input_tokens < 0 or usage.output_tokens < 0):
            continue
        known += 1
        cached = usage.cached_tokens or 0
        tokens.update(input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                      cached_tokens=cached if 0 <= cached <= usage.input_tokens else 0)
    unknown = reserved - known
    uncached = (tokens['input_tokens'] * RATES[0] + tokens['output_tokens'] * RATES[1]) / 1_000_000
    adjusted = uncached - tokens['cached_tokens'] * (RATES[0] - CACHED_RATE) / 1_000_000
    return {
        'reserved_attempts': reserved, 'sealed_attempts': len(receipts), 'unknown_usage': unknown,
        'tokens': dict(tokens), 'provider_seconds': sum(receipt.latency_seconds for receipt in receipts),
        'estimated_peak_usd': str(adjusted), 'known_uncached_peak_usd': str(uncached),
        'bound_usd': str(uncached + unknown * SLOT_CEILING),
    }


def _matters(run: dict) -> list[dict]:
    deltas = run.get('qualified_matter_deltas_vs_retained_parent', {})
    failures: dict[str, list[dict]] = {}
    for condition in run['qualified_conditions']:
        if condition['outcome'] != 'scored':
            failures.setdefault(condition['matter'], []).append(
                {key: condition[key] for key in ('condition', 'outcome')})
    return [
        {'matter': matter, **metrics, 'graph_f1_delta': deltas.get(matter, {}).get('graph_f1'),
         'publication_delta': deltas.get(matter, {}).get('published_graphs'),
         'worst_failure_conditions': failures.get(matter, [])}
        for matter, metrics in run['qualified_matter_observations'].items()
    ]


def _row(run: dict, semantic: dict, usage: dict) -> dict:
    consensus = run['run_roster_result']['consensus']
    evidence = run['run_roster_result']['consensus_evidence']
    u8 = {
        'outcome': next(iter(consensus['outcomes'])),
        'f1': consensus['f1'] if consensus['valid_graphs'] else None,
        **{key: evidence[key] for key in ('matched_citations', 'reference_citations')},
    }
    return {
        **{key: run[key] for key in ('architecture', 'version', 'arm', 'run_id', 'qualified_graph')},
        'label': get_agent_design(run['architecture'], version=run['version']).label.name,
        'u8': u8, 'matters': _matters(run),
        'semantic': {key: semantic[key] for key in ('state', 'score_bounds', 'warnings', 'campaign_stop')},
        'operations': {
            'graph': run['verified_operations'], 'judge': usage, 'reference_rate_cost': run['reference_rate_cost'],
        },
    }


def _comparisons(matrix: dict, reports: Mapping[str, dict], stopped: bool) -> list[dict]:
    if stopped:
        return []
    result = []
    extraction = {run['arm']: run['run_id'] for run in matrix['run_matrix'] if run['architecture'] == 'extractor-v1'}
    for run in matrix['run_matrix']:
        origin = run['verified_operations']['origin_run_id']
        if not origin and run['architecture'] == 'extractor-v1':
            continue
        control = origin or extraction[run['arm']]
        comparison = compare_reports(reports[control], reports[run['run_id']])
        result.append({
            'arm': run['arm'], 'architecture': run['architecture'], 'left_run_id': control,
            'right_run_id': run['run_id'], 'shared_upstream': origin is not None,
            'comparable': comparison['comparable'], 'paired_bounds': comparison.get('paired_bounds'),
        })
    return result


def consolidated(matrix: dict, reports: Mapping[str, dict], operations: Mapping[str, dict],
                 campaign: dict, *, stop: str | None) -> dict:
    variant = matrix['judge_variants'][matrix['recommended_judge_variant']]
    return {
        'state': 'complete' if stop is None else 'incomplete',
        'evaluation': {
            'contract': matrix['evaluation_contract'], 'policy': matrix['evaluation_policy'],
            'prompt_sha256': variant['prompt_sha256'], 'roster_sha256': matrix['roster_commitment'],
            'qualified_reference_sha256': matrix['qualified_reference_commitment'],
            'scorer_sha256': matrix['scorer_commitment'],
        },
        'roster': {'qualified_conditions': 34, 'formal_targets': 71, 'multi_source_targets': 30, 'u8': 'U8'},
        'rows': [_row(run, reports[run['run_id']], operations[run['run_id']]) for run in matrix['run_matrix']],
        'campaign': {**campaign, 'stop': stop},
        'comparisons': _comparisons(matrix, reports, stop is not None),
    }
