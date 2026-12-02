"""Render a sealed consolidated projection as a human-readable campaign report."""
import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path

from private_client_graph.research.artifacts import checksum

METRICS = {
    'evidence_adjusted_f1': 'Evidence-Adjusted F1',
    'evidence_support': 'Evidence Support',
    'proof_completion': 'Proof Completion',
    'multi_source_coverage': 'Multi-Source Coverage',
}


def _percent(value: float | None) -> str:
    return 'Unavailable' if value is None else f'{value:.2%}'


def _bounds(bounds: dict, *, delta: bool = False) -> str:
    lower, upper = bounds['lower'], bounds['upper']
    if lower is None or upper is None:
        return 'Unavailable'
    if delta:
        lower_text, upper_text = (f'{round(value * 100, 2) or 0:+.2f}' for value in (lower, upper))
        return lower_text if lower == upper else f'{lower_text} to {upper_text}'
    return _percent(lower) if lower == upper else f'{_percent(lower)} to {_percent(upper)}'


def _money(value) -> str:
    return f'US${Decimal(str(value)):.6f}'


def _cash_and_usage(row: dict) -> list[str]:
    retained = row['operations']['graph']
    cost = row['operations']['reference_rate_cost']
    judge = row['operations']['judge']
    own, inherited = cost['incremental'], cost['inherited']
    lower = Decimal(str(own['known_estimated_usd'])) + Decimal(str(inherited['known_estimated_usd']))
    potential = sum(Decimal(stage.get('additional_unknown_usage_peak_bound_usd', '0'))
                    for stage in (own, inherited))
    price = _money(lower) if potential == 0 else f'{_money(lower)} to {_money(lower + potential)}'
    inputs, outputs, cached = (retained['full_pipeline']['tokens'][key]
                              for key in ('input_tokens', 'output_tokens', 'cached_tokens'))
    tokens = 'Usage incomplete' if inputs is None or outputs is None else (
        f'{inputs:,} / {outputs:,}' + (f' ({cached:,} cached)' if cached is not None else ''))
    seconds = retained['full_pipeline_seconds']
    elapsed = 'Unavailable' if seconds is None else f'{seconds:.1f}'
    return [row['label'], row['arm'], str(retained['incremental']['attempts']),
            str(retained['full_pipeline']['attempts']), tokens, elapsed, _money(own['known_estimated_usd']),
            price, str(judge['reserved_attempts']), _money(judge['bound_usd'])]


def _table(heading: str, columns: list[str], rows: list[list[str]]) -> str:
    lines = [[*columns], ['---'] * len(columns), *rows]
    return f'## {heading}\n\n' + '\n'.join('| ' + ' | '.join(row) + ' |' for row in lines)


def _verdicts(row: dict) -> list[str]:
    warnings = Counter(warning['status'] for warning in row['semantic']['warnings'])
    return [row['label'], row['arm'], row['semantic']['state'],
            ', '.join(f'{status} ({count})' for status, count in sorted(warnings.items())) or 'None']


def _u8(row: dict) -> list[str]:
    result = row['u8']
    count = result['matched_citations']
    return [row['label'], row['arm'], result['outcome'], _percent(result['f1']),
            'Unavailable' if count is None else f"{count}/{result['reference_citations']}"]


def _matter_changes(row: dict) -> list[str]:
    improved, regressed = [], []
    for matter in row['matters']:
        delta = matter.get('graph_f1_delta')
        if delta:
            (improved if delta > 0 else regressed).append(f"{matter['matter']} ({delta * 100:+.1f} pp)")
    failures = sorted(failure['condition'] for matter in row['matters']
                      for failure in matter['worst_failure_conditions'])
    return [row['label'], row['arm'], ', '.join(failures) or 'None',
            ', '.join(improved) or 'None', ', '.join(regressed) or 'None']


