"""Read-only approval estimates and paired characterization for the dense baseline."""
import argparse
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
import json
import math
from pathlib import Path
from typing import Any, Literal

from private_client_graph.research.agent_designs import HYBRID_RECONCILIATION, RETRIEVED_HYBRID_RECONCILIATION
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.dense_contracts import FrozenDenseRetrievalPlan
from private_client_graph.research.dense_verification import require_fresh_dense_replay
from private_client_graph.research.evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, AGENT_PEAK_PRICING
from private_client_graph.research.live_accounting import benchmark_stage_grant, task_state
from private_client_graph.research.metrics import estimate_cost
from private_client_graph.research.plan import Pricing
from private_client_graph.research.provider import ModelRequest, TokenUsage, json_request_envelope
from private_client_graph.research.retrieval_progression import ArmComparison, Bounds, evaluate_progression
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.semantic_evidence.reporting import report_run

from .architecture_baseline_api import (
    ArchitectureBaselineRow, ArchitectureLeaderboard, ArchitectureReferenceRateStage, read_architecture_leaderboard,
)
from .planning import open_executable
from .run_inspection import RunDetail, read_run


@dataclass(frozen=True)
class Arm:
    name: Literal['A', 'B']
    discovery: str
    hybrid: str
    bm25: str
    graph_slots: int
    input_savings_exclusions: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Publication:
    status: str
    published: bool


BM25_GRAPH_REPORT_SHA256 = 'f375852678ab80014d20ab16e0de1120a8fc545b83b37802fa68c195609d6ed4'

ARMS = (
    Arm('A', 'ac9955fac27b5e5ca243d4daffe37579', 'e30d7cfcddec51fd8e70fcbc65b187c1',
        '9becc9f805c55108b1fd64d213c59d63', 30),
    Arm('B', '0b0fbbcfd36d597e9979df9a9dd21f79', 'b350f8f8012a5ff887e3aa55f7a484c2',
        '6e4905f708635aa485a2c210469fd63e', 28, frozenset({'v4_x001'})),
)


def review_dense_arm(bundle: Bundle, leaderboard: ArchitectureLeaderboard) -> dict:
    bundle, execution = open_executable(bundle.path.parent, bundle.path.name)
    plan, frozen, arm = _dense_arm(bundle)
    hybrid, bm25 = _controls(leaderboard, arm, plan)
    limits = benchmark_stage_grant(plan)
    receipts = {condition: row.receipt for condition, row in frozen.conditions.items() if row.receipt.admits_attempt}
    stage = plan.evidence_stage
    assert stage is not None
    comparators = _comparator_bundles(bundle.path.parent, arm, plan)
    assert plan.experiment_id is not None
    verified = _verify_comparator_graphs(bundle.path.parent, plan.experiment_id, (hybrid, bm25))
    graph_attempts = {name: _graph_attempts(other, verified[other.path.name].attempts)
                      for name, other in comparators.items()}
    estimates = _graph_estimates(graph_attempts, frozen, stage.agent_peak_pricing)
    task = task_state(bundle.task_ledger)
    past = [row.operations.judge for row in (hybrid, bm25) if row.operations.judge.reserved_attempts]
    historical_judges = [dict(run_id=row.run_id, **row.operations.judge.model_dump(mode='json')) for row in (hybrid, bm25)]
    paid = sum(item.reserved_attempts - item.unknown_usage for item in past)
    observed_cost = sum((Decimal(item.estimated_peak_usd) for item in past), Decimal(0))
    mean_judge_cost = observed_cost / paid if paid else None
    historical_count = min(stage.judge_calls, max((item.reserved_attempts for item in past), default=0))
    return {'arm': arm.name, 'run_id': bundle.path.name, 'frozen_plan_sha256': execution.digest,
            'retrieval_binding_sha256': frozen.binding.digest,
            'request_commitments': {key: value.request_sha256 for key, value in receipts.items()},
            'stage_ceilings': limits, 'shared_task': {'used': task['used'], 'cap': task['cap'],
                'proposed_cap': plan.task_call_cap, 'remaining_at_proposed_cap': plan.task_call_cap - task['used']},
            'replay': require_fresh_dense_replay(bundle),
            'graph_estimate': estimates, 'historical_judges': historical_judges,
            'judge_estimate': {'when_all_judgments_reused_usd': '0', 'historical_count_scenario': historical_count,
                'historical_count_estimated_usd': (mean_judge_cost * historical_count if mean_judge_cost is not None else None),
                'approved_count_estimated_usd': (mean_judge_cost * stage.judge_calls
                                                  if mean_judge_cost is not None else None),
                'assumption': 'Actual novel pairs are determined by the canonical evaluator after graph publication.'}}


