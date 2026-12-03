"""Versioned, backend-owned Run metrics and scientific comparison contracts."""
from typing import Literal

from pydantic import BaseModel, Field
from benchmark_v3.evaluation_protocol import Metrics
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.research.agent_designs import AgentDesignLabel
from private_client_graph.research.benchmark_v4_scoring import BenchmarkV4Summary
from private_client_graph.research.evidence_quality import EvidenceQuality
from private_client_graph.research.benchmark_v4_operations import BenchmarkV4Operations
from private_client_graph.research.source_attribution import SourceAttributionDiagnostic


# Compatibility name for the same research-owned frozen observation contract.
from private_client_graph.research.run_plan import ObservationSlot as PlannedObservation


class Coverage(BaseModel):
    planned: int = 0
    scored: int = 0
    pending: int = 0
    failed: int = 0
    uncertain: int = 0
    unavailable: int = 0


class ObservationCoverage(BaseModel):
    observation_id: str
    case_id: str
    state: Literal['scored', 'pending', 'failed', 'uncertain', 'unavailable']
    status: str
    reason: str | None = None


class CaseAggregate(BaseModel):
    case_id: str
    tp: int = 0
    fp: int = 0
    fn: int = 0
    f1: float | None = None
    source_attribution: SourceAttributionDiagnostic | None = None
    coverage: Coverage = Field(default_factory=Coverage)


class RunAggregate(BaseModel):
    version: Literal['observation_micro_f1_v1'] = 'observation_micro_f1_v1'
    tp: int = 0
    fp: int = 0
    fn: int = 0
    f1: float | None = None
    source_attribution: SourceAttributionDiagnostic | None = None
    coverage: Coverage = Field(default_factory=Coverage)
    cases: list[CaseAggregate] = Field(default_factory=list)
    state: Literal['complete', 'provisional', 'unavailable'] = 'unavailable'
    observations: list[ObservationCoverage] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class AttemptCost(BaseModel):
    attempt_id: str
    incurred: bool = True
    cost: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    currency: str | None = 'USD'
    reason: str | None = None


class RunCost(BaseModel):
    total: float | None = None
    known_subtotal: float | None = 0
    currency: str | None = 'USD'
    attempts: int = 0
    unpriced_attempts: int = 0
    reasons: list[str] = Field(default_factory=list)


class ScopeInput(BaseModel):
    input_id: str
    case_id: str
    cohort: str
    source_digest: str
    truth_digest: str
    samples: int
    repetitions: int


class BenchmarkScope(BaseModel):
    identity: str
    inputs: list[ScopeInput]
    input_mode: str
    evaluator_version: str
    aggregate_version: str
    unequal_allocation: bool = False


class ChartEligibility(BaseModel):
    f1_by_run: bool = False
    f1_vs_cost: bool = False
    f1_reasons: list[str] = Field(default_factory=list)
    cost_reasons: list[str] = Field(default_factory=list)


class RunEvaluation(BaseModel):
    api_version: Literal['2'] = '2'
    run_id: str
    aggregate: RunAggregate
    cost: RunCost
    scope: BenchmarkScope | None = None
    eligibility: ChartEligibility = Field(default_factory=ChartEligibility)
    artifact_digest: str | None = None
    full_pipeline_cost: float | None = None
    full_pipeline_cost_reason: str = 'Run-wide reconstruction is undefined; retained individual pipeline estimates remain separate.'
    reasons: list[str] = Field(default_factory=list)


class ObservationPair(BaseModel):
    left_observation: str
    right_observation: str
    left_sample: str
    right_sample: str


class PairingExclusion(BaseModel):
    side: Literal['left', 'right']
    observation_id: str
    reason: str


class BenchmarkCountDelta(BaseModel):
    tp: int
    fp: int
    fn: int
    complete_proofs: int
    planned_proofs: int
    complete_joint_proofs: int
    planned_joint_proofs: int


class BenchmarkMetricDelta(BenchmarkCountDelta):
    all_condition_micro_f1: float
    planned_conditions: int
    valid_graphs: int
    exact_graphs: int


class BenchmarkFamilyDelta(BenchmarkMetricDelta):
    family: str


class BenchmarkConditionDelta(BenchmarkCountDelta):
    family: str
    condition: str
    left_outcome: str
    right_outcome: str


class BenchmarkComparison(BaseModel):
    cohort: BenchmarkMetricDelta | None = None
    families: list[BenchmarkFamilyDelta] = Field(default_factory=list)
    conditions: list[BenchmarkConditionDelta] = Field(default_factory=list)
    family_macro_f1_delta: float | None = None


class EvidenceQualityDelta(BaseModel):
    combined_graph: float | None
    qualified_graph: float | None
    complete_proof: float | None
    joint_only_coverage: float | None


class ReconciliationRelationshipCorrection(BaseModel):
    original: SemanticEdge
    corrected: SemanticEdge


class ReconciliationQuotation(BaseModel):
    source_id: str
    text: str


class ReconciliationRelationshipEvidence(BaseModel):
    relationship: SemanticEdge
    preserved: list[ReconciliationQuotation]
    lost: list[ReconciliationQuotation]
    added: list[ReconciliationQuotation]


