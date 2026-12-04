"""Pure reads of immutable Run plans, slots, results and exact Evidence."""
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from private_client_graph.research.agent_designs import AgentDesignLabel
from private_client_graph.research.benchmark_v4_scoring import BenchmarkV4Summary
from private_client_graph.research.evidence_quality import EvidenceQuality
from private_client_graph.research.benchmark_v4_operations import BenchmarkV4Operations
from private_client_graph.research.artifacts import Bundle, checksum
from private_client_graph.research.inputs import ResearchInput
from private_client_graph.models.source import Source
from private_client_graph.research.case_metadata import CaseMetadata
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.tracing import trace_id
from .artifacts import artifact_digest, _verify_execution_binding
from .family_context import RunFamilyContext
from .contracts import RelationshipOutcome
from .evidence import relationship_outcomes
from .execution_contracts import FrozenPlan
from .partial_pipeline_cost import PartialPipelineCost, sealed_partial_graph_cost
from .run_evaluation import evaluate_run, retained_attempts
from .parallel_discovery_inspection import ParallelDiscoveryInspection
from .reconciliation_inspection import ReconciliationInspection
from .reflection_inspection import ReflectionInspection
from .recovery_inspection import RecoveryInspection
from .run_evaluation_contracts import Coverage, RunEvaluation
from .run_lifecycle import can_archive, latest_event
from .benchmark_contracts import BenchmarkCondition, BenchmarkRun
from .workspaces import read_experiment


class RunObservation(BaseModel):
    id: str
    sample_id: str
    case_id: str
    configuration: str
    repetition: int
    status: str
    reason: str | None = None
    metadata: CaseMetadata | None = None
    source: str | None = None
    sources: list[Source] | None = None
    result: ResearchResult | None = None
    langfuse_trace_ids: list[str] = Field(default_factory=list)
    relationships: list[RelationshipOutcome] = Field(default_factory=list)
    benchmark: BenchmarkCondition | None = None
    parallel_discovery: ParallelDiscoveryInspection | None = Field(
        default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    reconciliation: ReconciliationInspection | None = Field(
        default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    reflection: ReflectionInspection | None = Field(
        default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})

    recovery: RecoveryInspection | None = Field(
        default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})


class ReferenceCostEstimate(BaseModel):
    total: float
    currency: str
    source_url: str
    retrieved_at: str


class HybridResearchFindings(BaseModel):
    parent_run_id: str
    arm: int
    canary_safety: str
    documentary_quality: str
    progression: str


class RunDetail(BaseModel):
    api_version: Literal['2'] = '2'
    id: str
    experiment_id: str
    plan: FrozenPlan
    lifecycle: str
    execution_message: str | None = Field(default=None, json_schema_extra={'x-typescript-optional': True})
    can_archive: bool = Field(default=False, json_schema_extra={'x-typescript-optional': True})
    evaluation: RunEvaluation
    execution_progress: Coverage | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    family_context: RunFamilyContext | None = None
    benchmark: BenchmarkRun | None = None
    benchmark_v4: BenchmarkV4Summary | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    quality: EvidenceQuality | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    pipeline_usage: BenchmarkV4Operations | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    reference_cost: ReferenceCostEstimate | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    partial_pipeline_cost: PartialPipelineCost | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    observations: list[RunObservation]
    provenance: dict[str, Any]
    artifact_digest: str
    authorized_invocations: list[str]
    attempts: list[dict[str, Any]]
    pricing: dict[str, Any] | None = None
    hybrid_research: HybridResearchFindings | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    agent_design: AgentDesignLabel | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})


def read_available_runs(root: Path, experiment_id: str) -> list[RunDetail]:
    from .historical_retrieval import HistoricalReplayUnavailable

    runs = []
    for identity in read_experiment(root, experiment_id).run_ids:
        try:
            runs.append(read_run(root, experiment_id, identity))
        except HistoricalReplayUnavailable:
            # The individual Run read explains the unavailable runtime and links to its sealed evaluation.
            continue
    return runs


