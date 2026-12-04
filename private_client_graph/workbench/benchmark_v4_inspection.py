"""Project retained Benchmark v4 outcomes into the existing graph and Evidence inspector."""
from collections import Counter
from typing import TYPE_CHECKING

from benchmark_v3.evaluation_protocol import ConditionResult
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v4 import BenchmarkWorkload, EvaluationInput
from private_client_graph.research.benchmark_v4_discovery_origin import DiscoveryOrigin, ReflectionOrigin
from private_client_graph.research.benchmark_v4_run import VerifiedV4Run, evaluate_retained_run
from private_client_graph.research.benchmark_v4_operations import benchmark_v4_operations, estimate_at_reference_rate
from private_client_graph.research.evidence_quality import report_evidence_quality
from private_client_graph.research.plan import Pricing
from private_client_graph.research.provider import ModelRequest
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.run_plan import RunPlan
from .benchmark_contracts import (
    BenchmarkCondition, BenchmarkRun, ExpectedRelationship, condition_metrics,
    condition_relationship_outcomes, project_qualified_condition, attributed_quotes,
)
from .benchmark_v4 import load_private_workload, run_pricing, workload_metadata
from .run_evaluation_contracts import Coverage
from .parallel_discovery_inspection import project_parallel_discovery
from .partial_pipeline_cost import describe_partial_pipeline_cost
from .reconciliation_inspection import project_reconciliation_inspection
from .reflection_inspection import project_reflection_inspection
from .recovery_inspection import project_recovery_inspection

if TYPE_CHECKING:
    from .run_inspection import RunDetail, RunObservation


def attach_benchmark_v4(detail: 'RunDetail', bundle: Bundle) -> None:
    assert isinstance(bundle.plan, RunPlan) and bundle.plan.benchmark_v4_sha256
    workload = load_private_workload()
    retained = evaluate_retained_run(bundle, workload, attempts=detail.attempts)
    mixed, results = retained.evaluation, retained.results
    detail.benchmark_v4 = mixed.summary
    detail.quality = report_evidence_quality(mixed.qualified, workload.qualified, results, mixed=mixed.summary).quality
    detail.pipeline_usage = benchmark_v4_operations(retained, detail.attempts, bundle.plan.pricing,
                                                   live=bundle.plan.kind == 'live_experiment', bundle=bundle)
    if mixed.summary.state == 'complete' and mixed.summary.observation_origin == 'live':
        _attach_cost_coverage(detail, bundle, retained)
    detail.evaluation.full_pipeline_cost = detail.pipeline_usage.full_pipeline.estimated_cost
    detail.evaluation.full_pipeline_cost_reason = (
        'Estimate includes all incurred pipeline calls and any inherited extraction.'
        if detail.evaluation.full_pipeline_cost is not None else
        'Full pipeline estimate requires pricing and usage for every incurred attempt.')
    detail.benchmark = BenchmarkRun.from_protocol(mixed.qualified, workload.qualified,
                                                  workload.family_details, results, include_coverage=True)
    projections = [*detail.benchmark.observations,
                   _consensus_condition(workload, mixed.consensus, results.get(mixed.consensus.condition))]
    detail.execution_progress = _execution_progress(projections)
    origin = retained.origin
    own_attempts = {row['attempt_id']: row for row in detail.attempts}
    worker_attempts = ({row['attempt_id']: row for row in origin.attempts}
                       if isinstance(origin, (DiscoveryOrigin, ReflectionOrigin)) else own_attempts)
    for observation, condition, template, slot in zip(
            detail.observations, projections, bundle.plan.inputs, bundle.plan.planned_slots, strict=True):
        consensus = condition.role == 'consensus'
        outcome = mixed.consensus if consensus else mixed.qualified.conditions[condition.condition]
        observation.recovery = project_recovery_inspection(observation.result, own_attempts)
        observation.sources = template.sources
        observation.benchmark = condition
        observation.status = condition.outcome
        observation.reason = condition.failure_detail
        if slot.worker_attempt_ids is not None:
            assert template.sources is not None
            observation.parallel_discovery = project_parallel_discovery(
                slot.worker_attempt_ids, worker_attempts, template.sources, observation.result)
        elif isinstance(origin, ReflectionOrigin):
            assert template.sources is not None
            observation.parallel_discovery = project_parallel_discovery(
                origin.worker_attempt_ids[slot.sample_id], worker_attempts, template.sources,
                origin.parent_results[slot.sample_id])
            attempt = own_attempts.get(slot.reflection_attempt_id) if slot.reflection_attempt_id is not None else None
            observation.reflection = project_reflection_inspection(bundle.plan, origin, slot, observation.result, attempt)
        elif isinstance(origin, DiscoveryOrigin):
            assert template.sources is not None
            observation.parallel_discovery = project_parallel_discovery(
                origin.worker_attempt_ids[slot.sample_id], worker_attempts, template.sources, None)
            attempt = own_attempts.get(slot.reconciliation_attempt_id) if slot.reconciliation_attempt_id else None
            # The canonical replay above verified the retained retrieved request against its receipt.
            verified_request = (ModelRequest.model_validate(attempt['request'])
                if bundle.plan.retrieval is not None and attempt is not None and observation.result is None else None)
            observation.reconciliation = project_reconciliation_inspection(bundle.plan, origin, slot,
                observation.result, attempt, verified_request=verified_request)
        observation.relationships = condition_relationship_outcomes(condition, outcome.graph,
            observation.result.state if observation.result else None, score_provenance=not consensus)


