"""Read-only delivery of the sealed Benchmark v4 architecture comparison."""
import json
import os
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmark_v3.evaluation_protocol import Outcome
from private_client_graph.research.agent_designs import (
    HYBRID_RECONCILIATION, RETRIEVED_HYBRID_RECONCILIATION, get_agent_design,
)
from private_client_graph.research.artifacts import (
    benchmark_v4_scoring_digest, benchmark_v4_scoring_identity, checksum,
)
from private_client_graph.research.benchmark_v4 import load_roster
from private_client_graph.research.benchmark_v4_operations import BenchmarkV4Operations
from private_client_graph.research.benchmark_v4_scoring import DeliveredGraphMetrics
from private_client_graph.research.evidence_stage import PAIR_EVIDENCE_CONTRACT, RELIABILITY_POLICY
from private_client_graph.research.provider import TokenUsage
from private_client_graph.research.semantic_evidence.judging import (
    BENCHMARK_COMPARISON_PROMPT_SHA256, judge_prompt_for_commitment,
)
from private_client_graph.workbench.semantic_evidence_api import SemanticScoreBounds

BASELINE_ENV = 'PCG_BENCHMARK_V4_ARCHITECTURE_BASELINE'
CHARACTERIZATION_ENV = 'PCG_BENCHMARK_V4_BM25_CHARACTERIZATION'
DENSE_CHARACTERIZATION_ENV = 'PCG_BENCHMARK_V4_DENSE_CHARACTERIZATION'
LEXICAL_DENSE_CHARACTERIZATION_ENV = 'PCG_BENCHMARK_V4_LEXICAL_DENSE_CHARACTERIZATION'
BASELINE_PATH = '/api/research/v2/benchmark-v4/architecture-baseline'
APPROVED_PROMPT_SHA256 = BENCHMARK_COMPARISON_PROMPT_SHA256
# The sealed comparison predates later selectable designs and design versions.
BASELINE_DESIGNS = (
    ('extractor-v1', 1), ('extractor-v2', 2), ('extractor-v1-generative-resolver', 1),
    ('parallel-discovery', 1), ('reasoned-reconciliation', 1), ('hybrid-reconciliation', 1),
    ('parallel-discovery-reflector', 2),
)
_DIGEST = re.compile(r'^[a-f0-9]{64}$')


class ArchitectureBaselineEvaluation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    contract: Literal['pcg-semantic-evidence-pair-v2']
    policy: Literal['semantic-evidence-reliability-v1']
    prompt_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    roster_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    qualified_reference_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    scorer_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class ArchitectureBaselineRoster(BaseModel):
    model_config = ConfigDict(extra='forbid')
    qualified_conditions: Literal[34]
    formal_targets: Literal[71]
    multi_source_targets: Literal[30]
    u8: Literal['U8']


class ArchitectureU8(BaseModel):
    model_config = ConfigDict(extra='forbid')
    outcome: Outcome
    f1: float | None
    matched_citations: int | None = Field(ge=0)
    reference_citations: int = Field(ge=0)

    @model_validator(mode='after')
    def citations_and_score_are_consistent(self) -> 'ArchitectureU8':
        if self.matched_citations is not None and self.matched_citations > self.reference_citations:
            raise ValueError('U8 matched citations exceed the frozen reference citations')
        if self.f1 is not None and not 0 <= self.f1 <= 1:
            raise ValueError('U8 F1 is outside the metric range')
        if self.outcome != 'scored' and self.f1 is not None:
            raise ValueError('Unscored U8 cannot carry an F1 value')
        return self


class ArchitectureSemanticWarning(BaseModel):
    model_config = ConfigDict(extra='forbid')
    comparison_id: str
    condition: str
    status: str
    message: str
    recovery: dict[str, Any] | None = Field(
        default=None, json_schema_extra={'x-typescript-optional': True})


