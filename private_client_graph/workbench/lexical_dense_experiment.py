"""Review frozen lexical–dense spending proposals and characterize settled matched Runs."""
import argparse
from dataclasses import asdict
from decimal import Decimal
import json
from pathlib import Path

from private_client_graph.research.agent_designs import (
    DENSE_HYBRID_RECONCILIATION, LEXICAL_DENSE_HYBRID_RECONCILIATION,
)
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v4 import BenchmarkWorkload, configured_custody, load_workload
from private_client_graph.research.benchmark_v4_discovery_origin import DiscoveryOrigin, verify_discovery_origin
from private_client_graph.research.evidence_stage import AGENT_PEAK_PRICING, PAIR_DERIVATION, PAIR_JUDGE_CALL_LIMIT, EvidenceStage
from private_client_graph.research.lexical_dense_contracts import FrozenLexicalDenseRetrievalPlan
from private_client_graph.research.lexical_dense_diagnostics import (
    describe_roster, estimate_reconciliation_spend,
)
from private_client_graph.research.lexical_dense_verification import require_fresh_lexical_dense_replay
from private_client_graph.research.live_accounting import benchmark_stage_grant, plan_digest, task_state
from private_client_graph.research.metrics import estimate_cost
from private_client_graph.research.plan import Pricing
from private_client_graph.research.provider import ModelRequest, TokenUsage, json_request_envelope
from private_client_graph.research.retrieval_diagnostics import diagnose_condition
from private_client_graph.research.retrieval_progression import ArmComparison, Bounds, evaluate_progression
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.semantic_evidence.reporting import report_run

from .architecture_baseline_api import ArchitectureBaselineRow, ArchitectureLeaderboard, read_architecture_leaderboard
from .dense_experiment import (
    ARMS, Arm, _comparator_bundles, _controls, _cost_bounds, _deltas, _graph_attempts, _matched_input_savings,
    _mean_deltas, _metric_bounds, _publication, _semantic_settled, _serving_models_match, _transitions, _usage,
    _verify_comparator_graphs,
)
from .planning import open_executable
from .run_inspection import RunDetail, read_run

DENSE_PAIRED_REPORT_SHA256 = '91b7235f8de9122b56c7f8f016bd17f13a3e26141d1d07afc25f5996ca176bea'
COMPARATORS = ('hybrid', 'bm25', 'dense')
DESIGNS = (*COMPARATORS, 'lexical_dense')
# Dense closeout inventories carried into the agreed authorization design.
DENSE_JUDGE_REUSE = {'A': {'reused': 200, 'carried_failures': 1}, 'B': {'reused': 221, 'carried_failures': 2}}


def review_lexical_dense_arm(bundle: Bundle, leaderboard: ArchitectureLeaderboard) -> dict:
    """Verify a spending proposal and report its frozen scope without opening an invocation."""
    bundle, execution = open_executable(bundle.path.parent, bundle.path.name)
    plan, retrieval, arm = _lexical_dense_arm(bundle)
    replay = require_fresh_lexical_dense_replay(bundle)
    controls, _, attempts = _verified_controls(bundle, plan, arm, leaderboard)
    stage = plan.evidence_stage
    assert stage is not None
    ceilings = benchmark_stage_grant(plan)
    task = task_state(bundle.task_ledger)
    roster = _review_roster(plan, retrieval)
    request_bytes = {condition: row['rendered_request_bytes'] for condition, row in roster.items()
                     if row['attempt_id'] is not None}
    historical = _historical_graph_usage(attempts)
    graph = {scope: estimate_reconciliation_spend(
                {key: value for key, value in request_bytes.items() if (key == 'v4_u8') == (scope == 'u8')},
                historical, stage.agent_peak_pricing)
             for scope in ('qualified', 'u8')}
    graph['total'] = estimate_reconciliation_spend(request_bytes, historical, stage.agent_peak_pricing)
    judge = _judge_estimates(arm, controls, stage)
    remaining = plan.task_call_cap - task['used']
    return {
        'arm': arm.name, 'run_id': bundle.path.name, 'frozen_plan_sha256': execution.digest,
        'accounting_plan_sha256': plan_digest(bundle),
        'retrieval_binding_sha256': retrieval.binding.digest,
        'request_commitments': {key: value['request_sha256'] for key, value in roster.items()
                                if value['attempt_id'] is not None},
        'roster': roster, 'replay': replay,
        'stage_ceilings': ceilings,
        'peak_exposure_usd': Decimal(ceilings['graph_usd_ceiling']) + Decimal(ceilings['judge_usd_ceiling']),
        'shared_task': {'used': task['used'], 'cap': task['cap'], 'proposed_cap': plan.task_call_cap,
                        'remaining_at_proposed_cap': remaining,
                        'headroom_after_full_proposal': remaining - ceilings['invocation_cap']},
        'graph_estimate': graph, 'judge_estimate': judge,
        'graph_peak_tariff': stage.agent_peak_pricing.model_dump(mode='json'),
        'judge_contract': stage.model_dump(mode='json', exclude={'agent_peak_pricing'}),
    }