def _execution_progress(conditions: list[BenchmarkCondition]) -> Coverage:
    outcomes = Counter(condition.outcome for condition in conditions)
    return Coverage(planned=len(conditions), scored=outcomes['scored'],
        pending=outcomes['not_attempted'], uncertain=outcomes['uncertain'],
        failed=outcomes['provider_failure'] + outcomes['parse_failure'] + outcomes['validation_failure'])


def _attach_cost_coverage(detail: 'RunDetail', bundle: Bundle, retained: VerifiedV4Run) -> None:
    from .run_inspection import ReferenceCostEstimate

    assert isinstance(bundle.plan, RunPlan) and detail.pipeline_usage is not None
    pricing = None if bundle.plan.evidence_stage else _reference_pricing(bundle.plan)
    if pricing is not None:
        total = estimate_at_reference_rate(retained, detail.attempts, pricing, bundle=bundle)
        if total is not None:
            detail.reference_cost = ReferenceCostEstimate(total=total, currency=pricing.currency,
                source_url=pricing.source_url, retrieved_at=pricing.retrieved_at)
    if detail.pipeline_usage.full_pipeline.unpriced_attempts and detail.reference_cost is None:
        detail.partial_pipeline_cost = describe_partial_pipeline_cost(bundle, retained, pricing)


def _reference_pricing(plan: RunPlan) -> Pricing | None:
    try:
        pricing = run_pricing()
    except ValueError:
        return None
    return pricing if pricing is not None and pricing.model == plan.settings.model else None


def inspect_frozen_input(workload: BenchmarkWorkload, identity: str) -> 'RunObservation | None':
    from .run_inspection import RunObservation
    for index, (item, sample) in enumerate(zip(workload.roster.inputs, workload.inputs, strict=True)):
        if item.id == identity:
            break
    else:
        return None
    expected_count = len(sample.truth.relationships)
    row = ConditionResult(item.matter, identity, 'not_attempted', expected_count, 0, 0)
    condition = _unmeasured_condition(workload, item, index, row)
    return RunObservation(id=identity, sample_id=sample.sample_id, case_id=item.matter,
        configuration='full_context', repetition=0, status='not_attempted', sources=sample.sources,
        metadata=workload_metadata(workload.roster)[item.sample_id], benchmark=condition)


def _unmeasured_condition(workload: BenchmarkWorkload, item: EvaluationInput, index: int,
                          row: ConditionResult) -> BenchmarkCondition:
    if item.reference_methodology == 'consensus_adjudication':
        return _consensus_condition(workload, row, None)
    condition = workload.qualified[index]
    saved = condition.frozen.saved
    planned = ConditionResult(item.matter, item.id, 'not_attempted', row.expected_edges,
        len(saved.sufficient_evidence), sum(proof.joint_only for proof in saved.sufficient_evidence))
    return project_qualified_condition(condition, planned, workload.family_details[item.matter], None)


def _consensus_condition(workload: BenchmarkWorkload, row: ConditionResult,
                         result: ResearchResult | None) -> BenchmarkCondition:
    expected = workload.consensus_state
    evidence = attributed_quotes(expected)
    return BenchmarkCondition(family=row.family, condition=row.condition, role='consensus',
        outcome=row.outcome, expected=expected, expected_edges=row.expected_edges,
        parsed_prediction=result.sourced_extraction if result else None,
        expected_relationships=[ExpectedRelationship(edge=edge, quotes=quotes)
                                for edge, quotes in sorted(evidence.items())],
        metrics=condition_metrics(row), failure_detail=row.failure_detail)
