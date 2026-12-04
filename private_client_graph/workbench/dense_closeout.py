"""Project settled dense Benchmark v4 evidence into an owner-only leaderboard capsule."""
import argparse
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
import json

from private_client_graph.research.artifacts import Bundle, checksum, write_json_once
from private_client_graph.research.benchmark_v4_operations import BenchmarkStageUsage
from private_client_graph.research.evidence_stage import JUDGE_CONTEXT_LIMIT
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.semantic_evidence.assessment import open_plan, publish_directory
from private_client_graph.research.semantic_evidence.reporting import report_run
from private_client_graph.research.semantic_evidence.store import entry
from .architecture_baseline_api import ArchitectureBaselineRow, ArchitectureReferenceRateStage, read_architecture_leaderboard
from .dense_experiment import ARMS, Arm, characterize_dense_arms
from .dense_leaderboard import DenseLeaderboardCapsule, append_dense_characterization
from .run_inspection import read_run


def publish_dense_closeout(baseline: Path, bm25: Path, report_path: Path, destination: Path,
                           bundles: Sequence[Bundle], diagnostics: Sequence[Path]) -> Path:
    board = read_architecture_leaderboard(baseline, bm25)
    a, b = bundles
    raw = report_path.read_bytes()
    retained = json.loads(raw)
    replay = characterize_dense_arms(a, b, board)
    if any(json.loads(json.dumps(value, default=str)) != retained[key] for key, value in replay.items()):
        raise ValueError('Retained paired report differs from canonical replay')
    controls = {row.run_id: row for row in board.rows}
    rows = [_dense_row(bundle, arm, controls[arm.hybrid], arm_report)
            for bundle, arm, arm_report in zip(bundles, ARMS, replay['arms'], strict=True)]
    inspections = [_inspection(bundle, arm, arm_report, trace)
                   for bundle, arm, arm_report, trace in zip(bundles, ARMS, replay['arms'], diagnostics, strict=True)]
    comparisons = [_comparison(arm, row.run_id, left, deltas)
                   for arm, row, report in zip(ARMS, rows, replay['arms'], strict=True)
                   for left, deltas in ((arm.hybrid, report['versus_hybrid']), (arm.bm25, report['versus_bm25']))]
    verdict = replay['dense_q8']
    capsule = DenseLeaderboardCapsule.model_validate({
        'bm25_projection_sha256': checksum((bm25 / 'projection.json').read_bytes()),
        'paired_report_sha256': checksum(raw), 'progression': verdict['outcome'], 'failed_gates': verdict['failed'],
        'inconclusive_gates': verdict['inconclusive'], 'rows': rows, 'comparisons': comparisons, 'runs': inspections,
    })
    with publish_directory(destination) as staging:
        report = staging / 'paired-report.json'
        report.write_bytes(raw)
        report.chmod(0o600)
        projection = staging / 'projection.json'
        write_json_once(projection, capsule.model_dump(mode='json'))
        write_json_once(staging / 'projection-sha256.json', checksum(projection.read_bytes()))
        append_dense_characterization(board, staging, bm25_projection_sha256=capsule.bm25_projection_sha256)
    return destination


def _dense_row(bundle: Bundle, arm: Arm, control: ArchitectureBaselineRow, report: dict) -> ArchitectureBaselineRow:
    assert isinstance(bundle.plan, RunPlan) and bundle.plan.experiment_id is not None
    experiment = bundle.plan.experiment_id
    detail = read_run(bundle.path.parent, experiment, bundle.path.name)
    summary, graph, design = detail.benchmark_v4, detail.pipeline_usage, detail.agent_design
    if (summary is None or summary.state != 'complete' or summary.qualified is None or summary.consensus is None
            or graph is None or design is None or detail.benchmark is None):
        raise ValueError('Dense leaderboard requires a complete graph roster')
    failures: dict[str, list[dict]] = defaultdict(list)
    for condition in detail.benchmark.observations:
        if condition.outcome != 'scored':
            failures[condition.family].append({'condition': condition.condition, 'outcome': condition.outcome})
    matters = []
    for before in control.matters:
        after = summary.by_matter[before.matter]
        matters.append({'matter': before.matter, 'conditions': after.inputs, 'published': after.valid_graphs,
            'graph_f1': after.f1, 'graph_f1_delta': after.f1 - before.graph_f1,
            'publication_delta': after.valid_graphs - before.published,
            'worst_failure_conditions': failures[before.matter]})
    assessment = report_run(bundle.path.parent, bundle.path.name)
    normalized = report['cache_aware_reconciliation_usd']['dense']
    if normalized['lower'] != normalized['upper']:
        raise ValueError('Dense closeout requires complete receipt-derived reconciliation usage')
    reference = ArchitectureReferenceRateStage(known_estimated_usd=float(normalized['lower']), usage_unknown=[])
    return ArchitectureBaselineRow.model_validate({
        'architecture': design.id, 'version': design.version, 'label': design.name, 'arm': arm.name, 'run_id': detail.id,
        'qualified_graph': summary.qualified, 'matters': matters,
        'u8': {'outcome': next(iter(summary.consensus.outcomes)), 'f1': summary.consensus.f1,
               'matched_citations': summary.consensus_evidence.matched_citations,
               'reference_citations': summary.consensus_evidence.reference_citations},
        'semantic': {key: assessment[key] for key in ('state', 'score_bounds', 'warnings', 'campaign_stop')},
        'operations': {'graph': graph, 'judge': _judge_operations(bundle, assessment, graph.evidence_assessment),
            'reference_rate_cost': {'incremental': reference, 'inherited': control.operations.reference_rate_cost.inherited}},
    })