def read_run(root: Path, experiment_id: str, identity: str) -> RunDetail:
    workspace = read_experiment(root, experiment_id)
    if identity not in workspace.run_ids:
        raise ValueError('Run does not belong to this Experiment')
    membership_path = root / 'experiments' / experiment_id / 'runs' / f'{identity}.json'
    if membership_path.exists():
        from .workspaces import read_record
        membership = read_record(membership_path)
        if membership.get('read_only_import'):
            if membership.get('import_kind') == 'hybrid-research':
                from .hybrid_study import read_imported_hybrid
                return read_imported_hybrid(root, experiment_id, identity, membership)
            from .benchmark_v3_import import read_imported_run
            return read_imported_run(root, experiment_id, identity)
    path = root / identity
    digest = artifact_digest(path)
    bundle = Bundle.open(path)
    if not isinstance(bundle.plan, RunPlan) or bundle.plan.experiment_id != experiment_id:
        raise ValueError('Run membership does not match its frozen plan')
    _verify_execution_binding(path)
    if bundle.plan.retrieval is not None:
        from .historical_retrieval import read_historical_run

        historical = read_historical_run(bundle, experiment_id, digest)
        if historical is not None:
            if (historical.pipeline_usage and historical.pipeline_usage.full_pipeline.unpriced_attempts
                    and historical.partial_pipeline_cost is None):
                historical.partial_pipeline_cost = sealed_partial_graph_cost(historical)
            return historical
    frozen = FrozenPlan.model_validate_json((path / 'execution.json').read_text())
    if frozen.id != identity or bundle.plan.run_id != identity or frozen.task_id != bundle.plan.task_id:
        raise ValueError('Frozen Run identity mismatch')
    event = latest_event(bundle)
    state = event['state']
    provenance = {key: value for key, value in bundle.manifest['provenance'].items() if key != 'code'}
    provenance['code_digest'] = checksum(json.dumps(bundle.manifest['provenance']['code'], sort_keys=True).encode())
    if bundle.plan.agent_design is not None:
        provenance['agent_design'] = bundle.plan.agent_design.model_dump(mode='json')
    evaluation = evaluate_run(bundle)
    result = RunDetail(id=identity, experiment_id=experiment_id, plan=frozen,
        lifecycle=state, execution_message=event.get('message'), can_archive=can_archive(bundle, state),
        evaluation=evaluation, observations=_observations(bundle, evaluation),
        provenance=provenance, artifact_digest=digest,
        authorized_invocations=[p.stem for p in sorted((path / 'authorizations').glob('*.json'))],
        attempts=retained_attempts(bundle)[0], pricing=bundle.plan.pricing.model_dump() if bundle.plan.pricing else None)
    if bundle.plan.benchmark_v4_sha256:
        from .benchmark_v4_inspection import attach_benchmark_v4
        result.agent_design = bundle.plan.benchmark_design().label
        attach_benchmark_v4(result, bundle)
    if artifact_digest(path) != digest:
        raise ValueError('Run artifacts changed during inspection; retry the read')
    return result


def _observations(bundle: Bundle, evaluation: RunEvaluation) -> list[RunObservation]:
    assert isinstance(bundle.plan, RunPlan)
    inputs = {sample.sample_id: sample for sample in bundle.plan.inputs}
    for path in (bundle.path / 'fresh_inputs').glob('*.json'):
        snapshot = ResearchInput.model_validate_json(path.read_text())
        if snapshot.sample_id in inputs:
            raise ValueError('Duplicate frozen input identity')
        inputs[snapshot.sample_id] = snapshot
    results = {(row['sample_id'], row['configuration'], row['repetition']): ResearchResult.model_validate(row)
               for row in bundle.results()}
    coverage = {item.observation_id: item for item in evaluation.aggregate.observations}
    observations = []
    for slot in bundle.plan.planned_slots:
        row = results.get((slot.sample_id, slot.configuration, slot.repetition))
        sample = inputs.get(slot.sample_id)
        paired = bundle.plan.benchmark_v4_sha256 and (bundle.plan.retained_input_lineage or bundle.plan.retained_discovery_lineage or bundle.plan.retained_recovery_lineage or bundle.plan.retained_completeness_lineage)
        fresh = slot.extraction_attempt_id or slot.worker_attempt_ids or paired
        template_id = slot.sample_id.rsplit('_fresh_', 1)[0] if fresh else slot.sample_id
        metadata = bundle.plan.case_metadata.get(template_id)
        template = inputs.get(template_id)
        source = sample.source if sample else template.source if template else None
        outcome = coverage.get(slot.observation_id)
        correlation_keys = (slot.observation_id, slot.extraction_attempt_id, slot.reconciliation_attempt_id,
                            slot.reflection_attempt_id,
                            *(slot.worker_attempt_ids or {}).values())
        trace_ids = [identity for key in correlation_keys if key and (identity := trace_id(bundle, key))]
        observations.append(RunObservation(id=slot.observation_id, sample_id=slot.sample_id,
            case_id=slot.case_id, configuration=slot.configuration, repetition=slot.repetition,
            status=outcome.status if outcome else row.status if row else 'not_attempted',
            reason=outcome.reason if outcome else 'Evaluation unavailable for this planned observation',
            metadata=metadata, source=source, result=row, langfuse_trace_ids=trace_ids,
            sources=row.state.sources if row and row.state is not None else None,
            relationships=relationship_outcomes(sample, row) if sample and row else []))
    return observations
