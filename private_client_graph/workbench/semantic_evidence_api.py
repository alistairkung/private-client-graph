"""Read-only projections for the private Benchmark v4 Workbench."""
from pathlib import Path
from typing import Any, Literal, TypeVar

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.research.benchmark_v4_scoring import DeliveredGraphMetrics
from private_client_graph.research.provider import ModelSettings, TokenUsage
from private_client_graph.research.semantic_evidence.comparison import compare_reports
from private_client_graph.research.semantic_evidence.inputs import Baseline, ExactOutcome
from private_client_graph.research.semantic_evidence.judging import CandidatePair, PairDecision, Quotation, Verdict
from private_client_graph.research.semantic_evidence.reporting import EvaluationState, report_run
from private_client_graph.research.semantic_evidence.source_context import QuotationOccurrence, SourceContextSpan

SemanticStatus = Literal['judged', 'invalid_judgment', 'request_over_limit', 'deterministic_delivery_failure', 'no_eligible_comparison',
                         'unattempted', 'awaiting_receipt', 'interrupted', 'provider_failed']


class SemanticEvaluator(BaseModel):
    version: str
    prompt_sha256: str
    model: str
    settings: ModelSettings
    observation_origin: str


class SemanticOperations(BaseModel):
    planned_attempts: int
    reserved_attempts: int
    completed_attempts: int = Field(default=0, json_schema_extra={'x-typescript-optional': True})
    reused_judgments: int
    known_estimated_peak_usd: float | None
    reserved_attempts_without_usage: int
    mean_latency_seconds: float | None


class SemanticTargetRate(BaseModel):
    count: int
    targets: int
    rate: float | None


class SemanticMultiSourceEvidenceCoverage(BaseModel):
    targets: int
    matched_target_equivalents: float
    mean: float | None


class SemanticSummary(BaseModel):
    formal_targets: int
    semantic_outcomes: dict[SemanticStatus, int]
    pair_verdicts: dict[Verdict, int]
    candidate_pairs: int
    evidence_support: SemanticTargetRate
    proof_completion: SemanticTargetRate
    multi_source_evidence_coverage: SemanticMultiSourceEvidenceCoverage
    exact_matched_members: int
    unmatched_required_members: int
    targets_with_added_matches: int
    additional_matched_members: int
    newly_completed_proofs: int


class SemanticScoreBound(BaseModel):
    lower: float | None
    upper: float | None
    determinate: bool


class SemanticScoreBounds(BaseModel):
    evidence_support: SemanticScoreBound
    proof_completion: SemanticScoreBound
    multi_source_coverage: SemanticScoreBound
    evidence_adjusted_f1: SemanticScoreBound


class SemanticReliabilityWarning(BaseModel):
    comparison_id: str
    condition: str
    status: str
    message: str
    recovery: dict[str, Any] | None = None


class SemanticReuse(BaseModel):
    origin_run: str
    origin_plan_sha256: str
    origin_request_sha256: str
    origin_receipt_sha256: str


class SemanticProvider(BaseModel):
    latency_seconds: float
    estimated_peak_usd: float | None
    usage: TokenUsage | None = None
    returned_model: str | None = None
    finish_reason: str | None = None
    status_code: int | None = None


class SemanticQuotation(Quotation):
    source_id: str


class SemanticRoute(BaseModel):
    members: list[str]
    matched_members: list[str]
    complete: bool


class SemanticContextFinding(CandidatePair):
    occurrence_id: str
    span: SourceContextSpan


class SemanticExactContextFlag(BaseModel):
    occurrence_id: str
    reason: str
    span: SourceContextSpan


class SemanticExactContextReview(CandidatePair):
    flags: list[SemanticExactContextFlag]


class SemanticPairAssessment(CandidatePair):
    id: str
    exact_context: bool
    status: Literal[SemanticStatus, 'recovered_presentation_length', 'recovered_exact_context_non_scoring']
    request_sha256: str | None = None
    error: str | None = None
    invalid_response: str | None = None
    provider: SemanticProvider | None = None
    reuse: SemanticReuse | None = None

    carried_failure: SemanticReuse | None = Field(default=None, exclude_if=lambda value: value is None,
                                                json_schema_extra={'x-typescript-optional': True})
    recovery: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None,
                                           json_schema_extra={'x-typescript-optional': True})


class SemanticTarget(BaseModel):
    id: str
    condition: str
    edge: SemanticEdge
    deterministic: Baseline
    status: SemanticStatus
    members: list[SemanticQuotation]
    quotations: list[SemanticQuotation]
    exact_matches: dict[str, str]
    semantic_members: list[str]
    routes: list[SemanticRoute]
    candidate_pairs: list[CandidatePair]
    decisions: list[PairDecision]
    assessments: list[SemanticPairAssessment] | None = Field(
        default=None, json_schema_extra={'x-typescript-optional': True})
    context_occurrences: dict[str, list[QuotationOccurrence]] = Field(
        default_factory=dict, json_schema_extra={'x-typescript-optional': True})
    context_findings: list[SemanticContextFinding] = Field(
        default_factory=list, json_schema_extra={'x-typescript-optional': True})
    exact_context_reviews: list[SemanticExactContextReview] = Field(
        default_factory=list, json_schema_extra={'x-typescript-optional': True})
    error: str | None = None
    invalid_response: str | None = None
    provider: SemanticProvider | None = None
    reuse: SemanticReuse | None = None


class EvidenceAdjustedF1(BaseModel):
    f1: float
    incomplete_recovered_proofs: int
    penalty_units: float
    weight_numerator: int
    weight_denominator: int
    proofs_completed_by_equivalence: int


