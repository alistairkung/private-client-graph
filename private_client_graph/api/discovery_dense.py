"""Bind synthetic Workspace review to the durable Dense job and current online grant."""
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from time import time
from typing import Callable, Iterator
from uuid import NAMESPACE_URL, uuid5

from fastapi import Request
from sqlalchemy.exc import SQLAlchemyError

from private_client_graph.application.dense_analysis import DenseRunFailure
from private_client_graph.application.dense_intake import DensePilot
from private_client_graph.application.dense_intake_contracts import DenseJobStatus, DenseSnapshot, WorkspaceApproval
from private_client_graph.application.discovery.collection import CollectionReview
from private_client_graph.application.discovery.dense_folder import DenseFolder
from private_client_graph.application.discovery.google import WorkspaceReader
from private_client_graph.application.discovery.limits import Action, LimitReached, Limits, Usage
from private_client_graph.application.proposal_contracts import MatterIntakeMetadata
from private_client_graph.application.proposal_errors import ProposalFailure
from private_client_graph.models.source import Source
from private_client_graph.persistence import dense_jobs
from private_client_graph.research.digests import value_digest

from .dense_jobs import require_dense_subject
from .workspace_pilot import Connection, Pilot


class DenseWorkspace:
    def __init__(self, pilot: Pilot, folder: DenseFolder):
        if pilot.config.file_ids != frozenset(folder.drive_ids):
            raise ValueError('Synthetic Dense folder must match the Workspace file allowlist')
        self.pilot = pilot
        self.folder = folder
        self.commitment = value_digest([pilot.config.scope.folder, [
            doc.model_dump(mode='json') for doc in folder.documents]])

    def approve(self, request: Request, preview: str, metadata: MatterIntakeMetadata, dense: DensePilot,
                active_review: Callable[[], CollectionReview]) -> DenseJobStatus:
        subject = require_dense_subject(request, dense)
        request_id = uuid5(NAMESPACE_URL, 'pcg:synthetic-drive-dense-v1:' + preview)
        metadata_digest = value_digest(metadata.model_dump(mode='json'))

        def handoff(sources: list[Source]) -> DenseJobStatus:
            entry = self.pilot.connected(request)
            self._verify_collection(entry)
            with self.pilot.lock:
                if self.pilot.connected(request) is not entry:
                    raise _acquisition_failure('workspace_approval_unavailable')
                require_dense_subject(request, dense)
                active_review()
                approval = WorkspaceApproval(
                    collection_digest=self.commitment, grant_digest=_grant_digest(entry),
                    metadata_digest=metadata_digest, expires_at=datetime.fromtimestamp(entry.deadline, UTC),
                )
                return dense_jobs.enqueue(subject, request_id, DenseSnapshot(metadata=metadata, sources=sources),
                                          workspace_approval=approval)

        try:
            prior = dense_jobs.workspace_replay(subject, request_id, metadata_digest)
            if prior is not None:
                return prior
            try:
                return active_review().approve_with(preview, handoff)
            except ProposalFailure as exc:
                if exc.error.code == 'preview_required':
                    prior = dense_jobs.workspace_replay(subject, request_id, metadata_digest)
                    if prior is not None:
                        return prior
                raise
        except SQLAlchemyError:
            raise ProposalFailure('dense_jobs_unavailable', 'The Dense job could not be checked.',
                                  status_code=503, retryable=True) from None
        except DenseRunFailure as exc:
            raise _acquisition_failure(exc.code) from None

    @contextmanager
    def authorize(self, approval: WorkspaceApproval) -> Iterator[None]:
        """Revalidate Drive access, then serialize reservation/publication with local disconnect."""
        with self.pilot.lock:
            entry = self._require_grant(approval)
        self._verify_collection(entry)
        with self.pilot.lock:
            self._require_grant(approval)
            yield

    def _require_grant(self, approval: WorkspaceApproval) -> Connection:
        if (approval.policy != 'synthetic_drive_dense_v2' or approval.collection_digest != self.commitment
                or approval.expires_at.timestamp() <= time()):
            raise DenseRunFailure('workspace_approval_unavailable')
        for key, entry in self.pilot.entries.items():
            if (entry.http is not None and entry.deadline > time() and self.pilot.logins.get(key, 0) > time()
                    and _grant_digest(entry) == approval.grant_digest):
                return entry
        raise DenseRunFailure('workspace_approval_unavailable')

    def _verify_collection(self, entry: Connection) -> None:
        if entry.http is None:
            raise DenseRunFailure('workspace_approval_unavailable')
        reader = WorkspaceReader(entry.http, self.pilot.config.scope,
                                 file_ids=frozenset(self.folder.drive_ids), binary_revisions=True)
        try:
            self.folder.list_files(reader, Action(Limits(action_requests=20, action_bytes=128 * 1024), Usage()))
        except ProposalFailure:
            raise DenseRunFailure('workspace_approval_unavailable') from None
        except (KeyError, TypeError, ValueError, LimitReached, RuntimeError):
            raise DenseRunFailure('workspace_collection_unverified') from None


def _grant_digest(entry: Connection) -> str:
    return sha256(entry.generation.encode()).hexdigest()


def _acquisition_failure(code: str) -> ProposalFailure:
    return ProposalFailure(code, 'The approved Workspace collection could not be verified. Review the Sources again.',
                           status_code=409)