def characterize_lexical_dense_arms(arm_a: Bundle, arm_b: Bundle, leaderboard: ArchitectureLeaderboard) -> dict:
    """Compare the frozen treatments in arm order and apply Q8 to the Hybrid comparison."""
    reports = []
    gates = []
    for bundle, expected in zip((arm_a, arm_b), ARMS, strict=True):
        plan, retrieval, arm = _lexical_dense_arm(bundle)
        if arm != expected:
            raise ValueError('Select the lexical–dense Run for Arm A followed by Arm B')
        report, progression = _characterize_arm(bundle, plan, retrieval, arm, leaderboard)
        reports.append(report)
        gates.append(progression)
    assert leaderboard.characterization is not None and leaderboard.dense_characterization is not None
    return {
        'arms': reports,
        'equal_arm_scores': {name: _mean_deltas(reports[0]['scores'][name], reports[1]['scores'][name])
                             for name in DESIGNS},
        'equal_arm_deltas': {name: _mean_deltas(reports[0]['deltas'][name], reports[1]['deltas'][name])
                             for name in COMPARATORS},
        'lexical_dense_q8': asdict(evaluate_progression((gates[0], gates[1]))),
        'historical_bm25_progression': leaderboard.characterization.model_dump(mode='json'),
        'historical_dense_progression': leaderboard.dense_characterization.model_dump(mode='json'),
    }


def _characterize_arm(bundle: Bundle, plan: RunPlan, retrieval: FrozenLexicalDenseRetrievalPlan, arm: Arm,
                      leaderboard: ArchitectureLeaderboard) -> tuple[dict, ArmComparison]:
    root = bundle.path.parent
    assert plan.experiment_id is not None and plan.evidence_stage is not None
    treatment = read_run(root, plan.experiment_id, bundle.path.name)
    summary = treatment.benchmark_v4
    if (summary is None or summary.state != 'complete' or summary.qualified is None or summary.consensus is None
            or summary.combined is None or summary.combined.inputs != 35 or summary.qualified.inputs != 34):
        raise ValueError('Lexical–dense characterization requires the completed 35-Condition graph roster')
    semantic = report_run(root, bundle.path.name)
    if semantic['evaluator']['prompt_sha256'] != plan.evidence_stage.prompt_sha256:
        raise ValueError('Lexical–dense characterization requires the frozen semantic judge')
    controls, details, attempts = _verified_controls(bundle, plan, arm, leaderboard)
    attempts['lexical_dense'] = _graph_attempts(bundle, treatment.attempts)
    publication = _publication(treatment)
    transitions = {name: _transitions(_publication(detail), publication) for name, detail in details.items()}
    scores = {name: _metric_bounds(row.qualified_graph.f1, row.semantic.score_bounds.model_dump())
              for name, row in controls.items()}
    scores['lexical_dense'] = _metric_bounds(summary.qualified.f1, semantic.get('score_bounds', {}))
    settled = _semantic_settled(semantic)
    cache_cost, uncached_cost = _normalized_costs(attempts, controls, plan)
    savings = _matched_input_savings(attempts['hybrid'], attempts['lexical_dense'], arm.input_savings_exclusions)
    compatible = _serving_models_match(attempts['hybrid'], attempts['lexical_dense'])
    comparison = ArmComparison(
        scores['hybrid'], _progression_treatment_scores(scores['lexical_dense'], settled=settled),
        cache_cost['hybrid'], cache_cost['lexical_dense'], savings,
        summary.consensus.f1 == controls['hybrid'].u8.f1 == 1,
        tuple(transitions['hybrid']['newly_unavailable']), compatible_model=compatible,
    )
    return {
        'arm': arm.name, 'run_id': bundle.path.name,
        'condition_count': summary.combined.inputs, 'qualified_condition_count': summary.qualified.inputs,
        'scores': {name: {key: asdict(bound) for key, bound in values.items()} for name, values in scores.items()},
        'deltas': {name: _deltas(scores[name], scores['lexical_dense']) for name in COMPARATORS},
        'semantic_state': semantic['state'], 'semantic_settled': settled,
        'unsettled_credit_bounds': semantic.get('score_bounds'),
        'availability': transitions,
        'publication': {name: {key: asdict(value) for key, value in _publication(detail).items()}
                        for name, detail in {**details, 'lexical_dense': treatment}.items()},
        'u8': {
            'lexical_dense': {'graph': summary.consensus.model_dump(mode='json'),
                              'citations': summary.consensus_evidence.model_dump(mode='json')},
            **{name: row.u8.model_dump(mode='json') for name, row in controls.items()},
        },
        'cache_aware_reconciliation_usd': {name: asdict(bound) for name, bound in cache_cost.items()},
        'uncached_reconciliation_usd': {name: asdict(bound) for name, bound in uncached_cost.items()},
        'matched_input_saving': savings, 'compatible_model': compatible,
        'matched_input_savings_exclusions': sorted(arm.input_savings_exclusions),
        'usage': {name: _usage_by_scope(attempts[name], detail)
                  for name, detail in {**details, 'lexical_dense': treatment}.items()},
        'operations': {
            'lexical_dense': treatment.pipeline_usage.model_dump(mode='json') if treatment.pipeline_usage else None,
            **{name: row.operations.model_dump(mode='json') for name, row in controls.items()},
        },
        'semantic_operations': semantic.get('operations'),
        'retrieval': _retrieval_diagnostics(bundle, plan, retrieval, details),
    }, comparison