class ProofPopulation(BaseModel):
    true_positives_without_formal_targets: int
    unrecovered_formal_targets: int


class EvaluationHold(BaseModel):
    required_attempts: int
    approved_attempts: int
    required_maximum_usd: str
    reason: str


class SemanticRunSummary(BaseModel):
    supplements_assessment_sha256: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    run_id: str
    plan_sha256: str | None
    state: EvaluationState
    graph_f1: DeliveredGraphMetrics | None
    evidence_adjusted_f1: EvidenceAdjustedF1 | None
    target_summary: SemanticSummary
    operations: SemanticOperations | None
    proof_population: ProofPopulation | None = Field(default=None, json_schema_extra={'x-typescript-optional': True})
    reliability_policy: Literal['semantic-evidence-reliability-v1'] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    evaluation_hold: EvaluationHold | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    score_bounds: SemanticScoreBounds | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    warnings: list[SemanticReliabilityWarning] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    campaign_stop: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


class SemanticEvidenceReport(SemanticRunSummary):
    methodology: str
    scope_note: str
    evaluator: SemanticEvaluator
    proof_population: ProofPopulation | None
    targets: list[SemanticTarget]


class SemanticOutcome(BaseModel):
    status: SemanticStatus
    exact_outcome: ExactOutcome
    complete: bool
    reused: bool


MemberMatch = Literal['exact', 'semantic', 'unmatched']


class SemanticMemberChange(BaseModel):
    member_id: str
    source_id: str
    quotation: str
    left: MemberMatch
    right: MemberMatch


class SemanticTransition(BaseModel):
    id: str
    condition: str
    edge: SemanticEdge
    left: SemanticOutcome
    right: SemanticOutcome
    changed_members: list[SemanticMemberChange]


class SealedSemanticProjection(BaseModel):
    left_bounds: SemanticScoreBounds
    right_bounds: SemanticScoreBounds
    left_state: EvaluationState
    right_state: EvaluationState
    paired_bounds: SemanticScoreBounds
    paired_report_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class SemanticComparison(BaseModel):
    methodology: str
    scope_note: str
    evaluator: SemanticEvaluator | None
    formal_targets: int
    comparable: bool
    paired_valid_targets: int
    left: SemanticRunSummary
    right: SemanticRunSummary
    transitions: list[SemanticTransition]
    reliability_policy: Literal['semantic-evidence-reliability-v1'] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    paired_bounds: SemanticScoreBounds | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    sealed_projection: SealedSemanticProjection | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    campaign_stop: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


_AssessmentProjection = TypeVar('_AssessmentProjection', bound=SemanticRunSummary)


def _report_for_workbench(root: Path, run_id: str, *, supplementary: bool, legacy_pair: bool) -> dict:
    if not supplementary and not legacy_pair:
        from .hybrid_study import find_hybrid_semantic
        hybrid = find_hybrid_semantic(root, run_id)
        if hybrid is not None:
            return hybrid
    return report_run(root, run_id, supplementary=supplementary, legacy_pair=legacy_pair)


def _read_assessment(root: Path, run_id: str, projection: type[_AssessmentProjection], *,
                     supplementary: bool, legacy_pair_v2: bool) -> _AssessmentProjection:
    _check_selection(supplementary, legacy_pair_v2)
    try:
        return projection.model_validate(_report_for_workbench(root, run_id, supplementary=supplementary,
                                                    legacy_pair=legacy_pair_v2))
    except (ValueError, OSError, KeyError):
        raise HTTPException(409, 'The retained PCG Evaluation could not be verified.') from None


def _check_selection(supplementary: bool, legacy_pair_v2: bool) -> None:
    if legacy_pair_v2 and not supplementary:
        raise HTTPException(422, 'The original pair-v2 projection requires a supplementary assessment.')


def mount_semantic_evidence(app: FastAPI, root: Path, prefix: str) -> None:
    """Mount only behind the Benchmark v4 owner middleware."""
    @app.get(f'{prefix}/semantic-evidence/runs/{{run_id}}', response_model=SemanticEvidenceReport)
    def assessment(run_id: str, supplementary: bool = False, legacy_pair_v2: bool = False) -> SemanticEvidenceReport:
        return _read_assessment(root, run_id, SemanticEvidenceReport, supplementary=supplementary,
                                legacy_pair_v2=legacy_pair_v2)

    @app.get(f'{prefix}/semantic-evidence/runs/{{run_id}}/summary', response_model=SemanticRunSummary)
    def assessment_summary(run_id: str, supplementary: bool = False, legacy_pair_v2: bool = False) -> SemanticRunSummary:
        return _read_assessment(root, run_id, SemanticRunSummary, supplementary=supplementary,
                                legacy_pair_v2=legacy_pair_v2)

    @app.get(f'{prefix}/semantic-evidence/comparison', response_model=SemanticComparison)
    def comparison(left: str, right: str, supplementary: bool = False,
                   legacy_pair_v2: bool = False) -> SemanticComparison:
        from .lexical_dense_leaderboard import read_sealed_semantic_comparison

        _check_selection(supplementary, legacy_pair_v2)
        if left == right:
            raise HTTPException(422, 'Select two distinct Benchmark v4 Runs.')
        try:
            compared = compare_reports(
                *(_report_for_workbench(root, run_id, supplementary=supplementary, legacy_pair=legacy_pair_v2)
                  for run_id in (left, right)))
            if not compared['comparable'] and not supplementary:
                compared['sealed_projection'] = read_sealed_semantic_comparison(left, right)
            return SemanticComparison.model_validate(compared)
        except (ValueError, OSError, KeyError):
            raise HTTPException(409, 'PCG Evaluation comparison requires verified Runs with the same frozen target and scoring scope.') from None
