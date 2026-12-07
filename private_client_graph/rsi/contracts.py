"""Commitments and receipts across the trusted candidate boundaries."""
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, field_validator, model_validator

Commit = Annotated[str, StringConstraints(pattern=r'^[a-f0-9]{40}$')]
Digest = Annotated[str, StringConstraints(pattern=r'^[a-f0-9]{64}$')]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16_384)]


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')



RfiText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]


class CodeObservation(Contract):
    path: Annotated[str, Field(min_length=1, max_length=256)]
    line: int = Field(ge=1, le=100_000)
    observation: RfiText


class ImplementationRfi(Contract):
    constraint: RfiText
    evidence: tuple[CodeObservation, ...] = Field(min_length=1, max_length=4)
    why_clarification_is_needed: RfiText
    alternatives: tuple[RfiText, ...] = Field(default=(), max_length=3)
    can_continue: bool


FindingText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ArchitectureObservation(CodeObservation):
    observation: FindingText


class ArchitectureFinding(Contract):
    """Advisory worker communication bounded by the existing coding transport."""

    constraint: FindingText
    evidence: tuple[ArchitectureObservation, ...] = Field(min_length=1)
    why_clarification_is_needed: FindingText
    alternatives: tuple[FindingText, ...] = ()
    can_continue: StrictBool


class RfiDecision(Contract):
    disposition: Literal['clarify', 'investigate', 'revise', 'abandon']
    response: RfiText
    rationale: RfiText

    @property
    def resumes_implementation(self) -> bool:
        return self.disposition in ('clarify', 'investigate')

    def coding_message(self) -> str:
        followup = ('Report the requested observations in another RFI so research can resolve the question.'
                    if self.disposition == 'investigate' else
                    'If further information is needed, submit another RFI with the new observations.')
        return (f'Research decision ({self.disposition}): {self.response}\n'
                f'The frozen implementation objective, acceptance and scientific scope remain in force. {followup}')


NATIVE_CODING_SECONDS = 45 * 60
EXPANDED_CODING_SECONDS = 200 * 60
EXPANDED_CODING_CALLS = 600
EXPANDED_CODING_INPUT = 192_000
EXPANDED_CODING_OUTPUT = 12_288
EXPANDED_OPENCODE_INPUT = 32_768
FRONTIER_OPENCODE_INPUT = 48_000
EXPANDED_OPENCODE_RESERVE = 6_144
LEGACY_CODING_SECONDS = 600


class CodingResources(Contract):
    seconds: int = Field(default=120, ge=1, le=EXPANDED_CODING_SECONDS)
    substituted_calls: int = Field(default=12, ge=0, le=64)
    paid_calls: Literal[0] = 0
    max_usd: Literal[0] = 0


class Resources(CodingResources):
    seconds: int = Field(default=120, ge=1, le=LEGACY_CODING_SECONDS)


# The opt-in profile reuses the context and compaction settings verified by the live pilot.
CodingProfile = Literal['compacting-v1', 'progress-v1', 'progress-v2', 'native-v1']
CodingHarness = Literal['opencode', 'deep-agents']
ResearchMode = Literal['architecture-optimization-v1', 'architecture-discovery-v1']
DISCOVERY_CODING_GUIDANCE = (
    'Use README.md and the sealed product, domain and Evaluation briefing in docs/research-brief.md, '
    'docs/domain.md and docs/evaluation.md. Build an effective agentic AI application within the committed '
    'intervention and the public application contract. The application can use DeepSeek Flash through its injected '
    'model client, independently of the model used for coding. Read README.md for the authorized interface. '
    'Choose model workflows and deterministic components appropriate to the task and verify their behaviour. '
    'Develop and verify a plan proportionate to the work. Use an RFI when an architectural finding requires a decision.'
)
FRONTIER_CODING_MODEL = 'anthropic/claude-opus-5.5'
CODING_CONTEXT = 24_576
CODING_CONTEXT_INPUT = 14_336
CODING_COMPACTION_RESERVE = 3_072
CODING_RELAY_INPUT = 96_000
CODING_OUTPUT = 8_192
CODING_CALLS = 24
NATIVE_CODING_CALLS = 150
OWNER_LIMITED_PROFILES = ('progress-v2', 'native-v1')


