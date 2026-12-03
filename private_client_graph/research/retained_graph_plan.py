"""Frozen operations and Workbench admission for retained-graph execution."""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .agent_designs import AgentDesignCommitment, HYBRID_RECONCILIATION
from .evidence_stage import AGENT_INPUT_LIMIT, EvidenceStage
from .inputs import ResearchInput
from .plan import ExperimentPlan

HybridPhase = Literal['canary', 'remainder']
HYBRID_CANARY: tuple[Literal['A0'], Literal['B0'], Literal['C0'], Literal['D0']] = ('A0', 'B0', 'C0', 'D0')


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


class GraphModelAllowance(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    condition: str
    operation: str
    request_envelope_bytes: int = Field(gt=0)

    @property
    def attempt_id(self) -> str:
        return f'{self.condition}-{self.operation}'

    @property
    def phase(self) -> HybridPhase:
        return 'canary' if self.condition in HYBRID_CANARY else 'remainder'


class HybridAdmission(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    parent_path: str
    proposal_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    revision: str = Field(pattern=r'^[a-f0-9]{40}$')
    canary_task_cap: int = Field(gt=0, le=10_000)
    remainder_task_cap: int = Field(gt=0, le=10_000)
    canary: tuple[Literal['A0'], Literal['B0'], Literal['C0'], Literal['D0']] = HYBRID_CANARY
    provider_context_tokens: Literal[1048576] = AGENT_INPUT_LIMIT
    output_tokens: int = Field(gt=0, le=AGENT_INPUT_LIMIT)
    slots: tuple[GraphModelAllowance, ...]

    def task_cap(self, phase: HybridPhase) -> int:
        return self.canary_task_cap if phase == 'canary' else self.remainder_task_cap


class RetainedGraphPlan(ExperimentPlan):
    plan_version: Literal[5] = 5
    kind: Literal['demonstration', 'live_experiment'] = 'demonstration'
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
    evidence_stage: EvidenceStage | None = Field(default=None, exclude_if=lambda value: value is None)
    admission: HybridAdmission | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def require_finite_plan(self) -> 'RetainedGraphPlan':
        if not self.conditions or len({row.id for row in self.conditions}) != len(self.conditions):
            raise ValueError('A retained-graph Run needs distinct Conditions in roster order')
        if self.max_calls != self.maximum_attempts:
            raise ValueError('Retained-graph attempt ceiling differs from its frozen model slots')
        if (self.kind == 'live_experiment') != (self.admission is not None):
            raise ValueError('Workbench execution requires a frozen Hybrid admission contract')
        if self.evidence_stage is not None and (
                self.admission is None or not self.evidence_stage.derivation_version
                or self.pricing != self.evidence_stage.agent_peak_pricing):
            raise ValueError('Retained graph evaluation requires a frozen combined live allowance')
        if self.admission is not None:
            expected = [(row.id, step.id) for row in self.conditions for step in row.steps if step.kind == 'model']
            if (self.parent_design != HYBRID_RECONCILIATION or self.pricing is None
                    or self.pricing.currency != 'USD' or self.reviewed_commit != self.admission.revision
                    or self.admission.canary_task_cap > self.admission.remainder_task_cap
                    or [(slot.condition, slot.operation) for slot in self.admission.slots] != expected
                    or tuple(row.id for row in self.conditions if row.id in HYBRID_CANARY) != HYBRID_CANARY
                    or not all(row.steps for row in self.conditions if row.id in HYBRID_CANARY)):
                raise ValueError('Hybrid admission differs from the frozen graph plan')
        return self

    @property
    def maximum_attempts(self) -> int:
        return sum(step.kind == 'model' for row in self.conditions for step in row.steps)

    def phase_slots(self, phase: HybridPhase) -> tuple[GraphModelAllowance, ...]:
        assert self.admission is not None
        return tuple(slot for slot in self.admission.slots if slot.phase == phase)

    def maximum_usd(self, slots: tuple[GraphModelAllowance, ...]) -> Decimal:
        assert self.pricing is not None and self.admission is not None
        return self.pricing.maximum_context_usd(
            self.admission.provider_context_tokens, self.admission.output_tokens, len(slots))


class GraphOutcome(BaseModel):
    model_config = ConfigDict(extra='forbid')

    projection_digest: str
    operation_digests: dict[str, str]
    unused_model_steps: tuple[str, ...]
    terminal_action: Literal['publish', 'terminate']
    terminal_digest: str