def characterize_dense_arms(arm_a: Bundle, arm_b: Bundle, leaderboard: ArchitectureLeaderboard) -> dict:
    if leaderboard.characterization is None:
        raise ValueError('Dense evaluation requires the sealed BM25 characterization')
    reports = []
    progression = []
    for bundle, expected in zip((arm_a, arm_b), ARMS, strict=True):
        plan, frozen, arm = _dense_arm(bundle)
        if arm != expected:
            raise ValueError('Select the dense Run for Arm A followed by Arm B')
        hybrid, bm25 = _controls(leaderboard, arm, plan)
        report, gates = _characterize_arm(bundle, plan, frozen, arm, hybrid, bm25)
        reports.append(report)
        progression.append(gates)
    return {'arms': reports,
            'equal_arm_scores': {name: _mean_deltas(reports[0]['scores'][name], reports[1]['scores'][name])
                                 for name in ('dense', 'hybrid', 'bm25')},
            'equal_arm_deltas': {name: _mean_deltas(reports[0][name], reports[1][name])
                                 for name in ('versus_hybrid', 'versus_bm25')},
            'dense_q8': asdict(evaluate_progression((progression[0], progression[1]))),
            'historical_bm25_progression': {**leaderboard.characterization.model_dump(mode='json'),
                'availability_breach': 'Arm B lost A2 after a provider connection failure.'}}


def _dense_arm(bundle: Bundle) -> tuple[RunPlan, FrozenDenseRetrievalPlan, Arm]:
    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or not plan.is_dense_reconciliation or plan.evidence_stage is None
            or not isinstance(plan.retrieval, FrozenDenseRetrievalPlan) or plan.retained_discovery_lineage is None):
        raise ValueError('Expected a frozen dense Benchmark v4 Run')
    arm = next((item for item in ARMS if item.discovery == plan.retained_discovery_lineage.run_id), None)
    if arm is None or len(plan.inputs) != 35 or plan.maximum_attempts != arm.graph_slots:
        raise ValueError('Dense Run differs from the approved retained-arm roster')
    return plan, plan.retrieval, arm


def _controls(leaderboard: ArchitectureLeaderboard, arm: Arm, plan: RunPlan
              ) -> tuple[ArchitectureBaselineRow, ArchitectureBaselineRow]:
    stage = plan.evidence_stage
    assert stage is not None
    reference = leaderboard.evaluation
    if (leaderboard.characterization is None or leaderboard.characterization.progression != 'failed'
            or leaderboard.characterization.graph_report_sha256 != BM25_GRAPH_REPORT_SHA256
            or (stage.scorer, stage.reliability_policy, stage.prompt_sha256, stage.reference_sha256)
            != (reference.contract, reference.policy, reference.prompt_sha256, reference.roster_sha256)):
        raise ValueError('Dense review requires the original sealed comparator and judge commitments')
    rows = {(row.arm, row.run_id): row for row in leaderboard.rows}
    return rows[(arm.name, arm.hybrid)], rows[(arm.name, arm.bm25)]


def _comparator_bundles(root: Path, arm: Arm, plan: RunPlan, *,
                        extra: tuple[tuple[str, str, str], ...] = ()) -> dict[str, Bundle]:
    comparators = {}
    for name, identity, design in (('hybrid', arm.hybrid, HYBRID_RECONCILIATION),
                                   ('bm25', arm.bm25, RETRIEVED_HYBRID_RECONCILIATION), *extra):
        bundle = Bundle.open(root / identity)
        original = bundle.plan
        if (not isinstance(original, RunPlan) or original.run_id != identity or original.agent_design is None
                or original.agent_design.id != design or original.experiment_id != plan.experiment_id
                or original.retained_discovery_lineage != plan.retained_discovery_lineage
                or original.inputs != plan.inputs or original.settings != plan.settings):
            raise ValueError(f'Sealed {name} comparator identity, design, Sources, lineage or settings differ')
        comparators[name] = bundle
    return comparators


