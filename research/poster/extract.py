"""Build deterministic JSON and CSV tables from local retained synthetic artifacts."""
import argparse
import csv
import json
import os
from pathlib import Path

from benchmark_v4 import export_v4
from other_populations import benchmark_v5, live_u8
from sources import Sources

HERE = Path(__file__).resolve().parent


def write_csv(path: Path, rows: list[dict]) -> None:
    def flatten(row, prefix=''):
        result = {}
        for key, value in row.items():
            name = f'{prefix}{key}'
            if isinstance(value, dict):
                result.update(flatten(value, f'{name}.'))
            elif isinstance(value, list):
                result[name] = json.dumps(value, separators=(',', ':'))
            else:
                result[name] = value
        return result

    flat = [flatten(row) for row in rows]
    fields = list(dict.fromkeys(key for row in flat for key in row))
    with path.open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fields, lineterminator='\n')
        writer.writeheader()
        writer.writerows(flat)


def export(runs: Path, custody: Path, output: Path) -> None:
    sources = Sources(runs)
    v4 = export_v4(sources, custody)
    u8, u8_attempts = live_u8(sources)
    studies, qualification, trajectory, assessments = benchmark_v5(sources)
    data = {
        'schema_version': 1, 'benchmark_v4': v4,
        'live_u8': {'arms': u8, 'attempts': u8_attempts},
        'benchmark_v5': {'authoring_studies': studies, 'qualification': qualification,
                         'rsi_trajectory': trajectory, 'rsi_assessments': assessments},
        'input_sha256': sources.digests,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / 'poster.json').write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + '\n')
    for prefix, tables in (
        ('v4', {key: v4[key] for key in ('designs', 'arms', 'conditions', 'proof_targets', 'retrieval_savings')}),
        ('v4', {key: v4['historical_studies'][key]
                for key in ('full_roster_arms', 'supplementary_designs', 'reflector_variants', 'selector_verdicts')}),
        ('u8', data['live_u8']), ('v5', data['benchmark_v5']),
    ):
        for name, rows in tables.items():
            write_csv(output / f'{prefix}_{name}.csv', rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs', type=Path, default=HERE.parents[1] / 'runs')
    parser.add_argument('--custody', type=Path, default=os.environ.get('PCG_BENCHMARK_V4_CUSTODY'),
                        help='Owner-only Benchmark v4 input and reference custody')
    parser.add_argument('--output', type=Path, default=HERE / 'data')
    args = parser.parse_args()
    if args.custody is None:
        parser.error('Set PCG_BENCHMARK_V4_CUSTODY or supply --custody')
    export(args.runs.resolve(), args.custody.resolve(), args.output.resolve())


if __name__ == '__main__':
    main()