def _judge_operations(bundle: Bundle, assessment: dict, usage: BenchmarkStageUsage | None) -> dict:
    if usage is None or usage.unpriced_attempts or usage.estimated_cost is None:
        raise ValueError('Dense closeout requires complete receipt-derived judge usage')
    plan, _, _ = open_plan(entry(bundle.path.parent, bundle.path.name))
    tokens = usage.tokens
    assert tokens.input_tokens is not None and tokens.output_tokens is not None
    uncached = (tokens.input_tokens * plan.pricing.input_per_million
                + tokens.output_tokens * plan.pricing.output_per_million) / 1_000_000
    operations = assessment['operations']
    return {'reserved_attempts': operations['reserved_attempts'], 'sealed_attempts': operations['completed_attempts'],
        'valid_outcomes': sum(outcome['status'] == 'judged' and 'provider' in outcome
                              for target in assessment['targets'] for outcome in target.get('assessments', ())),
        'unknown_usage': 0, 'tokens': tokens, 'provider_seconds': usage.provider_seconds,
        'estimated_peak_usd': str(usage.estimated_cost), 'known_uncached_peak_usd': str(uncached),
        'bound_usd': str(plan.pricing.maximum_context_usd(JUDGE_CONTEXT_LIMIT, plan.max_output_tokens, plan.max_calls))}


def _inspection(bundle: Bundle, arm: Arm, report: dict, diagnostics: Path) -> dict:
    assert isinstance(bundle.plan, RunPlan)
    trace = json.loads(diagnostics.read_bytes())
    dense = trace['dense']
    if dense['run'] != bundle.path.name or trace['bm25']['run'] != arm.bm25 or dense['condition_count'] != 35:
        raise ValueError('Retrieval diagnostics differ from the settled Runs')
    coverage = dense['qualified_coverage']
    timing: dict[str, dict[str, float | int]] = defaultdict(lambda: {'wall_seconds': 0, 'matrix_builds': 0, 'matrix_reuses': 0})
    for item in report['local_timing']:
        phase = timing[item['phase']]
        for measure in phase:
            phase[measure] += item[measure]
    return {'run_id': bundle.path.name, 'experiment_id': bundle.plan.experiment_id,
        'availability': [{'comparator': label, **{key: report['availability'][control][key]
                        for key in ('newly_unavailable', 'newly_available')}}
                        for label, control in (('Full-context Hybrid', 'hybrid'), ('BM25', 'bm25'))],
        'local_retrieval': [{'phase': phase, **values} for phase, values in sorted(timing.items())],
        'proof_coverage': {'proof_targets': dense['qualified_targets'], 'excerpts_complete': coverage['excerpt']['complete_targets'],
            'worker_quotations_complete': coverage['worker']['complete_targets'], 'combined_complete': coverage['union']['complete_targets'],
            'u8_retrieved_reference_quotes': dense['u8_reference_quotes_in_selected_passages']}}


def _comparison(arm: Arm, run_id: str, control: str, deltas: dict) -> dict:
    return {'arm': arm.name, 'architecture': 'dense-hybrid-reconciliation', 'left_run_id': control,
        'right_run_id': run_id, 'shared_upstream': True, 'comparable': True,
        'paired_bounds': {metric: {'lower': bound['lower'], 'upper': bound['upper'],
                                  'determinate': bound['lower'] == bound['upper']}
                          for metric, bound in deltas.items() if metric != 'qualified_graph_f1'}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('baseline', 'bm25', 'report', 'destination'):
        parser.add_argument(f'--{flag}', required=True, type=Path)
    parser.add_argument('--diagnostics', required=True, type=Path, nargs=2, metavar=('ARM_A', 'ARM_B'))
    parser.add_argument('runs', type=Path, nargs=2)
    args = parser.parse_args()
    print(publish_dense_closeout(args.baseline.resolve(), args.bm25.resolve(), args.report.resolve(),
                                 args.destination.resolve(), [Bundle.open(path.resolve()) for path in args.runs],
                                 args.diagnostics))


if __name__ == '__main__':
    main()