def _comparisons(data: dict) -> str:
    runs = {row['run_id']: row for row in data['rows']}
    rows = []
    for comparison in data['comparisons']:
        left = runs[comparison['left_run_id']]
        right = runs[comparison['right_run_id']]
        bounds = comparison['paired_bounds'] or {}
        graph_delta = 100 * (right['qualified_graph']['f1'] - left['qualified_graph']['f1'])
        rows.append([right['label'], comparison['arm'], left['label'],
            'Shared upstream' if comparison['shared_upstream'] else 'Observational',
            f'{graph_delta:+.2f}',
            *[_bounds(bounds[key], delta=True) if key in bounds else 'Withheld' for key in METRICS]])
    return _table('Matched changes in percentage points',
        ['Design', 'Arm', 'Control', 'Lineage', 'Qualified Graph F1', *METRICS.values()], rows)


def render(data: dict) -> str:
    rows, cost = data['rows'], data['campaign']
    state = 'All 14 retained phases settled.' if data['state'] == 'complete' else f"Hard stop retained. {cost['stop']}"
    intro = (
        '# Benchmark v4 consolidated architecture evaluation\n\n'
        f"{state} The shared evaluator used the frozen 34 qualified Conditions, 71 formal proof targets, "
        '30 Multi-Source targets and a separate U8 diagnostic. All intervals use the same judge and scoring '
        'commitments. The lower endpoint uses exact and validated semantic credit. The upper endpoint also '
        'admits unresolved eligible member credit. Historical verdicts and receipts remain in their original custody.\n\n'
        f"New evaluation spent {cost['reserved_attempts']} of {cost['maximum_attempts']} approved reservations. "
        f"Cache-adjusted peak estimate for recorded usage was {_money(cost['estimated_peak_usd'])}. "
        f"The conservative total was {_money(cost['bound_usd'])} against {_money(cost['authorized_usd'])}. "
        f"{cost['unknown_usage']} reservations have unknown usage and retain the full per-slot allowance. "
        'There were zero upstream reruns and zero retries. [Frozen audit](../preapproval-v1/compatibility-audit.md) · '
        '[Sealed machine report](consolidated-results.json) · [DeepSeek peak rates](https://api-docs.deepseek.com/quick_start/pricing/)'
    )
    scores = _table('Qualified Conditions', [
        'Design', 'Version', 'Arm', 'Published', 'Qualified Graph F1', *METRICS.values()],
        [[row['label'], str(row['version']), row['arm'],
          f"{row['qualified_graph']['valid_graphs']}/{row['qualified_graph']['inputs']}",
          _percent(row['qualified_graph']['f1']),
          *[_bounds(row['semantic']['score_bounds'][key]) for key in METRICS]] for row in rows])
    u8 = _table('U8 consensus diagnostic',
        ['Design', 'Arm', 'Outcome', 'Graph F1', 'Adjudicated citations matched'], [_u8(row) for row in rows])
    operations = _table('Retained architecture and new judge operations', [
        'Design', 'Arm', 'Incremental architecture calls', 'Full architecture calls',
        'Input / output tokens', 'Pipeline seconds', 'Known incremental peak cost',
        'Full architecture peak cost', 'New judge calls', 'New judge bound'],
        [_cash_and_usage(row) for row in rows])
    warnings = _table('Semantic assessment warnings',
        ['Design', 'Arm', 'State', 'Warnings'], [_verdicts(row) for row in rows])
    matters = _table('Per-Matter graph changes and publication failures',
        ['Design', 'Arm', 'Failed Conditions', 'F1 gains against retained parent',
         'F1 declines against retained parent'], [_matter_changes(row) for row in rows])
    return '\n\n'.join((intro, scores, _comparisons(data), u8, operations, warnings, matters)) + '\n'


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    raw = (args.directory / 'consolidated-results.json').read_bytes()
    seal = json.loads((args.directory / 'consolidated-results-sha256.json').read_text())
    if checksum(raw) != seal:
        raise ValueError('The sealed results have changed')
    print(render(json.loads(raw)), end='')


if __name__ == '__main__':
    main()
