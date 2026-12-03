"""Versioned PCG case commissioning and documentary qualification contracts."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmark_v3.exploratory_consensus import Citation, Position, Review
from private_client_graph.evaluation import _edge
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.models.source import Source
from private_client_graph.models.types import RelationshipType

from .reviewer import ReviewerContractVersion


Text = Annotated[str, Field(min_length=1)]
Key = Annotated[str, Field(pattern=r'^[a-zA-Z0-9_-]{1,80}$')]
Disposition = Literal['admitted', 'diagnostic_only', 'rejected', 'failed', 'limits_reached', 'cancelled']
MultiSource = Literal['qualified', 'single_source_alternative', 'check_incomplete']
Stage = Literal['design', 'author', 'review', 'adjudicate', 'search_plan', 'triage',
                'utility', 'coordinate', 'extension']


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)


class Hypothesis(Contract):
    question: Text
    capability: Text
    expected_observation: str = ''
    disconfirming_observation: str = ''


class CaseCriterion(Contract):
    unit: Literal['sources', 'relationships', 'formal_targets', 'multi_source_targets']
    minimum: int = Field(ge=0)
    maximum: int | None = Field(default=None, ge=0)
    predicate: RelationshipType | None = None

    @model_validator(mode='after')
    def valid_range(self):
        if self.maximum is not None and self.maximum < self.minimum:
            raise ValueError('A criterion maximum cannot be below its minimum')
        if self.predicate and self.unit == 'sources':
            raise ValueError('Source counts cannot use a relationship filter')
        return self


AUTHOR_OUTPUT_LIMIT = 2048
REVIEW_OUTPUT_LIMIT = 8192


class ModelRoute(Contract):
    model: Text = 'deepseek/deepseek-v4-flash'
    provider: Text = 'deepinfra'
    family: Text = 'deepseek'
    temperature: float | None = Field(default=None, ge=0, le=2)
    timeout_seconds: int = Field(default=90, gt=0)
    input_limit: int = Field(default=32768, gt=0)
    output_limit: int = Field(default=4096, gt=0)
    input_usd_per_million: Decimal = Field(default=Decimal('1.5'), ge=0)
    output_usd_per_million: Decimal = Field(default=Decimal('7.5'), ge=0)

    @property
    def reservation(self) -> Decimal:
        return (self.input_limit * self.input_usd_per_million
                + self.output_limit * self.output_usd_per_million) / 1_000_000


class ReviewerSeat(Contract):
    id: Key
    route: ModelRoute = Field(default_factory=lambda: ModelRoute(output_limit=REVIEW_OUTPUT_LIMIT))


class Qualification(Contract):
    version: Literal['pcg-v5-qualification-v2'] = 'pcg-v5-qualification-v2'
    reviewer_contract: ReviewerContractVersion | None = Field(default=None, exclude_if=lambda value: value is None)
    seats: tuple[ReviewerSeat, ...] = Field(
        default_factory=lambda: tuple(ReviewerSeat(id=f'r{i}') for i in range(1, 6)), min_length=1)
    threshold: int = Field(default=3, gt=0)
    designer: ModelRoute = Field(default_factory=ModelRoute)
    author: ModelRoute = Field(default_factory=lambda: ModelRoute(output_limit=AUTHOR_OUTPUT_LIMIT))
    adjudicator: ModelRoute = Field(default_factory=ModelRoute)
    search_followup: bool = False
    max_sources: int = Field(default=6, ge=1, le=65)

    @model_validator(mode='after')
    def valid_panel(self):
        if len({seat.id for seat in self.seats}) != len(self.seats):
            raise ValueError('Reviewer seat IDs must be unique')
        if not len(self.seats) // 2 < self.threshold <= len(self.seats):
            raise ValueError('Threshold must be an attainable affirmative majority')
        return self


def preferred_qualification() -> Qualification:
    routes = (
        ModelRoute(output_limit=REVIEW_OUTPUT_LIMIT),
        ModelRoute(model='openai/gpt-5-mini', provider='openai', family='openai',
                   output_limit=REVIEW_OUTPUT_LIMIT),
        ModelRoute(model='anthropic/claude-haiku-4.5', provider='anthropic', family='anthropic',
                   output_limit=REVIEW_OUTPUT_LIMIT),
    )
    return Qualification(
        seats=tuple(ReviewerSeat(id=f'r{index}', route=route)
                    for index, route in enumerate((routes[0], routes[0], routes[1], routes[1], routes[2]), 1)),
        adjudicator=ModelRoute(model='google/gemini-3.8-flash', provider='google-ai-studio', family='google'),
        search_followup=True,
    )


class RemediationPolicy(Contract):
    version: Literal['pcg-v5-remediation-v1'] = 'pcg-v5-remediation-v1'
    stages: tuple[Stage, ...] = Field(min_length=1)
    reviewer_reconsideration: bool = False

    @model_validator(mode='after')
    def valid_scope(self):
        if len(set(self.stages)) != len(self.stages):
            raise ValueError('Remediation stages must be unique')
        if self.reviewer_reconsideration and 'review' not in self.stages:
            raise ValueError('Reviewer reconsideration requires reviewer remediation')
        return self


class ToolExecutionPolicy(Contract):
    version: Literal['pcg-v5-tool-execution-v2'] = 'pcg-v5-tool-execution-v2'
    stages: tuple[Stage, ...] = Field(min_length=1)
    reviewer_reconsideration: bool = False
    model_turns: int = Field(default=4, ge=1, le=8)
    tool_actions: int = Field(default=4, ge=1, le=8)
    input_tokens: int = Field(default=131072, gt=0)
    output_tokens: int = Field(default=32768, gt=0)
    seconds: int = Field(default=540, gt=0)

    @model_validator(mode='after')
    def valid_scope(self):
        if len(set(self.stages)) != len(self.stages):
            raise ValueError('Tool execution stages must be unique')
        if self.reviewer_reconsideration and 'review' not in self.stages:
            raise ValueError('Reviewer reconsideration requires reviewer tool execution')
        return self

    def payable_turns(self, route: ModelRoute) -> int:
        return min(self.model_turns, self.input_tokens // route.input_limit, self.output_tokens // route.output_limit)


class Limits(Contract):
    attempts: int = Field(default=40, gt=0)
    max_usd: Decimal = Field(default=Decimal('4'), ge=0)
    repairs: int = Field(default=1, ge=0, le=1)
    output_retries: Literal[0, 1] = 0
    tool_execution: ToolExecutionPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    remediation: RemediationPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    parallelism: int = Field(default=5, gt=0, le=32)
    seconds: int = Field(default=2700, gt=0)
    total_input_tokens: int | None = Field(default=None, gt=0, exclude_if=lambda value: value is None)
    total_output_tokens: int | None = Field(default=None, gt=0, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def one_correction_policy(self):
        if sum(bool(policy) for policy in (self.remediation, self.output_retries, self.tool_execution)) > 1:
            raise ValueError('Choose one correction policy')
        return self


class CoordinationPolicy(Contract):
    version: Literal['pcg-v5-objective-v1'] = 'pcg-v5-objective-v1'
    decisions_per_revision: int = Field(default=3, ge=1, le=4)
    allow_source_extension: bool = False
    allow_documentary_reauthoring: bool = False


class CaseRequest(Contract):
    objective: Literal['relationship_coverage', 'negative_control'] = Field(
        default='relationship_coverage',
        description='Commissioned purpose. Select negative_control explicitly for an absence-of-support contrast.',
    )
    hypothesis: Hypothesis | None = None
    documentary_brief: str | None = None
    preferences: tuple[Text, ...] = ()
    criteria: tuple[CaseCriterion, ...] = ()
    qualification: Qualification = Field(default_factory=Qualification)
    limits: Limits = Field(default_factory=Limits)
    visibility: Literal['development', 'untouched'] = 'development'
    coordination: CoordinationPolicy | None = Field(default=None, exclude_if=lambda value: value is None)


class SourceBrief(Contract):
    id: Key
    participant: Text
    date: date
    purpose: Text
    known_facts: tuple[Text, ...]
    received: tuple[Key, ...] = ()


class MatterPlan(Contract):
    cutoff: date
    setting: Text
    contribution: Text
    documentary_independence: Text
    coverage_reflection: str = Field(min_length=1, pattern=r'\S')
    sources: tuple[SourceBrief, ...] = Field(min_length=1)

    @model_validator(mode='after')
    def dependencies_precede_use(self):
        seen: dict[str, date] = {}
        for brief in self.sources:
            if (brief.id in seen or brief.date > self.cutoff or len(set(brief.received)) != len(brief.received)
                    or any(key not in seen or seen[key] > brief.date for key in brief.received)):
                raise ValueError('Source IDs and dated correspondence must be valid in dependency order')
            seen[brief.id] = brief.date
        return self


class DocumentaryText(Contract):
    title: Text
    text: Text


class Alternative(Contract):
    members: tuple[Citation, ...] = Field(min_length=1)
    contributions: tuple[Text, ...] = Field(min_length=1)


class Ruling(Contract):
    source: Text
    predicate: RelationshipType
    target: Text
    decision: Literal['supported', 'not_established', 'unresolved']
    reason: Text
    support: tuple[Citation, ...] = ()
    alternatives: tuple[Alternative, ...] = ()
    single_source_check: Literal['found', 'complete_no_alternative', 'incomplete'] = 'incomplete'

    @property
    def edge(self) -> SemanticEdge:
        return _edge(self.source, self.predicate, self.target)


class Adjudication(Contract):
    rulings: tuple[Ruling, ...]
    inspected_sources: tuple[Key, ...]
    limitations: tuple[Text, ...] = ()


DisputeKind = Literal['minority_proposition', 'majority_objection', 'unresolved_ruling',
                      'documentary_contradiction', 'open_question']


class Dispute(Contract):
    id: Key
    kind: DisputeKind
    edge: SemanticEdge | None = None
    position: Position | None = None
    reason: Text
    routes: tuple[tuple[Citation, ...], ...] = ()


class DisputeDisposition(Contract):
    issue_id: Key
    decision: Literal['resolved', 'immaterial', 'unresolved', 'construction_defect']
    reason: Text


class Triage(Contract):
    dispositions: tuple[DisputeDisposition, ...]
    defective_source: Key | None = None
    defect: str | None = None
    documentary_basis: tuple[Citation, ...] = ()
    reason: Text


class DisputeReview(Contract):
    revision: int
    issues: tuple[Dispute, ...]
    assessment: Triage


class Vote(Contract):
    edge: SemanticEdge
    counts: dict[str, int]


class FormalTarget(Contract):
    edge: SemanticEdge
    alternatives: tuple[Alternative, ...]
    multi_source: MultiSource


class Reference(Contract):
    sources: tuple[Source, ...]
    cutoff: date
    votes: tuple[Vote, ...]
    reviews: dict[str, Review]
    adjudication: Adjudication
    graph_edges: tuple[SemanticEdge, ...]
    proofs: tuple[FormalTarget, ...]


class Admission(Contract):
    case_id: Key
    revision: int
    visibility: Literal['development', 'untouched']
    setting: Text
    contribution: Text
    documentary_independence: Text
    qualification: Qualification
    reference: Reference


class CriterionResult(Contract):
    criterion: CaseCriterion
    actual: int
    met: bool


class PanelDiagnostics(Contract):
    revision: int
    seats: dict[str, Literal['valid', 'failed', 'malformed', 'uncertain', 'not_dispatched']]
    votes: tuple[Vote, ...]


class BenchmarkUtility(Contract):
    documentary_realism: Literal['adequate', 'concern']
    natural_evidence: Literal['adequate', 'concern']
    ontology_fit: Literal['adequate', 'concern']
    history_independence: Literal['adequate', 'concern', 'not_assessed']
    portfolio_contribution: Literal['adequate', 'concern']
    rationale: Text
    extension_basis: tuple[Citation, ...] = ()
    extension_reason: Text | None = None


class ObjectiveOutcome(Contract):
    status: Literal['completed', 'incomplete']
    reason: Text
    scientific_admission: bool
    criteria_met: bool
    utility: BenchmarkUtility | None = None
    qualification_rounds: int = Field(ge=0)
    reserved_input_tokens: int = Field(ge=0)
    reserved_output_tokens: int = Field(ge=0)


class CaseResult(Contract):
    case_id: Key
    disposition: Disposition
    reason: str
    admission: Admission | None = None
    criteria: tuple[CriterionResult, ...] = ()
    panels: tuple[PanelDiagnostics, ...] = ()
    disputes: tuple[DisputeReview, ...] = ()
    attempts: int = 0
    reserved_usd: Decimal = Decimal(0)
    reported_usd: Decimal | None = None
    receipt_digests: dict[str, str] = Field(default_factory=dict)
    objective_outcome: ObjectiveOutcome | None = Field(default=None, exclude_if=lambda value: value is None)
