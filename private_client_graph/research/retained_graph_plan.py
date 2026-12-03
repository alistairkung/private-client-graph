"""Frozen records for recorded retained-graph execution."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .agent_designs import AgentDesignCommitment, HYBRID_RECONCILIATION
from .inputs import ResearchInput
from .plan import ExperimentPlan


class GraphStep(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    id: str
    kind: Literal['model', 'tool']
    rule: str
    predecessors: tuple[str, ...] = ()
    request_digest: str | None = None

    @model_validator(mode='after')
    def require_derivation(self) -> 'GraphStep':
        if (self.request_digest is not None) != (self.kind == 'model' and not self.predecessors):
            raise ValueError('Initial model steps require an exact request commitment')
        return self


class GraphConditionPlan(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    id: str
    projection_digest: str
    steps: tuple[GraphStep, ...]

    @model_validator(mode='after')
    def require_predecessors(self) -> 'GraphConditionPlan':
        seen: set[str] = set()
        for step in self.steps:
            if (step.id in seen or not seen.issuperset(step.predecessors)
                    or len(set(step.predecessors)) != len(step.predecessors)):
                raise ValueError('Graph step predecessors must be distinct earlier steps in this Condition')
            seen.add(step.id)
        return self


class RetainedGraphPlan(ExperimentPlan):
    plan_version: Literal[5] = 5
    kind: Literal['demonstration'] = 'demonstration'
    inputs: list[ResearchInput] = Field(default_factory=list, max_length=0)
    repetitions: Literal[1] = 1
    fresh_extractions: Literal[0] = 0
    max_calls: int = Field(ge=0)
    parent_run_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    parent_manifest_digest: str
    parent_design: str = Field(default=HYBRID_RECONCILIATION, exclude_if=lambda value: value == HYBRID_RECONCILIATION)
    projection_version: Literal[1] = 1
    capability: str
    capability_version: Literal[1] = 1
    design_contract: AgentDesignCommitment
    conditions: tuple[GraphConditionPlan, ...]

    @model_validator(mode='after')
    def require_finite_plan(self) -> 'RetainedGraphPlan':
        if not self.conditions or len({row.id for row in self.conditions}) != len(self.conditions):
            raise ValueError('A retained-graph Run needs distinct Conditions in roster order')
        if self.max_calls != self.maximum_attempts:
            raise ValueError('Retained-graph attempt ceiling differs from its frozen model slots')
        return self

    @property
    def maximum_attempts(self) -> int:
        return sum(step.kind == 'model' for row in self.conditions for step in row.steps)


class GraphOutcome(BaseModel):
    model_config = ConfigDict(extra='forbid')

    projection_digest: str
    operation_digests: dict[str, str]
    unused_model_steps: tuple[str, ...]
    terminal_action: Literal['publish', 'terminate']
    terminal_digest: str