def _progression_treatment_scores(scores: dict[str, Bounds], *, settled: bool) -> dict[str, Bounds]:
    return scores if settled else {'qualified_graph_f1': scores['qualified_graph_f1']}


def _normalized_costs(attempts: dict[str, dict[str, dict]], controls: dict[str, ArchitectureBaselineRow], plan: RunPlan
                      ) -> tuple[dict[str, Bounds], dict[str, Bounds]]:
    uncached = AGENT_PEAK_PRICING.model_copy(update={'cached_input_per_million': AGENT_PEAK_PRICING.input_per_million})
    historical = {name: row.operations.reference_rate_cost.incremental for name, row in controls.items()}
    def costs(pricing: Pricing) -> dict[str, Bounds]:
        return {name: _cost_bounds(rows, pricing, historical.get(name), output_tokens=plan.graph_output_tokens)
                for name, rows in attempts.items()}

    return costs(AGENT_PEAK_PRICING), costs(uncached)


def _usage_by_scope(attempts: dict[str, dict], detail: RunDetail) -> dict:
    pricing = Pricing.model_validate(detail.pricing) if detail.pricing is not None else None
    scopes = {}
    for scope in ('qualified', 'u8'):
        conditions = {condition: _attempt_usage(row, pricing) for condition, row in attempts.items()
                      if (condition == 'v4_u8') == (scope == 'u8')}
        scopes[scope] = {
            'conditions': conditions,
            'known_receipt_derived_usd': sum((Decimal(str(row['receipt_derived_usd']))
                for row in conditions.values() if row['receipt_derived_usd'] is not None), Decimal(0)),
            'unknown_usage': [condition for condition, row in conditions.items() if row['receipt_derived_usd'] is None],
        }
    return scopes


def _attempt_usage(row: dict, pricing: Pricing | None) -> dict:
    usage = _usage(row)
    return {'status': row['status'], 'tokens': usage.model_dump(mode='json'),
            'rendered_request_bytes': (json_request_envelope(ModelRequest.model_validate(row['request'])) - 512
                                       if row.get('request') else None),
            'provider_seconds': row.get('provider_seconds'), 'receipt_derived_usd': estimate_cost(usage, pricing)}


