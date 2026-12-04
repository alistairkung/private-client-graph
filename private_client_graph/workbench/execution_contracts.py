"""Finite command contracts, separate from the read-only composition."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

from private_client_graph.extraction import ExtractorVersion
from private_client_graph.research.agent_designs import (
    EVIDENCE_COMPLETENESS, EVIDENCE_RECOVERY, PARALLEL_DISCOVERY, PARALLEL_DISCOVERY_ATTEMPT_LIMIT, PARALLEL_DISCOVERY_REFLECTOR,
    AgentDesignLabel, agent_design_catalogue,
)
from private_client_graph.research.evidence_stage import EvaluationMode
from private_client_graph.research.retained_graph_plan import HybridPhase


class Proposal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    input_ids: list[str] = Field(min_length=1, max_length=100)
    benchmark_v4_sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$',
        exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    evaluation_mode: EvaluationMode | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    judge_attempt_limit: int | None = Field(default=None, ge=0, le=10_000, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    judge_prompt_sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$',
        exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    agent_design_id: str | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    # Historical v3 previews and draft revisions include this field in their frozen records.
    agent_design_version: Literal[3] | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    completeness_mode: Literal['search', 'full_context'] | None = Field(default=None,
        exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    completeness_input_ids: list[str] | None = Field(default=None, min_length=1, max_length=35,
        exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    retained_experiment_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    retained_run_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    extractor_version: ExtractorVersion = Field(default='v1', exclude_if=lambda value: value == 'v1',
        json_schema_extra={'x-typescript-optional': True})
    input_mode: Literal['saved', 'fresh'] = 'saved'
    execution_mode: Literal['replay', 'recorded', 'live'] = 'replay'
    resolver: Literal['none', 'generative'] = 'none'
    extraction_samples: int = Field(default=1, ge=1, le=5)
    resolver_repetitions: int = Field(default=1, ge=1, le=3)
    invocation_cap: int = Field(default=0, ge=0, le=PARALLEL_DISCOVERY_ATTEMPT_LIMIT)
    temperature: float | None = Field(default=None, ge=0, le=2)
    timeout_seconds: float = Field(default=90, gt=0, le=300)
    task_call_cap: int = Field(default=0, ge=0, le=10000)
    model: Literal['deepseek-flash'] = 'deepseek-flash'

    @model_validator(mode='after')
    def require_v4_for_versioned_design(self) -> 'Proposal':
        evaluation_options = self.judge_attempt_limit is not None or self.judge_prompt_sha256 is not None
        if (self.evaluation_mode is not None or evaluation_options) and not self.benchmark_v4_sha256:
            raise ValueError('Evaluation options require Benchmark v4')
        if self.evaluation_mode == 'exact_only' and evaluation_options:
            raise ValueError('The exact-only diagnostic has no judge options')
        if self.agent_design_version is not None and self.agent_design_id != PARALLEL_DISCOVERY_REFLECTOR:
            raise ValueError('Experimental version selection requires the Reflector Agent Design')
        if (self.agent_design_id or self.extractor_version == 'v2') and not self.benchmark_v4_sha256:
            raise ValueError('Versioned Agent Designs require Benchmark v4')
        if ((self.completeness_mode is not None or self.completeness_input_ids is not None)
                and self.agent_design_id != EVIDENCE_COMPLETENESS):
            raise ValueError('Completeness settings require the Evidence Completeness Agent Design')
        if self.invocation_cap > 38 and self.agent_design_id not in (PARALLEL_DISCOVERY, EVIDENCE_COMPLETENESS, EVIDENCE_RECOVERY):
            raise ValueError('Invocation cap exceeds the existing limit of 38')
        return self


class InputChoice(BaseModel):
    id: str
    case_id: str
    cohort: str
    hashes: dict[str, str]


class TaskBudget(BaseModel):
    task_id: str
    label: str
    used: int
    cap: int
    remaining: int


class Capabilities(BaseModel):
    api_version: Literal['1'] = '1'
    live_enabled: bool = False
    live_reason: str = "Live execution is disabled"
    live_task: TaskBudget | None = None
    inputs: list[InputChoice]
    models: list[str] = ['deepseek-flash']
    provider: str = 'DeepSeek settings; recorded responses only'
    fresh_input_id: str = 'case_03_fixture'
    maximum_extraction_samples: int = 5
    maximum_resolver_repetitions: int = 3
    agent_designs: list[AgentDesignLabel] = Field(default_factory=agent_design_catalogue,
        json_schema_extra={'x-typescript-optional': True})


class Preview(BaseModel):
    proposal: Proposal
    agent_design: AgentDesignLabel | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    inputs: list[InputChoice]
    extraction_call_maximum: int
    resolution_call_maximum: int
    reconciliation_call_maximum: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    eligible_reconciliation_inputs: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    reflection_call_maximum: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    eligible_reflection_inputs: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    eligible_resolution_inputs: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    completeness_call_maximum: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    recovery_flag_count: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    recovery_planning_call_maximum: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    recovery_reassessment_call_maximum: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    matrix_call_maximum: int
    evidence_judge_model: str | None = Field(default=None, exclude_if=lambda value: value is None,
                                            json_schema_extra={'x-typescript-optional': True})
    evidence_call_maximum: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    total_call_maximum: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    graph_request_input_limit_bytes: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    graph_maximum_usd: str | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    judge_maximum_usd: str | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    judge_provider_context_tokens: int | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    maximum_cost_usd: float | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    agent_token_limits: tuple[int, int] | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    evidence_token_limits: tuple[int, int] | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    planned_observations: int
    invocation_cap: int
    task_paid_usage: int = 0
    task_paid_allowance: int = 0
    task_paid_remaining: int = 0
    task_id: str | None = None
    task_label: str | None = None
    cost_reason: str = 'Offline only. No paid calls authorized. Recorded responses do not measure live quality or cost.'


class FrozenPlan(BaseModel):
    id: str
    digest: str
    task_id: str
    preview: Preview
    created_at: str


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,80}$')
    plan_digest: str = Field(pattern=r'^[a-f0-9]{64}$')


class LiveApproval(Command):
    approved: Literal[True]
    task_id: str
    expected_task_usage: int = Field(ge=0)
    expected_task_cap: int = Field(ge=0)
    task_cap: int = Field(ge=1, le=10000)
    continuation: bool = False
    hybrid_phase: HybridPhase | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})
    hybrid_remainder_binding_sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$',
        exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


class RunStatus(BaseModel):
    plan: FrozenPlan
    state: Literal['frozen', 'running', 'stopping', 'stopped', 'interrupted', 'complete', 'failed']
    message: str
    completed_observations: int
    planned_observations: int
    attempts: int
    uncertain_attempts: int
    remaining_attempts: int
    result_id: str
    active_plan_id: str | None = None
    current_work: str | None = None
    task_budget: TaskBudget | None = None
