"""Freeze the two Case plans for each approved synthetic reflection scenario."""

import argparse
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import subprocess

import yaml

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.case import CasePlan, preflight_case
from private_client_graph.research.benchmark_v5.contracts import CaseRequest
from private_client_graph.research.benchmark_v5.storage import Journal
from private_client_graph.research.benchmark_v5.workflow import planned_capacity
from private_client_graph.research.retained_inputs import value_digest


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / 'research/protocols/benchmark-v5-feasibility/matched-reflection-progress.yml'
PROTOCOL = ROOT / 'docs/workflows/benchmark-v5-matched-reflection-progress.md'


def comparable_plans(path: Path) -> tuple[list[tuple[str, str, CasePlan]], Path]:
    profile = yaml.safe_load(path.read_text())
    if profile['version'] != 'pcg-v5-matched-reflection-comparison-v1':
        raise ValueError('Unknown matched reflection comparison')
    base_path = path.with_name(profile['base_case'])
    base = yaml.safe_load(base_path.read_text())
    order = [tuple(row) for row in profile['order']]
    scenarios = profile['scenarios']
    expected = {(scenario, arm) for scenario in scenarios for arm in ('control', 'progress')}
    if set(order) != expected or len(order) != len(expected):
        raise ValueError('The comparison order must include both arms once per scenario')
    if any(first[0] != second[0] for first, second in zip(order[::2], order[1::2], strict=True)):
        raise ValueError('Run both arms of a scenario consecutively')
    if not order or order[0][0] != profile['pilot']:
        raise ValueError('The committed pilot pair must run first')
    jobs = []
    for scenario, arm in order:
        request = deepcopy(base)
        request['reflection_draft'] = scenarios[scenario]
        if arm == 'progress':
            request['coordination']['reflection']['progress'] = profile['progress']
        initial = preflight_case(CaseRequest.model_validate(request))
        capacity = route_capacity(initial)
        request['limits'].update(attempts=capacity['attempts'], max_usd=capacity['usd'],
                                 total_input_tokens=capacity['input_tokens'],
                                 total_output_tokens=capacity['completion_tokens'])
        jobs.append((scenario, arm, preflight_case(CaseRequest.model_validate(request))))
    return jobs, base_path


def route_capacity(plan: CasePlan) -> dict:
    request = plan.request
    routes = planned_capacity(request.qualification, Journal(ROOT, request.limits, None, replay=True), request)
    return {'attempts': len(routes), 'usd': str(sum((route.reservation for route in routes), Decimal(0))),
            'input_tokens': sum(route.input_limit for route in routes),
            'completion_tokens': sum(route.output_limit for route in routes),
            'dispatch_seconds': request.limits.seconds}


def _aggregate_ceilings(entries: list[dict]) -> dict:
    totals = {field: sum(row['capacity'][field] for row in entries)
              for field in ('attempts', 'input_tokens', 'completion_tokens', 'dispatch_seconds')}
    totals['usd'] = str(sum((Decimal(row['capacity']['usd']) for row in entries), Decimal(0)))
    return totals


def freeze(output: Path) -> None:
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip():
        raise ValueError('Freeze the matched comparison from a clean checkout')
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    jobs, base = comparable_plans(PROFILE)
    output.mkdir(mode=0o700, parents=True)
    entries = []
    for scenario, arm, plan in jobs:
        request = plan.request
        assert request.reflection_draft is not None
        key = f'{scenario}-{arm}'
        name = f'{key}.json'
        (output / name).write_text(request.model_dump_json(indent=2) + '\n')
        entries.append({'scenario': scenario, 'arm': arm, 'request': name, 'request_key': key,
                        'plan_digest': plan.digest, 'draft_digest': value_digest(request.reflection_draft.model_dump(mode='json')),
                        'capacity': route_capacity(plan)})
    commitment = {'version': 'pcg-v5-matched-reflection-comparison-v1', 'git_sha': revision, 'jobs': entries,
                  'files': {str(path.relative_to(ROOT)): checksum(path.read_bytes()) for path in (PROFILE, base, PROTOCOL)},
                  'aggregate_ceilings': _aggregate_ceilings(entries)}
    comparison_digest = value_digest(commitment)
    (output / 'proposed-authorization.json').write_text(json.dumps(
        {**commitment, 'commitment_digest': comparison_digest, 'authorized': False}, indent=2) + '\n')
    pilot = {'version': 'pcg-v5-matched-reflection-pilot-v1', 'git_sha': revision,
             'comparison_commitment_digest': comparison_digest, 'jobs': entries[:2],
             'aggregate_ceilings': _aggregate_ceilings(entries[:2])}
    (output / 'proposed-pilot-authorization.json').write_text(json.dumps(
        {**pilot, 'commitment_digest': value_digest(pilot), 'authorized': False}, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='New directory for six resolved requests and the proposed authorization')
    freeze(parser.parse_args().output)