class ArchitectureSemantic(BaseModel):
    model_config = ConfigDict(extra='forbid')
    state: Literal['exact_only', 'pending', 'complete', 'complete_with_failures']
    score_bounds: SemanticScoreBounds
    warnings: list[ArchitectureSemanticWarning]
    campaign_stop: str | None = Field(
        default=None, json_schema_extra={'x-typescript-optional': True})

    @model_validator(mode='after')
    def bounds_are_valid(self) -> 'ArchitectureSemantic':
        for name in ('evidence_support', 'proof_completion', 'multi_source_coverage',
                     'evidence_adjusted_f1'):
            bound = getattr(self.score_bounds, name)
            if bound.lower is not None and not 0 <= bound.lower <= 1:
                raise ValueError(f'{name} lower bound is outside the score range')
            if bound.upper is not None and not 0 <= bound.upper <= 1:
                raise ValueError(f'{name} upper bound is outside the score range')
            if (bound.lower is not None and bound.upper is not None
                    and bound.lower > bound.upper):
                raise ValueError(f'{name} lower bound exceeds its upper bound')
            if bound.determinate and (bound.lower is None or bound.upper is None
                                      or bound.lower != bound.upper):
                raise ValueError(f'{name} determinacy differs from its bounds')
        return self


class ArchitectureUnknownUsage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    attempt_id: str
    stage: str
    status: str