class VerifiedAttachmentChanges(BaseModel):
    preserved: int = 0
    added: int = 0
    omitted: int = 0
    reassigned: int = 0


class ReflectionUnresolvedRelationship(BaseModel):
    relationship: SemanticEdge
    benchmark_outcome: Literal['correct', 'incorrect', 'not_qualified']


class ReconciliationConditionComparison(BaseModel):
    family: str
    condition: str
    reference_scope: Literal['qualified', 'consensus']
    parent_outcome: str
    parent_failure_detail: str | None = None
    child_outcome: str
    child_failure_detail: str | None = None
    reconciliation_status: str | None = None
    graph_recovered: bool = False
    graph_lost: bool = False
    corrected_incorrect_relationships: list[ReconciliationRelationshipCorrection] = Field(default_factory=list)
    removed_incorrect_relationships: list[SemanticEdge] = Field(default_factory=list)
    introduced_incorrect_relationships: list[SemanticEdge] = Field(default_factory=list)
    preserved_correct_relationships: list[SemanticEdge] = Field(default_factory=list)
    gained_correct_relationships: list[SemanticEdge] = Field(default_factory=list)
    lost_correct_relationships: list[SemanticEdge] = Field(default_factory=list)
    correct_relationship_evidence: list[ReconciliationRelationshipEvidence] = Field(default_factory=list)
    verified_attachments: VerifiedAttachmentChanges = Field(default_factory=VerifiedAttachmentChanges)
    pruned_correct_relationships: list[SemanticEdge] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    newly_completed_proofs: list[SemanticEdge] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    regressed_proofs: list[SemanticEdge] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    unresolved_reflection_relationships: list[ReflectionUnresolvedRelationship] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


class ReconciliationComparison(BaseModel):
    parent_run_id: str
    child_run_id: str
    baseline_run_id: str | None = Field(default=None, json_schema_extra={'x-typescript-optional': True})
    recovered_graphs: int
    corrected_incorrect_relationships: int
    removed_incorrect_relationships: int
    preserved_correct_relationships: int
    lost_correct_relationships: int
    preserved_evidence_attachments: int
    lost_evidence_attachments: int
    lost_graphs: int = Field(default=0, json_schema_extra={'x-typescript-optional': True})
    correct_relationships_lost_to_unavailability: int = Field(default=0, json_schema_extra={'x-typescript-optional': True})
    correct_relationships_gained_on_shared_graphs: int = Field(default=0, json_schema_extra={'x-typescript-optional': True})
    correct_relationships_gained_on_recovered_graphs: int = Field(default=0, json_schema_extra={'x-typescript-optional': True})
    introduced_incorrect_relationships: int = Field(default=0, json_schema_extra={'x-typescript-optional': True})
    added_evidence_attachments: int = Field(default=0, json_schema_extra={'x-typescript-optional': True})
    verified_attachments: VerifiedAttachmentChanges = Field(default_factory=VerifiedAttachmentChanges,
        json_schema_extra={'x-typescript-optional': True})
    shared_graph_attachments: VerifiedAttachmentChanges = Field(default_factory=VerifiedAttachmentChanges,
        json_schema_extra={'x-typescript-optional': True})
    conditions: list[ReconciliationConditionComparison]
    pruned_correct_relationships: int | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    unresolved_correct: int | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    unresolved_incorrect: int | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


class BenchmarkV4Comparison(BaseModel):
    left: BenchmarkV4Summary
    right: BenchmarkV4Summary
    left_design: AgentDesignLabel | None = Field(default=None, json_schema_extra={'x-typescript-optional': True})
    right_design: AgentDesignLabel | None = Field(default=None, json_schema_extra={'x-typescript-optional': True})
    left_proofs: Metrics | None = None
    right_proofs: Metrics | None = None
    left_usage: BenchmarkV4Operations | None = None
    right_usage: BenchmarkV4Operations | None = None
    shared_extraction_run_id: str | None = None
    reconciliation: ReconciliationComparison | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    completeness: ReconciliationComparison | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    recovery: ReconciliationComparison | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    reflection: ReconciliationComparison | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    left_quality: EvidenceQuality | None = Field(default=None, json_schema_extra={'x-typescript-optional': True})
    right_quality: EvidenceQuality | None = Field(default=None, json_schema_extra={'x-typescript-optional': True})
    quality_delta: EvidenceQualityDelta | None = Field(default=None, json_schema_extra={'x-typescript-optional': True})


class RunComparison(BaseModel):
    api_version: Literal['2'] = '2'
    left_run_id: str
    right_run_id: str
    comparable_scope: bool = False
    scope_differences: list[str] = Field(default_factory=list)
    provenance_differences: list[str] = Field(default_factory=list)
    pairs: list[ObservationPair] = Field(default_factory=list)
    exclusions: list[PairingExclusion] = Field(default_factory=list)
    matched_inputs: int = 0
    unqualified_improvement_allowed: bool = False
    reasons: list[str] = Field(default_factory=list)
    benchmark: BenchmarkComparison | None = None
    benchmark_v4: BenchmarkV4Comparison | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
