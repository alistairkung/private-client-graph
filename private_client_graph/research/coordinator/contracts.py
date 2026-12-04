"""Scientific commitments and typed Coordinator tool arguments."""

from typing import Literal

from pydantic import Field, model_validator

from benchmark_v3.exploratory_consensus import Citation
from private_client_graph.rsi.contracts import Commit
from private_client_graph.research.benchmark_v5.contracts import Contract, Key, Text

from .authority import Design
from .rsi_contracts import ArchitectureReference, Intervention, RsiInterventionArguments


Metric = Literal['graph_f1', 'evidence_adjusted_f1', 'evidence_support', 'proof_completion', 'multi_source_coverage']


class Hypothesis(Contract):
    mechanism: Text
    observations: tuple[Text, ...] = Field(min_length=1)
    prediction: Text
    rivals: tuple[Text, ...] = Field(min_length=1)
    contrast: Text
    disconfirmation: Text


class Cohort(Contract):
    name: Key
    eligibility: Text
    count: int = Field(gt=0)
    minimum: int = Field(gt=0)
    control: bool = False
    comparability: str = ''

    @model_validator(mode='after')
    def viable(self):
        if self.minimum > self.count or (self.control and not self.comparability.strip()):
            raise ValueError('A control needs comparability and every minimum must fit the planned allocation')
        return self


class Outcome(Contract):
    metric: Metric
    support_at_least: float
    disconfirm_at_most: float
    direction: Literal['increase', 'decrease'] = 'increase'

    @model_validator(mode='after')
    def ordered(self):
        if not -1 <= self.disconfirm_at_most < self.support_at_least <= 1:
            raise ValueError('Use distinct, ordered effect thresholds on the canonical delta scale')
        return self


class EvidenceGuardrail(Contract):
    metric: Literal['evidence_adjusted_f1', 'evidence_support', 'proof_completion', 'multi_source_coverage']
    minimum_delta: float = Field(ge=-1, le=1)


class Guardrails(Contract):
    minimum_false_positive_removals: int | None = Field(default=None, ge=0)
    maximum_true_positive_removals: int | None = Field(default=None, ge=0)
    maximum_new_unavailable: int | None = Field(default=None, ge=0)
    evidence: EvidenceGuardrail | None = None


class PrioritizedHypothesis(Contract):
    hypothesis: Hypothesis
    decision: Literal['selected', 'deferred', 'rejected']
    rationale: Text


class RoundRef(Contract):
    round_id: Key


class RunRef(RoundRef):
    arm: Literal['baseline', 'treatment']


class _RoundCommitments(RoundRef):
    hypothesis: Hypothesis
    cohorts: tuple[Cohort, ...] = Field(min_length=1)
    outcome: Outcome
    selection_reason: Text
    alternatives: tuple[PrioritizedHypothesis, ...] = ()
    guardrails: Guardrails = Field(default_factory=Guardrails)
    exploratory: bool = False
    judge_calls: int = Field(default=0, ge=0)
    run_seconds: int = Field(default=600, gt=0)
    stopping_rule: str = 'Close the round at its planned allocation or when the minimum contrast is infeasible.'


class RegisteredDesignRoundArguments(_RoundCommitments):
    baseline: Design
    treatment: Design
    graph_checkpoint_attempts: int | None = Field(default=None, gt=0)


class RsiRoundArguments(_RoundCommitments):
    round_id: Key = Field(description='A new round ID using 1–80 letters, digits, underscores or hyphens.')
    intervention: RsiInterventionArguments
    judge_calls: int = Field(gt=0, description='The semantic judge allowance for each architecture.')


class RoundPlan(_RoundCommitments):
    baseline: Design | None = Field(default=None, exclude_if=lambda value: value is None)
    treatment: Design | None = Field(default=None, exclude_if=lambda value: value is None)
    intervention: Intervention | None = Field(default=None, exclude_if=lambda value: value is None)
    graph_checkpoint_attempts: int | None = Field(default=None, gt=0)

    @model_validator(mode='after')
    def distinct(self):
        if len({cohort.name for cohort in self.cohorts}) != len(self.cohorts):
            raise ValueError('Use unique cohort names')
        if self.intervention is None:
            if self.baseline is None or self.treatment is None or self.baseline == self.treatment:
                raise ValueError('Use distinct registered designs')
        elif self.baseline is not None or self.treatment is not None:
            raise ValueError('An RSI intervention selects its own architecture, not registered designs')
        return self


class Slot(RoundRef):
    slot: Key


class Commission(Slot):
    cohort: Key
    brief: Text
    objective: Literal['relationship_coverage', 'negative_control'] = 'relationship_coverage'
    extended_resources: bool = False
    resource_rationale: str = ''

    @model_validator(mode='after')
    def justify_headroom(self):
        if self.extended_resources and not self.resource_rationale.strip():
            raise ValueError('Explain why the extended Case resource envelope is justified')
        return self


class Eligibility(Slot):
    eligible: bool
    rationale: Text
    evidence: tuple[Citation, ...] = Field(default=(), max_length=8)


class _DocumentRequest(Contract):
    path: Text
    line: int = Field(default=1, ge=1)


class InspectDocument(_DocumentRequest):
    candidate: Commit | None = Field(default=None, exclude_if=lambda value: value is None)


class RsiInspectDocument(_DocumentRequest):
    candidate: ArchitectureReference = Field(default='baseline',
        description='Architecture to inspect. Use baseline (the default), incumbent, or an advertised candidate identifier.')


class NotebookRef(Contract):
    turn: int = Field(ge=0)


class ResearchObservation(Contract):
    finding: Text
    turns: tuple[int, ...] = Field(min_length=1, max_length=6)


class ResearchNote(Contract):
    topic: Literal['shortlist', 'tool_limitation', 'exploratory_finding', 'checkpoint_decision']
    decision: Text
    grounding: tuple[Text, ...] = ()
    preferred_design: str = ''
    achievable_design: str = ''
    claim_limit: str = ''
    suggested_improvement: str = ''
    shortlist: tuple[PrioritizedHypothesis, ...] = ()
    observations: tuple[ResearchObservation, ...] = ()
    remaining_gaps: tuple[Text, ...] = ()
    next_action: str = ''


class CloseRound(RoundRef):
    rationale: Text


class Finish(Contract):
    reason: Literal['objective_achieved', 'no_useful_action']
    interpretation: Text