class ArchitectureJudgeOperations(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reserved_attempts: int = Field(ge=0)
    sealed_attempts: int = Field(ge=0)
    valid_outcomes: int | None = Field(default=None, ge=0,
        json_schema_extra={'x-typescript-optional': True})
    unknown_usage: int = Field(ge=0)
    tokens: TokenUsage
    provider_seconds: float = Field(ge=0)
    estimated_peak_usd: str
    known_uncached_peak_usd: str
    bound_usd: str

    @model_validator(mode='after')
    def attempts_reconcile(self) -> 'ArchitectureJudgeOperations':
        if self.sealed_attempts > self.reserved_attempts:
            raise ValueError('Sealed judge attempts exceed reservations')
        if self.unknown_usage > self.reserved_attempts:
            raise ValueError('Unknown judge usage exceeds reservations')
        return self


class ArchitectureReferenceRateStage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    known_estimated_usd: float = Field(ge=0)
    usage_unknown: list[ArchitectureUnknownUsage]
    additional_unknown_usage_peak_bound_usd: str | None = Field(
        default=None, json_schema_extra={'x-typescript-optional': True})


class ArchitectureReferenceRateCost(BaseModel):
    model_config = ConfigDict(extra='forbid')
    incremental: ArchitectureReferenceRateStage
    inherited: ArchitectureReferenceRateStage | None


class ArchitectureBaselineOperations(BaseModel):
    model_config = ConfigDict(extra='forbid')
    graph: BenchmarkV4Operations
    judge: ArchitectureJudgeOperations
    reference_rate_cost: ArchitectureReferenceRateCost


class ArchitectureWorstFailure(BaseModel):
    model_config = ConfigDict(extra='forbid')
    condition: str
    outcome: Outcome


class ArchitectureMatterObservation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    matter: str
    conditions: int = Field(ge=0)
    published: int = Field(ge=0)
    graph_f1: float
    graph_f1_delta: float | None = Field(
        default=None, json_schema_extra={'x-typescript-optional': True})
    publication_delta: int | None = Field(
        default=None, json_schema_extra={'x-typescript-optional': True})
    worst_failure_conditions: list[ArchitectureWorstFailure]

    @model_validator(mode='after')
    def matter_metrics_are_valid(self) -> 'ArchitectureMatterObservation':
        if self.published > self.conditions:
            raise ValueError('Published graph count exceeds the matter condition count')
        if not 0 <= self.graph_f1 <= 1:
            raise ValueError('Matter graph F1 is outside the metric range')
        return self


class ArchitectureBaselineRow(BaseModel):
    model_config = ConfigDict(extra='forbid')
    architecture: str
    label: str
    version: int = Field(ge=1)
    arm: Literal['A', 'B']
    run_id: str
    qualified_graph: DeliveredGraphMetrics
    u8: ArchitectureU8
    semantic: ArchitectureSemantic
    operations: ArchitectureBaselineOperations
    matters: list[ArchitectureMatterObservation]

    @model_validator(mode='after')
    def qualified_graph_counts_reconcile(self) -> 'ArchitectureBaselineRow':
        graph = self.qualified_graph
        if (graph.valid_graphs + graph.without_graph != graph.inputs
                or graph.exact_graphs > graph.valid_graphs
                or sum(graph.outcomes.values()) != graph.inputs):
            raise ValueError('Qualified graph counts do not reconcile to their input population')
        return self


class ArchitectureComparison(BaseModel):
    model_config = ConfigDict(extra='forbid')
    arm: Literal['A', 'B']
    architecture: str
    left_run_id: str
    right_run_id: str
    shared_upstream: bool
    comparable: bool
    paired_bounds: SemanticScoreBounds | None = Field(
        default=None, json_schema_extra={'x-typescript-optional': True})


class ArchitectureBaselineCampaign(BaseModel):
    model_config = ConfigDict(extra='allow')
    reserved_attempts: int = Field(ge=0)
    maximum_attempts: int = Field(ge=0)
    bound_usd: str
    authorized_usd: str
    stop: str | None
    matrix_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    unique_reused_prior: int = Field(ge=0)
    retained_unresolved_prior: int = Field(ge=0)
    upstream_attempts: Literal[0]
    automatic_retries: Literal[0]


class ArchitectureBaseline(BaseModel):
    model_config = ConfigDict(extra='forbid')
    state: Literal['incomplete', 'complete']
    evaluation: ArchitectureBaselineEvaluation
    roster: ArchitectureBaselineRoster
    rows: list[ArchitectureBaselineRow]
    campaign: ArchitectureBaselineCampaign
    comparisons: list[ArchitectureComparison]


class BM25Characterization(BaseModel):
    model_config = ConfigDict(extra='forbid')
    graph_report_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    state: Literal['pending_judgments', 'settled_with_bounds', 'complete']
    progression: Literal['failed']


class RetrievalAvailabilityTransition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    comparator: Literal['Full-context Hybrid', 'BM25', 'Dense']
    newly_unavailable: list[str]
    newly_available: list[str]


class RetrievalTimingObservation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    phase: Literal['freeze', 'independent_roster_replay', 'execution_roster_replay', 'pre_dispatch_verification']
    wall_seconds: float = Field(ge=0, allow_inf_nan=False)
    matrix_builds: int = Field(ge=0)
    matrix_reuses: int = Field(ge=0)


class RetrievedProofCoverage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    proof_targets: int = Field(ge=0)
    excerpts_complete: int = Field(ge=0)
    worker_quotations_complete: int = Field(ge=0)
    combined_complete: int = Field(ge=0)
    u8_retrieved_reference_quotes: int = Field(ge=0)

    @model_validator(mode='after')
    def complete_routes_are_bounded(self) -> 'RetrievedProofCoverage':
        if not max(self.excerpts_complete, self.worker_quotations_complete) <= self.combined_complete <= self.proof_targets:
            raise ValueError('Complete proof routes do not reconcile to their target population')
        return self


class DenseRunInspection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    run_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    experiment_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    availability: tuple[RetrievalAvailabilityTransition, RetrievalAvailabilityTransition]
    local_retrieval: list[RetrievalTimingObservation]
    proof_coverage: RetrievedProofCoverage


class DenseCharacterization(BaseModel):
    model_config = ConfigDict(extra='forbid')
    paired_report_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    progression: Literal['passed', 'failed', 'inconclusive']
    failed_gates: list[str]
    inconclusive_gates: list[str]
    runs: tuple[DenseRunInspection, DenseRunInspection]


class LexicalDenseTimingObservation(RetrievalTimingObservation):
    peak_process_mib: float = Field(ge=0, allow_inf_nan=False)


class LexicalDenseRunInspection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    run_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    experiment_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    availability: tuple[RetrievalAvailabilityTransition, RetrievalAvailabilityTransition, RetrievalAvailabilityTransition]
    local_retrieval: list[LexicalDenseTimingObservation]
    proof_coverage: RetrievedProofCoverage


class LexicalDenseCharacterization(BaseModel):
    model_config = ConfigDict(extra='forbid')
    paired_report_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    progression: Literal['passed', 'failed', 'inconclusive']
    failed_gates: list[str]
    inconclusive_gates: list[str]
    runs: tuple[LexicalDenseRunInspection, LexicalDenseRunInspection]


class ArchitectureLeaderboard(ArchitectureBaseline):
    characterization: BM25Characterization | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    dense_characterization: DenseCharacterization | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    lexical_dense_characterization: LexicalDenseCharacterization | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


class _CharacterizationCapsule(BM25Characterization):
    baseline_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    rows: tuple[ArchitectureBaselineRow, ArchitectureBaselineRow]
    comparisons: list[ArchitectureComparison]
    baseline_semantic_updates: dict[str, ArchitectureSemantic] = Field(default_factory=dict)


class _CampaignAuthority(BaseModel):
    model_config = ConfigDict(extra='forbid')
    approval: str = Field(min_length=1)
    matrix_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    maximum_attempts: int = Field(ge=0)
    maximum_usd: str


def read_architecture_baseline(directory: Path) -> ArchitectureBaseline:
    """Verify and read one operator-selected, sealed consolidated report."""
    return _read_sealed_baseline(directory)[0]


def _read_sealed_baseline(directory: Path) -> tuple[ArchitectureBaseline, str]:
    _require_private_directory(directory)

    results_path = _private_file(directory, 'consolidated-results.json')
    seal_path = _private_file(directory, 'consolidated-results-sha256.json')
    authority_path = _private_file(directory, 'campaign-authority.json')
    try:
        raw = results_path.read_bytes()
        sealed_digest = json.loads(seal_path.read_bytes())
        authority = _CampaignAuthority.model_validate_json(authority_path.read_bytes())
        report = ArchitectureBaseline.model_validate_json(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        raise ValueError('Architecture baseline capsule failed schema verification') from error
    if not isinstance(sealed_digest, str) or not _DIGEST.fullmatch(sealed_digest):
        raise ValueError('Architecture baseline results seal is invalid')
    if checksum(raw) != sealed_digest:
        raise ValueError('Architecture baseline results seal does not match the report')

    _verify_campaign_authority(report, authority)
    _verify_report_compatibility(report)
    return report, sealed_digest


def read_architecture_leaderboard(baseline_directory: Path,
                                  characterization_directory: Path | None,
                                  dense_directory: Path | None = None,
                                  lexical_dense_directory: Path | None = None, *,
                                  expected_dense_projection_sha256: str | None = None) -> ArchitectureLeaderboard:
    if (lexical_dense_directory is not None or expected_dense_projection_sha256 is not None) and dense_directory is None:
        raise ValueError('Lexical–dense characterization requires the sealed dense comparison')
    baseline, digest = _read_sealed_baseline(baseline_directory)
    if characterization_directory is None:
        if dense_directory is not None:
            raise ValueError('Dense characterization requires the sealed BM25 comparison')
        return ArchitectureLeaderboard.model_validate(baseline.model_dump())
    _require_private_directory(characterization_directory)
    raw = _private_file(characterization_directory, 'projection.json').read_bytes()
    seal = json.loads(_private_file(characterization_directory, 'projection-sha256.json').read_bytes())
    if seal != checksum(raw):
        raise ValueError('BM25 characterization projection seal does not match')
    capsule = _CharacterizationCapsule.model_validate_json(raw)
    if capsule.baseline_sha256 != digest:
        raise ValueError('BM25 characterization does not reference the verified architecture baseline')
    leaderboard = _extend_leaderboard(baseline, capsule)
    if dense_directory is not None:
        from .dense_leaderboard import append_dense_characterization

        if lexical_dense_directory is not None:
            from .lexical_dense_leaderboard import DENSE_PROJECTION_SHA256, append_lexical_dense_characterization

            leaderboard = append_dense_characterization(leaderboard, dense_directory, bm25_projection_sha256=seal,
                                                        expected_projection_sha256=DENSE_PROJECTION_SHA256)
            return append_lexical_dense_characterization(leaderboard, lexical_dense_directory,
                                                        dense_projection_sha256=DENSE_PROJECTION_SHA256)
        return append_dense_characterization(leaderboard, dense_directory, bm25_projection_sha256=seal,
                                             expected_projection_sha256=expected_dense_projection_sha256)
    return leaderboard


def _extend_leaderboard(baseline: ArchitectureBaseline, capsule: _CharacterizationCapsule) -> ArchitectureLeaderboard:
    original = {row.run_id: row for row in baseline.rows}
    controls = {row.arm: row for row in baseline.rows if row.architecture == HYBRID_RECONCILIATION}
    incoming = {row.arm: row for row in capsule.rows}
    design = get_agent_design(RETRIEVED_HYBRID_RECONCILIATION).label
    if (set(incoming) != {'A', 'B'} or len({row.run_id for row in capsule.rows}) != 2
            or any(row.run_id in original or (row.architecture, row.version, row.label)
                   != (design.id, design.version, design.name) for row in capsule.rows)):
        raise ValueError('BM25 characterization requires two distinct registered Run rows')
    for arm, row in incoming.items():
        expected = {matter.matter: matter.conditions for matter in controls[arm].matters}
        actual = {matter.matter: matter.conditions for matter in row.matters}
        if row.qualified_graph.inputs != 34 or len(row.matters) != len(expected) or actual != expected:
            raise ValueError('BM25 characterization must use the same Matter and Condition scope as its control')
    for run_id, revised in capsule.baseline_semantic_updates.items():
        if run_id not in original:
            raise ValueError('A semantic update must identify an original baseline Run')
        _verify_refined_bounds(original[run_id].semantic, revised)
    rows = [row.model_copy(update={'semantic': capsule.baseline_semantic_updates[row.run_id]})
            if row.run_id in capsule.baseline_semantic_updates else row for row in baseline.rows]
    rows += list(capsule.rows)
    comparisons = _leaderboard_comparisons(baseline, capsule, controls, incoming)
    pending = any(row.semantic.state not in ('complete', 'complete_with_failures') for row in rows)
    bounded = any(not bound['determinate'] for row in rows
                  for bound in row.semantic.score_bounds.model_dump().values())
    state = 'pending_judgments' if pending else 'settled_with_bounds' if bounded else 'complete'
    if capsule.state != state:
        raise ValueError('Characterization status differs from the settled state of its headline scores')
    status = BM25Characterization(graph_report_sha256=capsule.graph_report_sha256, state=capsule.state,
                                  progression=capsule.progression)
    return ArchitectureLeaderboard(state=baseline.state, evaluation=baseline.evaluation, roster=baseline.roster,
                                    campaign=baseline.campaign, rows=rows, comparisons=comparisons,
                                    characterization=status)


def _verify_refined_bounds(previous: ArchitectureSemantic, revised: ArchitectureSemantic) -> None:
    for name in SemanticScoreBounds.model_fields:
        before = getattr(previous.score_bounds, name)
        after = getattr(revised.score_bounds, name)
        if before.lower is None or before.upper is None:
            continue
        if after.lower is None or after.upper is None or after.lower < before.lower or after.upper > before.upper:
            raise ValueError('A refined score must stay within the sealed baseline bounds')


def _leaderboard_comparisons(baseline: ArchitectureBaseline, capsule: _CharacterizationCapsule,
                             controls: dict[Literal['A', 'B'], ArchitectureBaselineRow],
                             incoming: dict[Literal['A', 'B'], ArchitectureBaselineRow]) -> list[ArchitectureComparison]:
    def key(row: ArchitectureComparison) -> tuple[str, str, str, str]:
        return (row.arm, row.architecture, row.left_run_id, row.right_run_id)

    original = {key(row): row for row in baseline.comparisons}
    updated = {key(row): row for row in capsule.comparisons}
    bm25 = {(arm, row.architecture, controls[arm].run_id, row.run_id) for arm, row in incoming.items()}
    affected = {identity for identity, row in original.items()
                if {row.left_run_id, row.right_run_id} & capsule.baseline_semantic_updates.keys()}
    if (len(updated) != len(capsule.comparisons) or set(updated) != bm25 | affected
            or any(not updated[identity].shared_upstream for identity in bm25)
            or any(updated[identity].shared_upstream != original[identity].shared_upstream for identity in affected)):
        raise ValueError('BM25 characterization comparisons must bind each same-arm control and refreshed baseline pair')
    return [updated.get(identity, row) for identity, row in original.items()] + [
        updated[identity] for identity in sorted(bm25)]


def configured_architecture_leaderboard() -> ArchitectureLeaderboard | None:
    directory = os.getenv(BASELINE_ENV)
    if not directory:
        return None
    characterization = os.getenv(CHARACTERIZATION_ENV)
    dense = os.getenv(DENSE_CHARACTERIZATION_ENV)
    lexical_dense = os.getenv(LEXICAL_DENSE_CHARACTERIZATION_ENV)
    return read_architecture_leaderboard(Path(directory), Path(characterization) if characterization else None,
        Path(dense) if dense else None, Path(lexical_dense) if lexical_dense else None)


def mount_architecture_baseline(app: FastAPI) -> None:
    @app.get(BASELINE_PATH, response_model=ArchitectureLeaderboard)
    def architecture_baseline() -> ArchitectureLeaderboard:
        try:
            leaderboard = configured_architecture_leaderboard()
        except (OSError, ValueError):
            raise HTTPException(409, 'Architecture baseline failed commitment verification.') from None
        if leaderboard is None:
            raise HTTPException(404, 'Architecture baseline is not configured.')
        return leaderboard


def _require_private_directory(directory: Path) -> None:
    if not directory.is_absolute() or directory.is_symlink() or directory.resolve() != directory:
        raise ValueError('Architecture capsule path must be absolute and canonical')
    if not directory.is_dir() or directory.stat().st_mode & 0o077:
        raise ValueError('Architecture capsule must be a private directory')


def _private_file(directory: Path, name: str) -> Path:
    path = directory / name
    if (path.is_symlink() or not path.is_file() or path.resolve() != path
            or path.stat().st_mode & 0o077):
        raise ValueError(f'Architecture baseline {name} must be a private regular file')
    return path


def _verify_campaign_authority(report: ArchitectureBaseline, authority: _CampaignAuthority) -> None:
    campaign = report.campaign
    if (campaign.matrix_sha256 != authority.matrix_sha256
            or campaign.maximum_attempts != authority.maximum_attempts
            or _decimal(campaign.authorized_usd) != _decimal(authority.maximum_usd)):
        raise ValueError('Architecture baseline campaign authority does not match the sealed matrix')
    if campaign.reserved_attempts > campaign.maximum_attempts:
        raise ValueError('Architecture baseline reservations exceed the authorized attempt cap')
    if _decimal(campaign.bound_usd) > _decimal(campaign.authorized_usd):
        raise ValueError('Architecture baseline cost bound exceeds the authorized amount')
    if (report.state == 'complete') != (campaign.stop is None):
        raise ValueError('Architecture baseline state and campaign stop disagree')


def _verify_report_compatibility(report: ArchitectureBaseline) -> None:
    roster = load_roster()
    expected = report.evaluation.model_copy(update={
        'prompt_sha256': APPROVED_PROMPT_SHA256,
        'roster_sha256': roster.sha256,
        'qualified_reference_sha256': roster.definition.qualified.private_register_sha256,
        'scorer_sha256': benchmark_v4_scoring_identity(benchmark_v4_scoring_digest()),
    })
    if report.evaluation != expected:
        raise ValueError('Architecture baseline evaluator, prompt, or reference commitment differs')
    if (report.evaluation.contract != PAIR_EVIDENCE_CONTRACT
            or report.evaluation.policy != RELIABILITY_POLICY):
        raise ValueError('Architecture baseline evaluator policy is unsupported')
    try:
        judge_prompt_for_commitment(report.evaluation.prompt_sha256)
    except ValueError:
        raise ValueError('Architecture baseline prompt commitment is unavailable') from None
    if len(report.rows) != 2 * len({(row.architecture, row.version) for row in report.rows}):
        raise ValueError('Architecture baseline requires one Run in each matched arm')

    roster_keys = set(BASELINE_DESIGNS)
    seen_slots: set[tuple[str, int, str]] = set()
    run_ids: set[str] = set()
    row_by_run: dict[str, ArchitectureBaselineRow] = {}
    matter_keys = {item.matter for item in roster.inputs[:-1]}
    for row in report.rows:
        design = get_agent_design(row.architecture, version=row.version)
        if (row.architecture, row.version) not in roster_keys or row.label != design.label.name:
            raise ValueError('Architecture baseline row does not match the registered Agent Design')
        slot_key = row.architecture, row.version, row.arm
        if slot_key in seen_slots:
            raise ValueError('Architecture baseline has a duplicate architecture and arm row')
        if row.run_id in run_ids:
            raise ValueError('Architecture baseline contains duplicate Run IDs')
        seen_slots.add(slot_key)
        run_ids.add(row.run_id)
        row_by_run[row.run_id] = row
        if row.qualified_graph.inputs != 34:
            raise ValueError('Architecture baseline qualified graph scope differs from the frozen roster')
        if len(row.matters) != len(matter_keys) or {item.matter for item in row.matters} != matter_keys:
            raise ValueError('Architecture baseline per-Matter scope differs from the frozen roster')
        if sum(item.conditions for item in row.matters) != 34:
            raise ValueError('Architecture baseline per-Matter condition totals differ from the roster')
    expected_slots = {(identity, version, arm) for identity, version in roster_keys for arm in ('A', 'B')}
    if seen_slots != expected_slots:
        raise ValueError('Architecture baseline does not cover its frozen designs in both arms')

    comparison_keys: set[tuple[str, str, str]] = set()
    for comparison in report.comparisons:
        comparison_key = comparison.arm, comparison.architecture, comparison.right_run_id
        if comparison_key in comparison_keys:
            raise ValueError('Architecture baseline contains duplicate paired comparisons')
        comparison_keys.add(comparison_key)
        right = row_by_run.get(comparison.right_run_id)
        left = row_by_run.get(comparison.left_run_id)
        if (right is None or left is None or right.arm != comparison.arm
                or right.architecture != comparison.architecture or left.arm != comparison.arm):
            raise ValueError('Architecture baseline comparison references an incompatible Run')


def _decimal(value: str) -> Decimal:
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError) as error:
        raise ValueError('Architecture baseline currency value is invalid') from error
    if not result.is_finite() or result < 0:
        raise ValueError('Architecture baseline currency value is invalid')
    return result
