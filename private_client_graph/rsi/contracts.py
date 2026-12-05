"""Commitments and receipts across the trusted candidate boundaries."""
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Commit = Annotated[str, StringConstraints(pattern=r'^[a-f0-9]{40}$')]
Digest = Annotated[str, StringConstraints(pattern=r'^[a-f0-9]{64}$')]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16_384)]


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')


class Resources(Contract):
    seconds: int = Field(default=120, ge=1, le=600)
    substituted_calls: int = Field(default=12, ge=0, le=64)
    paid_calls: Literal[0] = 0
    max_usd: Literal[0] = 0


# The opt-in profile reuses the context and compaction settings verified by the live pilot.
CodingProfile = Literal['compacting-v1', 'progress-v1', 'progress-v2']
CODING_CONTEXT = 24_576
CODING_CONTEXT_INPUT = 14_336
CODING_COMPACTION_RESERVE = 3_072
CODING_RELAY_INPUT = 96_000
CODING_OUTPUT = 8_192
CODING_CALLS = 24


class ImplementationRequest(Contract):
    parent: Commit
    intervention: Text
    acceptance: tuple[Text, ...] = Field(min_length=1, max_length=12)
    allowed_paths: tuple[str, ...] = Field(default=(), max_length=32, exclude_if=lambda paths: not paths)
    edit_scope: Literal['retry_pilot', 'sourced_prompt_append'] | None = Field(default=None, exclude_if=lambda scope: scope is None)
    harness: Literal['opencode'] = 'opencode'
    model: str = Field(default='fixture/deepseek-v4-pro', pattern=r'^(fixture/[a-z0-9.-]{1,60}|rsi/deepseek-v4-pro)$')
    resources: Resources
    continuation: Text | None = None
    recovery_feedback: Text | None = Field(default=None, exclude_if=lambda value: value is None)
    coding_profile: CodingProfile | None = Field(default=None, exclude_if=lambda value: value is None)
    coding_request_limit: int | None = Field(default=None, ge=4, le=CODING_CALLS, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def one_edit_scope(self):
        if (self.coding_profile == 'progress-v2') != (self.coding_request_limit is not None):
            raise ValueError('Progress v2 requires the owner-bound coding request limit')
        if self.edit_scope and self.allowed_paths:
            raise ValueError('Choose either the intervention edit scope or exact allowed paths')
        return self

    @field_validator('allowed_paths')
    @classmethod
    def validate_paths(cls, paths: tuple[str, ...]) -> tuple[str, ...]:
        for path in paths:
            relative = PurePosixPath(path)
            if (path != relative.as_posix() or relative.is_absolute() or not relative.parts
                    or any(part in ('.', '..', '.git') for part in relative.parts)):
                raise ValueError('Allowed paths must be exact repository-relative file paths')
        if len(set(paths)) != len(paths):
            raise ValueError('Allowed paths must be distinct')
        return paths


ChangeStatus = Literal['added', 'modified', 'deleted']


class Change(Contract):
    path: str
    status: ChangeStatus


class ProcessResult(Contract):
    exit_code: int | None
    output: str
    timed_out: bool = False
    output_limited: bool = False


Disposition = Literal['passed', 'tests_failed', 'scope_violation', 'harness_failed',
                      'timed_out', 'infrastructure_failed']


class ImplementationResult(Contract):
    parent: Commit
    candidate: Commit
    attempt: str
    disposition: Disposition
    summary: str
    changed_files: tuple[Change, ...]
    tests: ProcessResult | None
    events: tuple[dict[str, Any], ...]
    sessions: tuple[str, ...]
    limitations: tuple[str, ...]
    substituted_calls: int
    harness_usage: tuple[dict[str, Any], ...]
    image: Digest
    paid_calls: int = Field(default=0, ge=0)
    expenditure_usd: Literal[0] | None = 0