def _verify_comparator_graphs(root: Path, experiment_id: str,
                              rows: tuple[ArchitectureBaselineRow, ...]) -> dict[str, RunDetail]:
    verified = {}
    for row in rows:
        detail = read_run(root, experiment_id, row.run_id)
        graph = detail.benchmark_v4
        if (graph is None or graph.state != 'complete' or graph.qualified != row.qualified_graph
                or graph.consensus is None or graph.consensus.f1 != row.u8.f1):
            raise ValueError(f'Verified comparator graph does not match sealed scores for Run {row.run_id}')
        verified[row.run_id] = detail
    return verified


def _graph_estimates(comparators: dict[str, dict[str, dict]], frozen: FrozenDenseRetrievalPlan, pricing: Pricing) -> dict:
    bm25, hybrid = comparators['bm25'], comparators['hybrid']
    values = []
    for condition, row in frozen.conditions.items():
        if not row.receipt.admits_attempt:
            continue
        reference = next((attempt for attempt in (bm25.get(condition), hybrid.get(condition))
                          if attempt is not None and _usage(attempt).input_tokens is not None), None)
        if reference is None:
            continue
        previous = _usage(reference)
        old_bytes = json_request_envelope(ModelRequest.model_validate(reference['request'])) - 512
        ratio = (row.receipt.rendered_request_bytes or 0) / old_bytes
        estimate = previous.model_copy(update={'input_tokens': math.ceil((previous.input_tokens or 0) * ratio),
            'cached_tokens': math.ceil(previous.cached_tokens * ratio) if previous.cached_tokens is not None else None})
        cost = estimate_cost(estimate, pricing)
        if cost is not None:
            values.append(cost)
    return {'known_estimated_usd': sum(values), 'estimated_slots': len(values),
            'unknown_slots': frozen.maximum_attempts - len(values),
            'assumption': 'Same-Condition historical inputs and cache usage scaled by the exact rendered byte ratio; '
                          'historical output tokens carried forward.'}


def _characterize_arm(bundle: Bundle, plan: RunPlan, frozen: FrozenDenseRetrievalPlan, arm: Arm,
                      hybrid: ArchitectureBaselineRow, bm25: ArchitectureBaselineRow) -> tuple[dict, ArmComparison]:
    root = bundle.path.parent
    assert plan.experiment_id is not None
    dense = read_run(root, plan.experiment_id, bundle.path.name)
    sem = report_run(root, bundle.path.name)
    stage = plan.evidence_stage
    assert stage is not None
    if (dense.benchmark_v4 is None or dense.benchmark_v4.qualified is None or dense.benchmark_v4.consensus is None
            or dense.benchmark_v4.state != 'complete'
            or sem['evaluator']['prompt_sha256'] != stage.prompt_sha256):
        raise ValueError('Dense characterization requires a terminal graph roster and the frozen judge')
    comparators = _comparator_bundles(root, arm, plan)
    verified = _verify_comparator_graphs(root, plan.experiment_id, (hybrid, bm25))
    publication = _publication(dense)
    transitions = {key: _transitions(_publication(verified[other.path.name]), publication)
                   for key, other in comparators.items()}
    settled = _semantic_settled(sem)
    after = _metric_bounds(dense.benchmark_v4.qualified.f1, sem.get('score_bounds', {}) if settled else {})
    before = _metric_bounds(hybrid.qualified_graph.f1, hybrid.semantic.score_bounds.model_dump())
    lexical = _metric_bounds(bm25.qualified_graph.f1, bm25.semantic.score_bounds.model_dump())
    control_attempts = _graph_attempts(comparators['hybrid'], verified[arm.hybrid].attempts)
    dense_attempts = _graph_attempts(bundle, dense.attempts)
    lexical_attempts = _graph_attempts(comparators['bm25'], verified[arm.bm25].attempts)
    attempts_by_design = {'hybrid': control_attempts, 'bm25': lexical_attempts, 'dense': dense_attempts}
    historical_cost = {'hybrid': hybrid.operations.reference_rate_cost.incremental,
                       'bm25': bm25.operations.reference_rate_cost.incremental}
    normalized = {key: _cost_bounds(rows, AGENT_PEAK_PRICING, historical_cost.get(key))
                  for key, rows in attempts_by_design.items()}
    uncached_rates = AGENT_PEAK_PRICING.model_copy(update={'cached_input_per_million': AGENT_PEAK_PRICING.input_per_million})
    uncached = {key: _cost_bounds(rows, uncached_rates, historical_cost.get(key))
                for key, rows in attempts_by_design.items()}
    gates = ArmComparison(before, after, normalized['hybrid'], normalized['dense'],
        _matched_input_savings(control_attempts, dense_attempts, arm.input_savings_exclusions),
        dense.benchmark_v4.consensus.f1 == hybrid.u8.f1 == 1,
        tuple(transitions['hybrid']['newly_unavailable']),
        compatible_model=_serving_models_match(control_attempts, dense_attempts))
    return {'arm': arm.name, 'scores': {name: {key: asdict(value) for key, value in scores.items()}
        for name, scores in (('dense', after), ('hybrid', before), ('bm25', lexical))},
            'evaluation_state': sem['state'], 'evaluation_settled': settled, 'unresolved_bounds': sem.get('score_bounds'),
            'versus_hybrid': _deltas(before, after), 'versus_bm25': _deltas(lexical, after),
            'availability': transitions,
            'u8': {'dense': dense.benchmark_v4.consensus.model_dump(mode='json'),
                   'dense_citations': dense.benchmark_v4.consensus_evidence.model_dump(mode='json'),
                   'hybrid': hybrid.u8.model_dump(mode='json'), 'bm25': bm25.u8.model_dump(mode='json')},
            'cache_aware_reconciliation_usd': {key: asdict(value) for key, value in normalized.items()},
            'uncached_reconciliation_usd': {key: asdict(value) for key, value in uncached.items()},
            'matched_input_saving': gates.matched_input_saving,
            'matched_input_savings_exclusions': sorted(arm.input_savings_exclusions),
            'compatible_model': gates.compatible_model,
            'operations': {'dense': dense.pipeline_usage.model_dump(mode='json') if dense.pipeline_usage else None,
                           'hybrid': hybrid.operations.model_dump(mode='json'), 'bm25': bm25.operations.model_dump(mode='json')},
            'semantic_operations': sem.get('operations'),
            'context_compression': {key: _matched_compression(rows, frozen) for key, rows in (
                ('hybrid', control_attempts), ('bm25', lexical_attempts))},
            'context': {condition: {'disposition': value.receipt.disposition, 'documentary_bytes': value.receipt.documentary_bytes,
                'budget_bytes': value.receipt.documentary_limit, 'rendered_request_bytes': value.receipt.rendered_request_bytes}
                for condition, value in frozen.conditions.items()},
            'local_timing': [json.loads(path.read_text()) for path in sorted((bundle.path / 'dense-timings').glob('*.json'))]}, gates


