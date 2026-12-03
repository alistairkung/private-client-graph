"""Read-only provenance of the outcomes of a recovery Observation."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from private_client_graph.extraction.evidence_recovery import RecoveryFlag, RecoveryPlanningResponse, RecoveryReassessmentResponse
from private_client_graph.extraction.recovery_publication import ValidatedRecoveryAttachment
from private_client_graph.extraction.recovery_search import RecoverySearchRecord

from .provider import TokenUsage


class RecoveryAttemptAudit(BaseModel):
    model_config = ConfigDict(extra='forbid')

    attempt_id: str
    status: Literal['completed', 'provider_error', 'uncertain', 'invalid', 'envelope_exceeded']
    request_sha256: str
    receipt_sha256: str | None = None
    failure_detail: str | None = None
    usage: TokenUsage | None = None
    provider_seconds: float | None = None
    returned_model: str | None = None


class RecoveryFlagAudit(BaseModel):
    model_config = ConfigDict(extra='forbid')

    flag: RecoveryFlag
    planning: RecoveryAttemptAudit
    plan: RecoveryPlanningResponse | None = None
    search: RecoverySearchRecord | None = None
    reassessment: RecoveryAttemptAudit | None = None
    decision: RecoveryReassessmentResponse | None = None
    applied: bool = False
    diagnostic: str | None = None
    proposed_attachments: list[ValidatedRecoveryAttachment] = Field(default_factory=list)
    added_attachments: list[ValidatedRecoveryAttachment] = Field(default_factory=list)


class RecoveryAudit(BaseModel):
    model_config = ConfigDict(extra='forbid')

    parent_run_id: str
    discovery_run_id: str
    status: Literal['fully_recovered', 'partially_recovered', 'unchanged', 'fallback', 'no_flags', 'inherited_unavailable']
    flags: list[RecoveryFlagAudit] = Field(default_factory=list)
    remaining_flag_ids: list[str] = Field(default_factory=list)
    failure_detail: str | None = None