def _retrieval_diagnostics(bundle: Bundle, plan: RunPlan, retrieval: FrozenLexicalDenseRetrievalPlan,
                           details: dict[str, RunDetail]) -> dict:
    custody = configured_custody()
    if custody is None:
        raise ValueError('Lexical–dense diagnostics require verified private Benchmark v4 custody')
    workload = load_workload(custody)
    comparator_bundles = {name: Bundle.open(bundle.path.parent / details[name].id) for name in ('bm25', 'dense')}
    historical = {name: _historical_diagnostics(other, workload, list(retrieval.conditions))
                  for name, other in comparator_bundles.items()}
    with bundle.execution_lock(read_only=True):
        origin = verify_discovery_origin(bundle, workload)
        if not isinstance(origin, DiscoveryOrigin):
            raise ValueError('Lexical–dense diagnostics require the verified Discovery origin')
        conditions = describe_roster(bundle.path.name, plan.settings, retrieval, workload, origin, historical)
    return {
        'qualified': {key: row for key, row in conditions.items() if key != 'v4_u8'},
        'u8': conditions['v4_u8'],
        'local_timing': {
            'lexical_dense': _timing_files(bundle, 'lexical-dense-timings'),
            'bm25': _timing_files(comparator_bundles['bm25'], 'retrieval-timings'),
            'dense': _timing_files(comparator_bundles['dense'], 'dense-timings'),
        },
    }


def _historical_diagnostics(bundle: Bundle, workload: BenchmarkWorkload, conditions: list[str]) -> dict:
    from .historical_retrieval import read_historical_diagnostics

    archived = read_historical_diagnostics(bundle, conditions)
    if archived is not None:
        return archived
    return {condition: diagnose_condition(bundle, workload, condition) for condition in conditions}


def _timing_files(bundle: Bundle, directory: str) -> list[dict]:
    return [json.loads(path.read_text()) for path in sorted((bundle.path / directory).glob('*.json'))]



def _lexical_dense_arm(bundle: Bundle) -> tuple[RunPlan, FrozenLexicalDenseRetrievalPlan, Arm]:
    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or plan.agent_design is None or plan.agent_design.id != LEXICAL_DENSE_HYBRID_RECONCILIATION
            or plan.retained_discovery_lineage is None or not isinstance(plan.retrieval, FrozenLexicalDenseRetrievalPlan)
            or plan.evidence_stage is None or plan.evidence_stage.derivation_version != PAIR_DERIVATION):
        raise ValueError('Expected a frozen lexical–dense Benchmark v4 Run with the canonical evidence stage')
    arm = next((item for item in ARMS if item.discovery == plan.retained_discovery_lineage.run_id), None)
    if (arm is None or plan.run_id != bundle.path.name or plan.experiment_id is None or len(plan.inputs) != 35
            or set(plan.retrieval.conditions) != {row.sample_id for row in plan.inputs}
            or plan.maximum_attempts != plan.retrieval.maximum_attempts):
        raise ValueError('Lexical–dense Run differs from the approved retained-arm roster')
    return plan, plan.retrieval, arm


def _verified_controls(bundle: Bundle, plan: RunPlan, arm: Arm, leaderboard: ArchitectureLeaderboard
                       ) -> tuple[dict[str, ArchitectureBaselineRow], dict[str, RunDetail], dict[str, dict[str, dict]]]:
    hybrid, bm25 = _controls(leaderboard, arm, plan)
    dense_seal = leaderboard.dense_characterization
    if dense_seal is None or dense_seal.paired_report_sha256 != DENSE_PAIRED_REPORT_SHA256:
        raise ValueError('Lexical–dense comparison requires the original sealed dense characterization')
    dense = next((row for row in leaderboard.rows if row.arm == arm.name
                  and row.architecture == DENSE_HYBRID_RECONCILIATION), None)
    if dense is None or dense.run_id not in {row.run_id for row in dense_seal.runs}:
        raise ValueError('The same-arm sealed dense comparator is missing')
    rows = dict(zip(COMPARATORS, (hybrid, bm25, dense), strict=True))
    root = bundle.path.parent
    comparators = _comparator_bundles(root, arm, plan, extra=(('dense', dense.run_id, DENSE_HYBRID_RECONCILIATION),))
    assert plan.experiment_id is not None
    verified = _verify_comparator_graphs(root, plan.experiment_id, tuple(rows.values()))
    details = {name: verified[comparator.path.name] for name, comparator in comparators.items()}
    for name, detail in details.items():
        graph = detail.benchmark_v4
        assert graph is not None
        if (graph.combined is None or graph.combined.inputs != 35 or rows[name].qualified_graph.inputs != 34
                or graph.consensus_evidence.reference_citations != rows[name].u8.reference_citations
                or graph.consensus_evidence.matched_citations != rows[name].u8.matched_citations):
            raise ValueError(f'Comparator {detail.id} differs from the sealed Condition or U8 citation scope')
    attempts = {name: _graph_attempts(other, details[name].attempts) for name, other in comparators.items()}
    return rows, details, attempts