def _semantic_settled(report: dict) -> bool:
    return (report['state'] in ('complete', 'complete_with_failures')
            and not report.get('campaign_stop') and not report.get('evaluation_hold')
            and all(outcome['status'] not in ('awaiting_receipt', 'unattempted', 'interrupted')
                    for target in report['targets'] for outcome in target.get('assessments', ())))


def _metric_bounds(graph_f1: float, semantic_bounds: dict) -> dict[str, Bounds]:
    result = {'qualified_graph_f1': Bounds.point(str(graph_f1))}
    for metric in ('evidence_adjusted_f1', 'evidence_support', 'proof_completion', 'multi_source_coverage'):
        bound = semantic_bounds.get(metric)
        if bound and bound['lower'] is not None and bound['upper'] is not None:
            result[metric] = Bounds(Decimal(str(bound['lower'])), Decimal(str(bound['upper'])))
    return result


def _deltas(before: dict[str, Bounds], after: dict[str, Bounds]) -> dict:
    return {metric: asdict(after[metric].difference(bound)) for metric, bound in before.items() if metric in after}


def _mean_deltas(left: dict, right: dict) -> dict:
    return {metric: {edge: (value[edge] + right[metric][edge]) / 2 for edge in ('lower', 'upper')}
            for metric, value in left.items() if metric in right}


def _graph_attempts(bundle: Bundle, attempts: Sequence[dict]) -> dict[str, dict]:
    assert isinstance(bundle.plan, RunPlan)
    conditions = {slot.reconciliation_attempt_id: slot.sample_id.removesuffix('_fresh_01')
                  for slot in bundle.plan.planned_slots if slot.reconciliation_attempt_id is not None}
    return {conditions[attempt['attempt_id']]: attempt for attempt in attempts if attempt['attempt_id'] in conditions}


def _usage(attempt: dict) -> TokenUsage:
    return TokenUsage.model_validate((attempt.get('response') or {}).get('usage') or {})


