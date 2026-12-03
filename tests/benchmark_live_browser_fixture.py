"""Synthetic inputs and substituted provider outcomes for the Benchmark browser lifecycle."""
import json
import os
from pathlib import Path

from research.test_benchmark_v4 import _consensus, _full_evidence_fixture, workload

from private_client_graph.research import benchmark_v4, provider
from private_client_graph.research.semantic_evidence import assessment, reporting
from private_client_graph.workbench import benchmark_v4 as workbench


def install_workload():
    sample_workload, predictions = _full_evidence_fixture(workload.__wrapped__())

    def synthetic_workload(_):
        return sample_workload

    benchmark_v4.load_workload = synthetic_workload
    workbench.load_workload = synthetic_workload
    assessment.load_workload = synthetic_workload
    reporting.load_workload = synthetic_workload
    return sample_workload, predictions


def substitute_benchmark_provider(fallback):
    samples, predictions = install_workload()

    def graph(request, **kwargs):
        if not request.sources or request.sources not in [sample.sources for sample in samples.inputs]:
            return fallback(request, **kwargs)
        if len(request.sources) == 65:
            result = _consensus()
        else:
            index = next(i for i, sample in enumerate(samples.inputs) if request.sources == sample.sources)
            result = predictions[samples.roster.inputs[index].id][1]
        payload = result.model_dump(mode='json')
        if request.stage in ('graph_worker', 'evidence_worker'):
            offset = int(request.stage == 'evidence_worker')
            payload = {'relationships': payload['relationships'][offset::2], 'findings': []}
        return provider.ModelResponse(payload=payload, returned_model=request.settings.model,
                                      usage=provider.TokenUsage(input_tokens=100, cached_tokens=0, output_tokens=20))

    def judge(_system, user, **_):
        packet = json.loads(user)
        pairs, exact, occurrences = packet['pairs'], packet['exact_context_pairs'], packet['occurrences']
        if 'context' in packet:
            pairs = [dict(zip(('member_id', 'quotation_id'), row)) for row in pairs]
            exact = [dict(zip(('member_id', 'quotation_id'), row)) for row in exact]
            occurrences = {quote: [{'id': row[0]} for row in rows] for quote, rows in occurrences.items()}
        response = {'decisions': [{**pair, 'verdict': 'Equivalent', 'reason': 'Same documentary statement.',
            'material_differences': [], 'occurrences': [
                {'id': row['id'], 'basis': 'standalone', 'citations': []}
                for row in occurrences[pair['quotation_id']]]} for pair in pairs],
            'exact_context_reviews': [{**pair, 'flags': []} for pair in exact]}
        if packet['relationship'][0] == 'Parent 0':
            response = {'decisions': [], 'exact_context_reviews': []}
        return provider.ModelResponse(returned_model='deepseek-v4-pro',
            raw_response={'content': json.dumps(response), 'response_metadata': {'finish_reason': 'stop'}},
            usage=provider.TokenUsage(input_tokens=200, cached_tokens=0, output_tokens=40))

    provider.invoke_deepseek = graph
    assessment.invoke_deepseek_json = judge


def install_leaderboard(root: Path) -> None:
    from research.test_architecture_baseline_api import _capsule, _row
    from private_client_graph.research.agent_designs import get_agent_design
    from private_client_graph.research.artifacts import checksum, write_json_once

    baseline = root / 'architecture-baseline-fixture'
    _capsule(baseline)
    raw = (baseline / 'consolidated-results.json').read_bytes()
    design = get_agent_design('bm25-hybrid-reconciliation').label
    rows = [_row(f'bm25-{arm}', arm, design.id, design.name, design.version) for arm in ('A', 'B')]
    comparisons = []
    for row in rows:
        row['semantic']['score_bounds']['multi_source_coverage'] = {
            'lower': .60, 'upper': .70, 'determinate': False}
        row['semantic']['state'] = 'complete_with_failures'
        comparisons.append({'arm': row['arm'], 'architecture': design.id,
            'left_run_id': f"hybrid-reconciliation-{row['arm']}", 'right_run_id': row['run_id'],
            'shared_upstream': True, 'comparable': True})
    ext = root / 'bm25-characterization-fixture'
    ext.mkdir(mode=0o700)
    projection = ext / 'projection.json'
    write_json_once(projection, {'baseline_sha256': checksum(raw), 'graph_report_sha256': 'a' * 64,
                                'state': 'settled_with_bounds', 'progression': 'failed', 'rows': rows,
                                'comparisons': comparisons})
    write_json_once(ext / 'projection-sha256.json', checksum(projection.read_bytes()))
    os.environ['PCG_BENCHMARK_V4_ARCHITECTURE_BASELINE'] = str(baseline)
    os.environ['PCG_BENCHMARK_V4_BM25_CHARACTERIZATION'] = str(ext)


def install_ci_cost_results(root: Path) -> None:
    from private_client_graph.research.agent_designs import get_agent_design
    from private_client_graph.research.artifacts import write_json_once
    from private_client_graph.research.benchmark_v4_operations import BenchmarkStageUsage
    from private_client_graph.workbench.benchmark_cost import BenchmarkCostResult

    directory = root / 'ci-benchmark-cost'
    directory.mkdir(mode=0o700)
    for identity, name, cost in [('a' * 32, 'CI fixture', .12), ('b' * 32, 'Missing usage', None)]:
        design = get_agent_design('extractor-v2').label.model_copy(update={'name': name})
        row = BenchmarkCostResult(run_id=identity, artifact_sha256='c' * 64, scope_sha256='d' * 64,
            scoring_sha256='e' * 64, design=design, qualified_f1=.85, graphs_published=32,
            qualified_conditions=34, provider='substituted', cost=BenchmarkStageUsage(attempts=4,
                estimated_cost=cost, currency='USD', unpriced_attempts=int(cost is None),
                tokens=provider.TokenUsage(input_tokens=100, output_tokens=20, cached_tokens=0),
                provider_seconds=6.0))
        write_json_once(directory / f'{identity}.json', row.model_dump(mode='json'))
