"""Versioned PCG case commissioning and documentary qualification contracts."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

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
                'utility', 'coordinate', 'diagnose_development', 'extension', 'reflect',
                'verify_construction', 'audit_construction']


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
    wire_byte_limit: int | None = Field(default=None, gt=0, exclude_if=lambda value: value is None)
    output_limit: int = Field(default=4096, gt=0)
    input_usd_per_million: Decimal = Field(default=Decimal('1.5'), ge=0)
    output_usd_per_million: Decimal = Field(default=Decimal('7.5'), ge=0)

    @property
    def reservation(self) -> Decimal:
        return (self.input_limit * self.input_usd_per_million
                + self.output_limit * self.output_usd_per_million) / 1_000_000

    @model_validator(mode='after')
    def valid_wire_bound(self):
        if self.wire_byte_limit is not None and self.wire_byte_limit > self.input_limit:
            raise ValueError('The conservative wire byte limit cannot exceed the reserved input token bound')
        return self


class ReviewerSeat(Contract):
    id: Key
    route: ModelRoute = Field(default_factory=lambda: ModelRoute(output_limit=REVIEW_OUTPUT_LIMIT))


class Qualification(Contract):
    version: Literal['pcg-v5-qualification-v2'] = 'pcg-v5-qualification-v2'
    citation_selection: Literal['pcg-v5-citation-selection-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)
    vote_comparison: Literal['pcg-v5-documentary-casing-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)
    reviewer_contract: ReviewerContractVersion | None = Field(default=None, exclude_if=lambda value: value is None)
    adjudication_contract: Literal['pcg-v5-passage-contributions-v1'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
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


class ToolTaskLimits(Contract):
    model_turns: int = Field(default=4, ge=1, le=20)
    tool_actions: int = Field(default=4, ge=1, le=20)
    input_tokens: int = Field(default=131072, gt=0)
    output_tokens: int = Field(default=32768, gt=0)
    seconds: int = Field(default=540, gt=0)

    def payable_turns(self, route: ModelRoute) -> int:
        return min(self.model_turns, self.input_tokens // route.input_limit, self.output_tokens // route.output_limit)


class ToolExecutionPolicy(ToolTaskLimits):
    version: Literal['pcg-v5-tool-execution-v2', 'pcg-v5-tool-execution-v3'] = 'pcg-v5-tool-execution-v2'
    stages: tuple[Stage, ...] = Field(min_length=1)
    reviewer_reconsideration: bool = False
    stage_limits: dict[Stage, ToolTaskLimits] = Field(default_factory=dict, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def valid_scope(self):
        if len(set(self.stages)) != len(self.stages):
            raise ValueError('Tool execution stages must be unique')
        if self.reviewer_reconsideration and 'review' not in self.stages:
            raise ValueError('Reviewer reconsideration requires reviewer tool execution')
        if not set(self.stage_limits) <= set(self.stages):
            raise ValueError('Stage limits may override only enabled tool execution stages')
        for stage in self.stages:
            bounds = self.limits_for(stage)
            ceiling = (20 if stage == 'design' else
                       12 if stage == 'review' and self.version == 'pcg-v5-tool-execution-v3' else 8)
            if max(bounds.model_turns, bounds.tool_actions) > ceiling:
                raise ValueError(f'{stage} permits at most {ceiling} corrective turns or actions')
        return self

    def limits_for(self, stage: Stage) -> ToolTaskLimits:
        return self.stage_limits.get(stage, self)


class ContextTier(Contract):
    wire_bytes: int = Field(gt=0, le=65536)
    input_tokens: int = Field(gt=0, le=65536)


class InputContextPolicy(Contract):
    version: Literal['pcg-v5-input-context-v1'] = 'pcg-v5-input-context-v1'
    tiers: tuple[ContextTier, ...] = (
        ContextTier(wire_bytes=49152, input_tokens=49152), ContextTier(wire_bytes=65536, input_tokens=65536))

    @model_validator(mode='after')
    def ascending_context(self):
        wire, tokens = 0, 0
        for tier in self.tiers:
            if not (wire < tier.wire_bytes <= tier.input_tokens and tokens < tier.input_tokens):
                raise ValueError('Context tiers must increase both limits within the conservative token bound')
            wire, tokens = tier.wire_bytes, tier.input_tokens
        return self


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
    input_context: InputContextPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    native_construction: bool = Field(default=False, exclude_if=lambda value: not value)
    construction_handoff: Literal['pcg-v5-construction-handoff-v1'] | None = Field(
        default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def one_correction_policy(self):
        if sum(bool(policy) for policy in (self.remediation, self.output_retries, self.tool_execution)) > 1:
            raise ValueError('Choose one correction policy')
        if self.construction_handoff and not self.native_construction:
            raise ValueError('Construction handoff requires native construction tools')
        return self


class ReflectionExecution(Contract):
    version: Literal['pcg-v5-reflection-execution-v1'] = 'pcg-v5-reflection-execution-v1'
    max_inspections: int = Field(default=3, ge=1, le=3)


class ReflectionProgressPolicy(Contract):
    version: Literal['pcg-reflection-progress-v1'] = 'pcg-reflection-progress-v1'
    discretionary_turns: int = Field(ge=0)
    stagnation_turns: int = Field(ge=1)
    completion_turns: int = Field(ge=1)


class ConstructionReflection(Contract):
    version: Literal['pcg-v5-construction-reflection-v1', 'pcg-v5-construction-reflection-v2',
                     'pcg-v5-construction-reflection-v3', 'pcg-v5-construction-reflection-v4'] = (
        'pcg-v5-construction-reflection-v1')
    findings: Literal['pcg-v5-reflection-findings-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)
    draft_turns: int = Field(default=6, ge=1, le=40)
    draft_repairs: int = Field(default=2, ge=0, le=6)
    execution: ReflectionExecution | None = Field(default=None, exclude_if=lambda value: value is None)
    progress: ReflectionProgressPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    essential_documents: dict[Key, Text] = Field(default_factory=dict, max_length=6,
                                                exclude_if=lambda value: not value)

    @property
    def proportionate(self) -> bool:
        return self.version == 'pcg-v5-construction-reflection-v4'

    @model_validator(mode='after')
    def bounded_progress(self):
        if self.proportionate != bool(self.essential_documents):
            raise ValueError('Reflection v4 requires explicit essential documents')
        if self.version == 'pcg-v5-construction-reflection-v1':
            if self.draft_turns > 8 or self.draft_repairs > 2:
                raise ValueError('The original reflection contract allows eight turns and two repairs')
        elif self.version == 'pcg-v5-construction-reflection-v2' and (self.draft_turns > 20 or self.draft_repairs > 3):
            raise ValueError('Reflection v2 permits twenty turns and three repairs')
        elif self.progress is None or self.progress.completion_turns < 3:
            raise ValueError('Expanded reflection requires progress tracking and three protected completion turns')
        if self.progress:
            if not self.execution or not self.findings:
                raise ValueError('Progress-aware reflection requires native execution and tracked findings')
            if self.progress.discretionary_turns + self.progress.completion_turns > self.draft_turns:
                raise ValueError('Discretionary and completion turns must fit the draft turn ceiling')
            if self.progress.stagnation_turns > self.draft_turns:
                raise ValueError('The stagnation threshold must fit the draft turn ceiling')
        return self



class CoordinationPolicy(Contract):
    version: Literal['pcg-v5-objective-v1', 'pcg-v5-objective-v2'] = 'pcg-v5-objective-v1'
    decisions_per_revision: int = Field(default=3, ge=1, le=10)
    allow_source_extension: bool = False
    allow_documentary_reauthoring: bool = False
    reflection: ConstructionReflection | None = Field(default=None, exclude_if=lambda value: value is None)


class CaseRequest(Contract):
    terminal_diagnostics: Literal['pcg-v5-terminal-diagnostics-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)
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
    reflection_draft: 'ReflectionDraft | None' = Field(default=None, exclude_if=lambda value: value is None)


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
        dates = {brief.id: brief.date for brief in self.sources}
        seen: dict[str, date] = {}
        errors: list[InitErrorDetails] = []
        for index, brief in enumerate(self.sources):
            path = ('sources', index)
            if brief.id in seen:
                errors.append(_plan_error((*path, 'id'), brief.id, 'duplicate_source_id',
                                          f'Use a unique Source ID. {brief.id} is already in the plan.'))
            if brief.date > self.cutoff:
                errors.append(_plan_error((*path, 'date'), brief.date, 'source_after_cutoff',
                                          f'Source date {brief.date} is after the cutoff {self.cutoff}.'))
            received: set[str] = set()
            for position, key in enumerate(brief.received):
                problem = _dependency_problem(brief, key, received, seen, dates)
                if problem:
                    errors.append(_plan_error((*path, 'received', position), key, *problem))
                received.add(key)
            seen[brief.id] = brief.date
        if errors:
            raise ValidationError.from_exception_data('MatterPlan', errors)
        return self


def _dependency_problem(brief: SourceBrief, key: str, received: set[str],
                        seen: dict[str, date], dates: dict[str, date]) -> tuple[str, str] | None:
    if key in received:
        return 'duplicate_source_dependency', f'List earlier Source {key} once in received.'
    if key == brief.id:
        return 'self_source_dependency', f'A Source cannot receive itself. Remove {key} from received.'
    if key not in dates:
        return 'unknown_source_dependency', f'Source {key} is absent from the plan. Use an existing earlier Source ID.'
    dependency_date = seen.get(key, dates[key])
    if dependency_date > brief.date:
        return ('source_dependency_later_date',
                f'{brief.id} ({brief.date}) cannot receive {key} ({dependency_date}). Use only correspondence '
                'already available on the receiving Source date.')
    if key not in seen:
        return ('source_dependency_order',
                f'Place received Source {key} before {brief.id} in the plan if that correspondence was available.')
    return None


def _plan_error(path: tuple[str | int, ...], value: str | date, code: str, message: str) -> InitErrorDetails:
    return {'type': PydanticCustomError(code, message), 'loc': path, 'input': value}


class DocumentaryText(Contract):
    title: Text
    text: Text


class DraftSource(DocumentaryText):
    id: Key


class ReflectionDraft(Contract):
    version: Literal['pcg-v5-matched-reflection-draft-v1'] = 'pcg-v5-matched-reflection-draft-v1'
    matter: MatterPlan
    sources: tuple[DraftSource, ...]
    retained_findings: tuple[dict[str, Any], ...] = Field(default=(), max_length=8, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def bound_sources(self):
        if [source.id for source in self.sources] != [brief.id for brief in self.matter.sources]:
            raise ValueError('Supply the exact ordered Sources of the synthetic reflection draft')
        if any(not source.title.strip() or not source.text.strip() for source in self.sources):
            raise ValueError('Matched draft Sources need a title and documentary text')
        return self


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


class PassageContribution(Contract):
    citation: Citation
    contribution: str = Field(min_length=1, pattern=r'\S', description='The material role of this exact citation.')


class PairedAlternative(Contract):
    members: tuple[PassageContribution, ...] = Field(min_length=1)

    def canonical_route(self) -> Alternative:
        return Alternative(members=tuple(member.citation for member in self.members),
                           contributions=tuple(member.contribution for member in self.members))


class PairedRuling(Contract):
    source: Text
    predicate: RelationshipType
    target: Text
    decision: Literal['supported', 'not_established', 'unresolved']
    reason: Text
    support: tuple[Citation, ...] = ()
    alternatives: tuple[PairedAlternative, ...] = ()
    single_source_check: Literal['found', 'complete_no_alternative', 'incomplete'] = 'incomplete'

    def canonical_ruling(self) -> Ruling:
        return Ruling.model_validate({
            **self.model_dump(exclude={'alternatives'}),
            'alternatives': tuple(route.canonical_route() for route in self.alternatives),
        })


class PairedAdjudication(Contract):
    """Provider response whose route members explicitly bind each citation to its contribution."""

    rulings: tuple[PairedRuling, ...]
    inspected_sources: tuple[Key, ...]
    limitations: tuple[Text, ...] = ()

    def canonical_adjudication(self) -> Adjudication:
        return Adjudication(rulings=tuple(ruling.canonical_ruling() for ruling in self.rulings),
                            inspected_sources=self.inspected_sources, limitations=self.limitations)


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


class QualificationDiagnostic(Contract):
    category: Literal['documentary_defect', 'reviewer_execution', 'insufficient_quorum',
                      'adjudication_unavailable', 'scientific_disagreement', 'utility_limitation']
    detail: Text
    revision: int | None = None
    seat: Key | None = None
    source_id: Key | None = None
    receipt: str | None = None


class CaseResult(Contract):
    case_id: Key
    diagnostics: tuple[QualificationDiagnostic, ...] = Field(default=(), exclude_if=lambda value: not value)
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
