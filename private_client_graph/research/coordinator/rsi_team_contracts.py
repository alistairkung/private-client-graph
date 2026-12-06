"""Typed, advisory handoffs for one specialized RSI decision checkpoint."""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from private_client_graph.research.benchmark_v5.contracts import Contract, Key

from private_client_graph.rsi.contracts import RfiText

from .contracts import RsiRoundArguments


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError('Provide a substantive statement')
    return value


TeamPhase = Literal['direction', 'analysis', 'design', 'selection']
Statement = Annotated[str, Field(min_length=1, max_length=1600), AfterValidator(_nonblank)]
Evidence = Annotated[tuple[Key, ...], Field(min_length=1, max_length=6)]


class ResearchDirection(Contract):
    analysis_objective: Statement
    design_objective: Statement


class EvidenceRead(Contract):
    evidence: Key
    decision_relevance: Statement


class ResearchFact(Contract):
    observation: Statement
    evidence: Evidence


class ResearchMechanism(Contract):
    possible_explanation: Statement
    rival: Statement
    evidence: Evidence
    attribution_limit: Statement


class AnalysisHandoff(Contract):
    disposition: Literal['usable', 'insufficient_evidence']
    facts: tuple[ResearchFact, ...] = Field(max_length=5)
    recurring_patterns: tuple[ResearchFact, ...] = Field(max_length=3)
    mechanisms: tuple[ResearchMechanism, ...] = Field(max_length=3)
    limitations: Statement
    open_questions: tuple[Statement, ...] = Field(max_length=4)

    @model_validator(mode='after')
    def observed_basis(self):
        if self.disposition == 'usable' and not (self.facts and self.mechanisms):
            raise ValueError('A usable analysis needs measured facts and a plausible mechanism with a rival')
        return self


class _Proposal(Contract):
    proposal_id: Key
    evidence: Evidence
    scientific_value: Statement
    uncertainty: Statement
    implementation_and_evaluation_requirements: Statement


class RetainedProposal(_Proposal):
    kind: Literal['retained']
    round_id: Key


class ImplementationMilestone(Contract):
    objective: Statement
    components_and_dependencies: Statement
    completion_and_verification: Statement


class NewProposal(_Proposal):
    kind: Literal['new']
    round: RsiRoundArguments
    inconclusive_if: Statement
    operational_guardrails: Statement
    architectural_decisions: tuple[Statement, ...] = Field(default=(), max_length=5, exclude_if=lambda value: not value)
    milestones: tuple[ImplementationMilestone, ...] = Field(default=(), max_length=5, exclude_if=lambda value: not value)


Proposal = RetainedProposal | NewProposal


class DesignHandoff(Contract):
    proposals: tuple[Proposal, ...] = Field(max_length=2)
    interpretation: Statement
    unresolved_questions: tuple[Statement, ...] = Field(max_length=4)


class ProposalCorrection(DesignHandoff):
    proposals: tuple[Proposal, ...] = Field(max_length=1)
    mechanism_revision_reason: Statement | None = Field(
        default=None, description='Explain the scientific necessity of changing the selected mechanism or implementation specification.',
    )


class TeamRevision(Contract):
    role: Literal['analyst', 'designer']
    question: Statement
    evidence: Evidence


class ArchitectureInquiry(Contract):
    proposal_id: Key
    question: RfiText


class CoordinatorDecision(Contract):
    decision: Literal['select', 'decline']
    proposal_id: Key | None = None
    interpretation: Statement
    rationale: Statement
    alternatives_considered: Statement
    evidence: Evidence

    @model_validator(mode='after')
    def selection(self):
        if (self.decision == 'select') != (self.proposal_id is not None):
            raise ValueError('Select exactly one advisory proposal or give a justified decline without a proposal ID')
        return self