def _matched_compression(control: dict[str, dict], frozen: FrozenDenseRetrievalPlan) -> dict:
    rows: dict[str, list[tuple[int, int]]] = {'qualified': [], 'u8': []}
    for condition, attempt in control.items():
        documentary = frozen.conditions[condition].receipt.rendered_request_bytes
        if documentary is not None:
            scope = 'u8' if condition == 'v4_u8' else 'qualified'
            before = json_request_envelope(ModelRequest.model_validate(attempt['request'])) - 512
            rows[scope].append((before, documentary))
    return {scope: {'matched_conditions': len(pair), 'control_bytes': sum(before for before, _ in pair),
                    'dense_bytes': sum(after for _, after in pair),
                    'absolute_bytes_saved': sum(before - after for before, after in pair)}
            for scope, pair in rows.items()}


def _cost_bounds(attempts: dict[str, dict], pricing: Pricing,
                 historical: ArchitectureReferenceRateStage | None = None, *,
                 output_tokens: int = AGENT_OUTPUT_LIMIT) -> Bounds:
    amounts = {attempt['attempt_id']: estimate_cost(_usage(attempt), pricing) for attempt in attempts.values()}
    unknown = {attempt_id for attempt_id, value in amounts.items() if value is None}
    known = sum((Decimal(str(value)) for value in amounts.values() if value is not None), Decimal(0))
    if historical is None:
        maximum = pricing.maximum_context_usd(AGENT_INPUT_LIMIT, output_tokens, len(unknown))
    else:
        sealed_bound = historical.additional_unknown_usage_peak_bound_usd
        if unknown != {item.attempt_id for item in historical.usage_unknown} or (unknown and sealed_bound is None):
            raise ValueError('Historical unknown usage differs from the sealed comparator cost bounds')
        maximum = Decimal(sealed_bound) if sealed_bound is not None else Decimal(0)
    return Bounds(known, known + maximum)


def _matched_input_savings(control: dict[str, dict], treatment: dict[str, dict],
                           excluded: frozenset[str] = frozenset()) -> Decimal | None:
    control_tokens = treatment_tokens = 0
    for condition in control.keys() - excluded:
        before = _usage(control[condition]).input_tokens
        after = _usage(treatment.get(condition, {})).input_tokens
        if before is None or after is None:
            return None
        control_tokens += before
        treatment_tokens += after
    return 1 - Decimal(treatment_tokens) / Decimal(control_tokens) if control_tokens else None


def _serving_models_match(control: dict[str, dict], treatment: dict[str, dict]) -> bool:
    def identity(attempts: dict[str, dict]) -> set[tuple[Any, Any]]:
        return {(row['response'].get('returned_model'),
                 row['response'].get('raw_response', {}).get('response_metadata', {}).get('system_fingerprint'))
                for row in attempts.values() if row['status'] == 'completed'}
    expected = identity(control)
    return bool(expected) and all(model and fingerprint for model, fingerprint in expected) and identity(treatment) == expected


def _publication(detail: RunDetail) -> dict[str, Publication]:
    outcomes = {row.sample_id.removesuffix('_fresh_01'): Publication(row.result.status, row.status == 'scored')
                for row in detail.observations if row.result is not None}
    if len(outcomes) != len(detail.observations):
        raise ValueError('Publication transitions require the complete settled roster')
    return outcomes


def _transitions(before: dict[str, Publication], after: dict[str, Publication]) -> dict:
    if before.keys() != after.keys():
        raise ValueError('Dense and control publication rosters differ')
    return {'newly_unavailable': [key for key in before if before[key].published and not after[key].published],
            'newly_available': [key for key in before if not before[key].published and after[key].published],
            'outcome_transitions': {key: [before[key].status, after[key].status] for key in before if before[key] != after[key]}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path)
    parser.add_argument('--bm25', required=True, type=Path)
    parser.add_argument('mode', choices=('review', 'characterize'))
    parser.add_argument('bundles', nargs='+', type=Path)
    args = parser.parse_args()
    leaderboard = read_architecture_leaderboard(args.baseline.resolve(), args.bm25.resolve())
    bundles = [Bundle.open(path.resolve()) for path in args.bundles]
    if args.mode == 'review' and len(bundles) == 1:
        result = review_dense_arm(bundles[0], leaderboard)
    elif args.mode == 'characterize' and len(bundles) == 2:
        result = characterize_dense_arms(bundles[0], bundles[1], leaderboard)
    else:
        parser.error('Select one frozen Run to review or two settled Runs in A, B order to characterize')
    print(json.dumps(result, indent=2, allow_nan=False, default=str))


if __name__ == '__main__':
    main()