class ImplementationRequest(Contract):
    parent: Commit
    intervention: Text
    acceptance: tuple[Text, ...] = Field(min_length=1, max_length=12)
    allowed_paths: tuple[str, ...] = Field(default=(), max_length=32, exclude_if=lambda paths: not paths)
    edit_scope: Literal['retry_pilot', 'sourced_prompt_append'] | None = Field(default=None, exclude_if=lambda scope: scope is None)
    application_test_edits: bool = Field(default=False, exclude_if=lambda enabled: not enabled)
    harness: CodingHarness = 'opencode'
    model: str = Field(default='fixture/deepseek-v4-pro', pattern=r'^(fixture/[a-z0-9.-]{1,60}|rsi/deepseek-v4-pro|rsi/anthropic/claude-opus-5[.]5)$')
    resources: CodingResources
    continuation: Text | None = None
    recovery_feedback: Text | None = Field(default=None, exclude_if=lambda value: value is None)
    coding_profile: CodingProfile | None = Field(default=None, exclude_if=lambda value: value is None)
    research_feedback: bool = Field(default=False, exclude_if=lambda value: not value)
    research_mode: ResearchMode | None = Field(default=None, exclude_if=lambda value: value is None)
    expanded_context: bool = Field(default=False, exclude_if=lambda value: not value)
    investigation: bool = Field(default=False, exclude_if=lambda value: not value)
    investigation_question: RfiText | None = Field(default=None, exclude_if=lambda value: value is None)
    coding_request_limit: int | None = Field(default=None, ge=1, le=EXPANDED_CODING_CALLS, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def one_edit_scope(self):
        if (self.coding_profile in OWNER_LIMITED_PROFILES) != (self.coding_request_limit is not None):
            raise ValueError('The coding profile and its owner-bound request limit must be supplied together')
        if self.coding_profile == 'progress-v2' and not 4 <= (self.coding_request_limit or 0) <= CODING_CALLS:
            raise ValueError('Progress v2 requires between four and 24 requests')
        if self.coding_profile != 'native-v1' and self.resources.seconds > LEGACY_CODING_SECONDS:
            raise ValueError('Only native-v1 admits longer coding windows')
        if self.harness == 'deep-agents' and (self.coding_profile != 'native-v1' or self.continuation):
            raise ValueError('Deep Agents requires one session with the native-v1 accounting envelope')
        if self.research_mode == 'architecture-discovery-v1' and not self.expanded_context:
            raise ValueError('Discovery coding requires the native collaborative context')
        if self.research_feedback and self.coding_profile != 'native-v1':
            raise ValueError('Research feedback requires native-v1 coding')
        if self.expanded_context and not self.research_feedback:
            raise ValueError('The expanded coding envelope requires a fresh RFI campaign')
        if not self.expanded_context and ((self.coding_request_limit or 0) > NATIVE_CODING_CALLS
                                          or self.resources.seconds > NATIVE_CODING_SECONDS):
            raise ValueError('These coding allowances require the expanded profile')
        if self.model == f'rsi/{FRONTIER_CODING_MODEL}' and (
                self.harness != 'opencode' or self.coding_profile != 'native-v1' or not self.expanded_context
                or self.investigation or self.continuation or self.resources.substituted_calls):
            raise ValueError('Opus coding requires an expanded OpenCode native-v1 treatment')
        if self.investigation != (self.investigation_question is not None):
            raise ValueError('An architecture investigation requires a scoped question')
        if self.investigation and (not self.expanded_context or self.edit_scope or self.allowed_paths):
            raise ValueError('Architecture investigation requires the expanded read-only profile')
        if self.edit_scope and self.allowed_paths:
            raise ValueError('Choose either the intervention edit scope or exact allowed paths')
        if self.application_test_edits and (self.coding_profile != 'native-v1' or self.edit_scope
                                            or self.allowed_paths or self.investigation):
            raise ValueError('Application test edits require ordinary native-v1 implementation')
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
                      'timed_out', 'infrastructure_failed', 'specification_unresolved', 'findings_reported']


class ImplementationResult(Contract):
    parent: Commit
    candidate: Commit
    attempt: str
    disposition: Disposition
    summary: str
    blocker: Text | None = Field(default=None, exclude_if=lambda value: value is None)
    rfi: ImplementationRfi | None = Field(default=None, exclude_if=lambda value: value is None)
    architecture_finding: ArchitectureFinding | None = Field(default=None, exclude_if=lambda value: value is None)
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
