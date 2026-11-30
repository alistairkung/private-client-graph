"""Version 2 persistent Experiment and editable Run Draft contracts."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from private_client_graph.research.agent_designs import AgentDesign, AgentDesignLabel, get_agent_design, legacy_agent_design

from .execution_contracts import Proposal
from .contracts import ExperimentDetail, HistoryItem
from .case_catalog import default_input_ids


class RunConfiguration(Proposal):
    input_ids: list[str] = Field(default_factory=default_input_ids, min_length=1, max_length=100)

    @model_validator(mode='before')
    @classmethod
    def select_agent_design(cls, data: Any) -> Any:
        if not isinstance(data, dict) or not isinstance(data.get('agent_design_id'), str):
            return data
        version = data.get('agent_design_version')
        design = get_agent_design(data['agent_design_id'], version=version, selectable_only=version is None)
        settings = design.default_settings()
        return {'temperature': settings.temperature, 'timeout_seconds': settings.timeout_seconds,
                **data, 'extractor_version': design.extractor_version, 'resolver': design.resolver,
                'input_mode': design.input_mode, 'execution_mode': design.execution_modes[0], 'model': design.model,
                'extraction_samples': 1, 'resolver_repetitions': 1}

    def benchmark_design(self) -> AgentDesign:
        if self.agent_design_id is not None:
            return get_agent_design(self.agent_design_id, version=self.agent_design_version,
                                    selectable_only=self.agent_design_version is None)
        return legacy_agent_design(self.extractor_version, self.resolver)

    @model_validator(mode='after')
    def retained_saved_inputs(self) -> 'RunConfiguration':
        if self.benchmark_v4_sha256:
            design = self.benchmark_design()
            if self.agent_design_id and bool(self.retained_run_id) != bool(design.label.reuse_extraction_from):
                raise ValueError('Agent Design requires a compatible verified extraction origin' if design.label.reuse_extraction_from
                                 else 'Agent Design requires fresh Sources')
            expected = ((design.input_mode, design.resolver) if self.agent_design_id else
                        ('saved', 'generative') if self.retained_run_id else ('fresh', 'none'))
            if ((self.input_mode, self.resolver) != expected or self.execution_mode != 'live'
                    or self.extraction_samples != 1 or self.resolver_repetitions != 1):
                raise ValueError('Benchmark v4 requires the execution settings of its Agent Design')
        if bool(self.retained_run_id) != bool(self.retained_experiment_id):
            raise ValueError('Retained input selection requires an Experiment and Run')
        if self.retained_run_id and (self.input_mode != 'saved' or self.extraction_samples != 1):
            raise ValueError('Retained outputs are fixed saved inputs')
        return self


class WorkspaceCommand(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,80}$')


class CreateExperiment(WorkspaceCommand):
    name: str = Field(min_length=1, max_length=200)
    hypothesis: str | None = Field(default=None, max_length=4000)
    description: str | None = Field(default=None, max_length=4000)

    @field_validator('name')
    @classmethod
    def require_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError('Experiment name must not be blank')
        return value.strip()


class RunDraft(BaseModel):
    revision: int = 0
    configuration: RunConfiguration = Field(default_factory=RunConfiguration)
    copied_from_run: str | None = None
    agent_design: AgentDesignLabel | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-typescript-optional': True})

    @model_validator(mode='after')
    def describe_benchmark_design(self) -> 'RunDraft':
        if self.configuration.benchmark_v4_sha256:
            self.agent_design = self.configuration.benchmark_design().label
        return self


class DraftUpdate(WorkspaceCommand):
    expected_revision: int = Field(ge=0)
    configuration: RunConfiguration


class CopyRunDraft(WorkspaceCommand):
    expected_revision: int = Field(ge=0)
    run_id: str = Field(pattern=r'^[a-f0-9]{32}$')


class FreezeRun(WorkspaceCommand):
    expected_revision: int = Field(ge=0)


class WorkspaceDetail(BaseModel):
    api_version: Literal['2'] = '2'
    id: str
    name: str
    hypothesis: str | None = None
    description: str | None = None
    created_at: str
    draft: RunDraft
    run_ids: list[str] = Field(default_factory=list)
    run_numbers: dict[str, int] = Field(default_factory=dict, json_schema_extra={'x-typescript-optional': True})
    metadata_available: bool = True
    read_only_import: bool = False


class WorkspaceHistoryItem(BaseModel):
    id: str
    name: str
    hypothesis: str | None = None
    description: str | None = None
    created_at: str | None = None
    run_ids: list[str] = Field(default_factory=list)
    metadata_available: bool = True
    integrity: Literal['verified', 'missing', 'corrupt'] = 'verified'
    reason: str | None = None
    read_only_import: bool = False


class WorkspaceHistory(BaseModel):
    api_version: Literal['2'] = '2'
    items: list[WorkspaceHistoryItem]


class LegacyHistoryRecord(BaseModel):
    id: str
    name: str
    hypothesis: str | None = None
    description: str | None = None
    metadata_available: bool = False
    history: HistoryItem
    run_mapping_available: bool = False
    reason: str = 'Legacy study bundles are not mapped to single-configuration Runs.'


class LegacyCaseLabel(BaseModel):
    case_id: str
    input_id: str
    name: str
    description: str | None = None
    fixture_name: str
    fixture_description: str | None = None
    metadata_available: bool = False


class LegacyStudyDetail(BaseModel):
    api_version: Literal['2'] = '2'
    metadata: LegacyHistoryRecord
    cases: list[LegacyCaseLabel]
    detail: ExperimentDetail


class RunAuthorization(BaseModel):
    authorized: Literal[True] = True
    invocation_id: str
    started: Literal[False] = False
