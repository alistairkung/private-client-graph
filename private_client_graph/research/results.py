"""Typed persisted result contract for one research configuration run."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from private_client_graph.extraction.parallel_discovery import WorkerRole
from private_client_graph.extraction.evidence_completeness import (
    CompletenessAddition, CompletenessRejection, RecoverySearchPlan, RecoverySearchRecord,
)
from private_client_graph.extraction.final_supported_relationships import FinalSupportedResponse
from private_client_graph.extraction.reasoned_reconciliation import ReconciliationDecision
from private_client_graph.extraction.reflector import VerifiedReflectionDecision
from private_client_graph.models import (
    CanonicalGraph, EvaluationResult, ExtractionResult, RelationshipType, SourcedExtractionResult,
)
from private_client_graph.models.canonical_state import CanonicalState
from .source_attribution import SourceAttributionDiagnostic

from .metrics import IdentityDiagnostics
from .provider import TokenUsage
from .recovery_audit import RecoveryAudit
from .retained_graph_plan import GraphOutcome


DiscoveryWorkerStatus = Literal['completed', 'provider_error', 'parse_error', 'uncertain', 'not_attempted']


class DiscoveryWorkerAudit(BaseModel):
    model_config = ConfigDict(extra='forbid')

    attempt_id: str
    receipt_sha256: str | None = None
    status: DiscoveryWorkerStatus
    error_type: str | None = None
    error_detail: str | None = None
    usage: TokenUsage | None = None
    returned_model: str | None = None
    system_fingerprint: str | None = None
    provider_seconds: float | None = None
    incremental_cost: float | None = None


class DirectedDiscoveryConflict(BaseModel):
    model_config = ConfigDict(extra='forbid')

    source_name: str
    target_name: str
    relationship_type: RelationshipType


class ParallelDiscoveryAudit(BaseModel):
    model_config = ConfigDict(extra='forbid')

    workers: dict[WorkerRole, DiscoveryWorkerAudit]
    pair_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    duplicate_candidates: int = Field(default=0, ge=0)
    directed_conflicts: list[DirectedDiscoveryConflict] = Field(default_factory=list)
    graph_error_detail: str | None = None


class ReconciliationAudit(BaseModel):
    model_config = ConfigDict(extra='forbid')

    status: Literal['worker_admission_failure', 'completed', 'provider_error', 'parse_error',
                    'decision_error', 'graph_error', 'uncertain', 'not_attempted']
    attempt_id: str | None = None
    receipt_sha256: str | None = None
    failure_detail: str | None = None
    decisions: list[ReconciliationDecision] | None = None
    final_supported: FinalSupportedResponse | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


class ReflectionAudit(BaseModel):
    model_config = ConfigDict(extra='forbid')

    parent_run_id: str
    status: Literal['inherited_unavailable', 'completed', 'provider_error', 'parse_error',
                    'decision_error', 'graph_error', 'uncertain', 'not_attempted', 'awaiting_publication']
    attempt_id: str | None = None
    receipt_sha256: str | None = None
    failure_detail: str | None = None
    returned_model: str | None = None
    system_fingerprint: str | None = None
    decisions: list[VerifiedReflectionDecision] | None = None


class CompletenessAudit(BaseModel):
    model_config = ConfigDict(extra='forbid')

    parent_run_id: str
    status: Literal['inherited_unavailable', 'empty_graph', 'not_selected', 'completed', 'fallback']
    eligible_relationship_ids: list[str] = Field(default_factory=list)
    unresolved: list[VerifiedReflectionDecision] = Field(default_factory=list)
    attempt_id: str | None = None
    receipt_sha256: str | None = None
    request_sha256: str | None = None
    returned_model: str | None = None
    failure_detail: str | None = None
    search_plan: list[RecoverySearchPlan] = Field(default_factory=list)
    searches: list[RecoverySearchRecord] = Field(default_factory=list)
    selection_receipt_sha256: str | None = None
    selection_request_sha256: str | None = None
    proposed: list[CompletenessAddition] = Field(default_factory=list)
    published_indices: list[int] = Field(default_factory=list)
    duplicate_indices: list[int] = Field(default_factory=list)
    rejections: list[CompletenessRejection] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


class ResearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    sample_id: str
    case_id: str
    cohort: Literal["authored", "historical", "fresh"]
    status: Literal[
        "completed",
        "provider_error",
        "parse_error",
        "edit_error",
        "graph_error",
        "evaluation_error",
        "uncertain",
        "unavailable",
    ] = "completed"
    stage: Literal["provider", "parse", "edits", "graph", "evaluation", "extraction"] | None = None
    graph: CanonicalGraph | None = None
    state: CanonicalState | None = None
    sourced_extraction: SourcedExtractionResult | None = None
    source_attribution: SourceAttributionDiagnostic | None = None
    evaluation: EvaluationResult | None = None
    identity: IdentityDiagnostics | None = None
    extraction: ExtractionResult | None = None
    edits: list[dict[str, Any]] | None = None
    configuration: Literal["noop", "generative_full_source"] | None = None
    repetition: int | None = None
    attempt_id: str | None = None
    error_type: str | None = None
    retained_graph: GraphOutcome | None = Field(default=None, exclude_if=lambda value: value is None)
    usage: TokenUsage | None = None
    incremental_cost: float | None = None
    provider_seconds: float | None = None
    resolution_seconds: float | None = None
    edit_seconds: float | None = None
    graph_seconds: float | None = None
    evaluation_seconds: float | None = None
    downstream_seconds: float | None = None
    parallel_discovery: ParallelDiscoveryAudit | None = Field(
        default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    reconciliation: ReconciliationAudit | None = Field(
        default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    completeness: CompletenessAudit | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    reflection: ReflectionAudit | None = Field(
        default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    recovery: RecoveryAudit | None = Field(
        default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
