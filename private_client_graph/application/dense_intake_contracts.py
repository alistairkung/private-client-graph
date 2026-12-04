"""Contracts for provider-free synthetic intake and its private job status."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from private_client_graph.models.source import Source

from .proposal_contracts import MatterIntakeMetadata

DenseStatus = Literal['queued', 'running', 'succeeded', 'failed', 'uncertain', 'expired', 'cancelled']
DenseStage = Literal['preflight', 'discovery', 'retrieval', 'reconciliation', 'construction', 'publication']
AttemptStage = Literal['graph_worker', 'evidence_worker', 'reconciliation']


class WorkspaceApproval(BaseModel):
    """Commitment to the approved collection and its in-memory online grant."""

    policy: Literal['synthetic_drive_dense_v1', 'synthetic_drive_dense_v2'] = 'synthetic_drive_dense_v2'
    collection_digest: str
    grant_digest: str
    metadata_digest: str
    expires_at: datetime


class DenseSnapshot(BaseModel):
    metadata: MatterIntakeMetadata
    sources: list[Source]
    comparison: bool = Field(default=False, exclude_if=lambda value: not value)


class DenseJobStatus(BaseModel):
    id: UUID
    status: DenseStatus
    stage: DenseStage | None
    failure: str | None
    proposal_id: UUID | None
    cancel_requested: bool
    workspace: bool = False


class ClaimedDenseJob(BaseModel):
    id: UUID
    subject: str
    snapshot: DenseSnapshot
    deadline: datetime
    workspace_approval: WorkspaceApproval | None = None