def _review_roster(plan: RunPlan, retrieval: FrozenLexicalDenseRetrievalPlan) -> dict:
    attempt_ids = {slot.sample_id.removesuffix('_fresh_01'): slot.reconciliation_attempt_id
                   for slot in plan.planned_slots}
    return {condition: {'attempt_id': attempt_ids[condition], 'disposition': row.receipt.disposition,
                        'receipt_sha256': row.receipt_sha256, 'request_sha256': row.receipt.request_sha256,
                        'rendered_request_bytes': row.receipt.rendered_request_bytes,
                        'provider_input_envelope': row.receipt.input_envelope}
            for condition, row in retrieval.conditions.items()}


def _historical_graph_usage(attempts: dict[str, dict[str, dict]]) -> dict[str, list[tuple[int, TokenUsage]]]:
    by_condition: dict[str, list[tuple[int, TokenUsage]]] = {}
    for rows in attempts.values():
        for condition, attempt in rows.items():
            if attempt.get('request'):
                rendered = json_request_envelope(ModelRequest.model_validate(attempt['request'])) - 512
                by_condition.setdefault(condition, []).append((rendered, _usage(attempt)))
    return by_condition


def _judge_estimates(arm: Arm, controls: dict[str, ArchitectureBaselineRow], stage: EvidenceStage) -> dict:
    histories = {name: row.operations.judge for name, row in controls.items()}
    known = sum(value.reserved_attempts - value.unknown_usage for value in histories.values())
    mean = (sum(Decimal(value.estimated_peak_usd) for value in histories.values()) / known) if known else None
    counts = {'all_judgments_reused': 0, 'bm25_retained_graph_reuse_proxy': 0,
              'dense_same_arm_novel': histories['dense'].reserved_attempts,
              'proposal_fully_used': stage.judge_calls, 'ui_default_fully_used': PAIR_JUDGE_CALL_LIMIT}
    return {
        'historical_judges': {name: {'run_id': controls[name].run_id, **value.model_dump(mode='json')}
                              for name, value in histories.items()},
        'dense_same_arm_reuse_inventory': DENSE_JUDGE_REUSE[arm.name],
        'scenarios': {name: {'attempts': count, 'estimated_usd': 0 if count == 0 else count * mean if mean is not None else None,
                             'peak_usd': stage.pricing.maximum_context_usd(
                                 stage.judge_context_tokens or stage.judge_input_tokens, stage.judge_output_tokens, count)}
                      for name, count in counts.items()},
        'assumption': 'Use same-arm verified judge usage. The canonical evaluator counts novel pairs after graph '
                      'publication. Insufficient allowance holds the complete payable inventory.',
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path)
    parser.add_argument('--bm25', required=True, type=Path)
    parser.add_argument('--dense', required=True, type=Path)
    parser.add_argument('mode', choices=('review', 'characterize'))
    parser.add_argument('bundles', nargs='+', type=Path)
    args = parser.parse_args()
    leaderboard = read_architecture_leaderboard(args.baseline.resolve(), args.bm25.resolve(), args.dense.resolve())
    bundles = [Bundle.open(path.resolve()) for path in args.bundles]
    if args.mode == 'review' and len(bundles) == 1:
        result = review_lexical_dense_arm(bundles[0], leaderboard)
    elif args.mode == 'characterize' and len(bundles) == 2:
        result = characterize_lexical_dense_arms(bundles[0], bundles[1], leaderboard)
    else:
        parser.error('Select one frozen Run to review or two settled Runs in A, B order to characterize')
    print(json.dumps(result, indent=2, allow_nan=False, default=str))


if __name__ == '__main__':
    main()
