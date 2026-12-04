"""PostgreSQL admission, ownership and publication fences for Dense intake."""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Column, DateTime, MetaData, Table, Text, Uuid, func, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection, RowMapping

from private_client_graph.canonical_state import validate_canonical_state
from private_client_graph.application.dense_intake_contracts import (
    AttemptStage, ClaimedDenseJob, DenseJobStatus, DenseSnapshot, DenseStage, WorkspaceApproval,
)
from private_client_graph.application.proposal_errors import ProposalFailure
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.research.digests import value_digest

from .database import database_engine
from .matter_proposals import reference_claims, save_proposal_state

JOB_SECONDS = 240
QUEUE_SECONDS = 600
_QUEUE_LOCK = 591804115
_WORKER_LOCK = 591804116
_METADATA = MetaData()
_JOBS = Table(
    'dense_intake_jobs', _METADATA,
    Column('id', Uuid, primary_key=True), Column('subject', Text), Column('request_id', Uuid),
    Column('canonical_reference', Text), Column('snapshot_digest', Text), Column('snapshot', JSONB(none_as_null=True)),
    Column('status', Text), Column('stage', Text), Column('failure', Text),
    Column('created_at', DateTime(timezone=True)), Column('deadline', DateTime(timezone=True)),
    Column('cancel_requested', Boolean), Column('attempts', JSONB), Column('proposal_id', Uuid),
    Column('workspace_approval', JSONB(none_as_null=True)),
    Column('comparison_state', JSONB(none_as_null=True)),
)
_ACTIVE = _JOBS.c.status.in_(('queued', 'running'))


def enqueue(subject: str, request_id: UUID, snapshot: DenseSnapshot,
            workspace_approval: WorkspaceApproval | None = None) -> DenseJobStatus:
    payload = snapshot.model_dump(mode='json')
    approval = workspace_approval.model_dump(mode='json') if workspace_approval else None
    digest = value_digest([payload, approval]) if approval else value_digest(payload)
    reference = snapshot.metadata.external_reference.casefold()
    with database_engine().begin() as connection:
        _lock_queue(connection)
        now = _now(connection)
        _expire(connection, now)
        prior = connection.execute(select(_JOBS).where(
            _JOBS.c.subject == subject, _JOBS.c.request_id == request_id)).mappings().one_or_none()
        if prior is not None:
            if prior['snapshot_digest'] != digest:
                raise ProposalFailure('dense_request_changed', 'This intake request already has a different snapshot.',
                                      status_code=409)
            return _status(prior)
        _require_capacity(connection, subject, reference)
        created = connection.execute(_JOBS.insert().values(
            id=uuid4(), subject=subject, request_id=request_id, canonical_reference=reference,
            snapshot_digest=digest, snapshot=payload, workspace_approval=approval, status='queued', created_at=now,
            deadline=now + timedelta(seconds=QUEUE_SECONDS),
        ).returning(_JOBS)).mappings().one()
        return _status(created)


def workspace_replay(subject: str, request_id: UUID, metadata_digest: str) -> DenseJobStatus | None:
    with database_engine().connect() as connection:
        row = connection.execute(select(_JOBS).where(
            _JOBS.c.subject == subject, _JOBS.c.request_id == request_id)).mappings().one_or_none()
    if row is None:
        return None
    approval = row['workspace_approval']
    if approval is None or approval['metadata_digest'] != metadata_digest:
        raise ProposalFailure('dense_request_changed', 'This intake request already has different details.',
                              status_code=409)
    return _status(row)


def get(job_id: UUID, subject: str) -> DenseJobStatus | None:
    with database_engine().connect() as connection:
        row = connection.execute(select(_JOBS).where(
            _JOBS.c.id == job_id, _JOBS.c.subject == subject)).mappings().one_or_none()
        return _status(row) if row is not None else None


def cancel(job_id: UUID, subject: str) -> DenseJobStatus | None:
    with database_engine().begin() as connection:
        query = select(_JOBS).where(_JOBS.c.id == job_id, _JOBS.c.subject == subject).with_for_update()
        row = connection.execute(query).mappings().one_or_none()
        if row is None:
            return None
        if row['status'] == 'queued':
            return _status(_finish(connection, job_id, 'cancelled'))
        if row['status'] == 'running':
            return _status(connection.execute(_JOBS.update().where(_JOBS.c.id == job_id)
                .values(cancel_requested=True).returning(_JOBS)).mappings().one())
        return _status(row)


@contextmanager
def supervise_worker() -> Iterator[bool]:
    """Hold a PostgreSQL session lock for the lifetime of the local worker."""
    with database_engine().connect().execution_options(isolation_level='AUTOCOMMIT') as connection:
        lock = {'key': _WORKER_LOCK}
        acquired = bool(connection.scalar(text('SELECT pg_try_advisory_lock(:key)'), lock))
        try:
            if acquired:
                _recover_interrupted_job()
            yield acquired
        finally:
            if acquired:
                connection.execute(text('SELECT pg_advisory_unlock(:key)'), lock)


def _recover_interrupted_job() -> None:
    with database_engine().begin() as connection:
        _lock_queue(connection)
        row = connection.execute(select(_JOBS).where(
            _JOBS.c.status == 'running').with_for_update()).mappings().one_or_none()
        if row is not None:
            _close_running(connection, row, 'job_interrupted')


def claim() -> ClaimedDenseJob | None:
    with database_engine().begin() as connection:
        _lock_queue(connection)
        now = _now(connection)
        _expire(connection, now)
        if connection.scalar(select(_JOBS.c.id).where(_JOBS.c.status == 'running')) is not None:
            return None
        next_id = connection.scalar(select(_JOBS.c.id).where(_JOBS.c.status == 'queued')
                                    .order_by(_JOBS.c.created_at, _JOBS.c.id).limit(1).with_for_update())
        if next_id is None:
            return None
        row = connection.execute(_JOBS.update().where(_JOBS.c.id == next_id).values(
            status='running', stage='preflight', deadline=now + timedelta(seconds=JOB_SECONDS),
        ).returning(_JOBS)).mappings().one()
        return ClaimedDenseJob.model_validate(row)


def advance(job_id: UUID, stage: DenseStage) -> bool:
    with database_engine().begin() as connection:
        if _running(connection, job_id) is None:
            return False
        connection.execute(_JOBS.update().where(_JOBS.c.id == job_id).values(stage=stage))
        return True


def can_continue(job_id: UUID) -> bool:
    with database_engine().connect() as connection:
        return connection.scalar(select(_JOBS.c.id).where(
            _JOBS.c.id == job_id, _JOBS.c.status == 'running', _JOBS.c.cancel_requested.is_(False),
            _JOBS.c.deadline > func.clock_timestamp(),
        )) is not None


def reserve(job_id: UUID, stage: AttemptStage, request_digest: str) -> bool:
    with database_engine().begin() as connection:
        row = _running(connection, job_id)
        if row is None:
            return False
        attempts = dict(row['attempts'])
        if stage in attempts:
            return False
        attempts[stage] = {'request_digest': request_digest, 'outcome': 'started'}
        connection.execute(_JOBS.update().where(_JOBS.c.id == job_id).values(attempts=attempts))
        return True


def settle(job_id: UUID, stage: AttemptStage, outcome: Literal['completed', 'failed', 'uncertain']) -> None:
    with database_engine().begin() as connection:
        row = connection.execute(select(_JOBS).where(_JOBS.c.id == job_id).with_for_update()).mappings().one()
        attempts = dict(row['attempts'])
        if attempts[stage]['outcome'] == 'started':
            attempts[stage]['outcome'] = outcome
            connection.execute(_JOBS.update().where(_JOBS.c.id == job_id).values(attempts=attempts))


def terminate(job_id: UUID, failure: str) -> None:
    with database_engine().begin() as connection:
        row = connection.execute(select(_JOBS).where(
            _JOBS.c.id == job_id, _JOBS.c.status == 'running').with_for_update()).mappings().one_or_none()
        if row is not None:
            _close_running(connection, row, failure)


def publish(job_id: UUID, state: CanonicalState) -> bool:
    with database_engine().begin() as connection:
        row = _running(connection, job_id)
        if row is None:
            return False
        snapshot = DenseSnapshot.model_validate(row['snapshot'])
        if snapshot.sources != state.sources:
            raise ValueError('Canonical Sources differ from the admitted snapshot')
        proposal_id = None
        comparison_state = None
        if snapshot.comparison:
            validate_canonical_state(state)
            comparison_state = state.model_dump(mode='json')
        else:
            proposal_id = save_proposal_state(snapshot.metadata, state, connection=connection).id
        if row['deadline'] <= _now(connection):
            raise ProposalDeadlineReached
        _finish(connection, job_id, 'succeeded', comparison_state=comparison_state, proposal_id=proposal_id)
        return True


def comparison_result(job_id: UUID, subject: str) -> CanonicalState | None:
    with database_engine().connect() as connection:
        result = connection.scalar(select(_JOBS.c.comparison_state).where(
            _JOBS.c.id == job_id, _JOBS.c.subject == subject, _JOBS.c.status == 'succeeded'))
    return CanonicalState.model_validate(result) if result is not None else None


class ProposalDeadlineReached(Exception):
    pass


def _require_capacity(connection: Connection, subject: str, reference: str) -> None:
    claimed = connection.scalar(select(reference_claims.c.resource_id).where(
        reference_claims.c.canonical_reference == reference))
    active_reference = connection.scalar(select(_JOBS.c.id).where(_ACTIVE, _JOBS.c.canonical_reference == reference))
    if claimed is not None or active_reference is not None:
        raise ProposalFailure('duplicate_reference', 'This Matter reference is already in use.', status_code=409)
    active_subject = connection.scalar(select(_JOBS.c.id).where(_ACTIVE, _JOBS.c.subject == subject))
    if active_subject is not None:
        raise ProposalFailure('dense_job_pending', 'You already have a Dense analysis in progress.',
                              status_code=409, retryable=True)
    queued = connection.scalar(select(func.count()).select_from(_JOBS).where(_JOBS.c.status == 'queued'))
    if queued is not None and queued >= 2:
        raise ProposalFailure('dense_queue_full', 'Dense analysis is busy. Try again after a job completes.',
                              status_code=429, retryable=True)


def _lock_queue(connection: Connection) -> None:
    connection.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': _QUEUE_LOCK})


def _now(connection: Connection) -> datetime:
    return cast(datetime, connection.execute(select(func.clock_timestamp())).scalar_one())


def _running(connection: Connection, job_id: UUID) -> RowMapping | None:
    return connection.execute(select(_JOBS).where(
        _JOBS.c.id == job_id, _JOBS.c.status == 'running', _JOBS.c.cancel_requested.is_(False),
        _JOBS.c.deadline > func.clock_timestamp(),
    ).with_for_update()).mappings().one_or_none()


def _expire(connection: Connection, now: datetime) -> None:
    for row in connection.execute(select(_JOBS).where(_ACTIVE, _JOBS.c.deadline <= now).with_for_update()).mappings():
        if row['status'] == 'queued':
            _finish(connection, row['id'], 'expired', failure='queue_deadline')
        else:
            _close_running(connection, row, 'job_interrupted')


def _close_running(connection: Connection, row: RowMapping, failure: str) -> None:
    if any(attempt['outcome'] in ('started', 'uncertain') for attempt in row['attempts'].values()):
        _finish(connection, row['id'], 'uncertain', failure='provider_outcome_unknown')
    elif row['cancel_requested']:
        _finish(connection, row['id'], 'cancelled')
    else:
        _finish(connection, row['id'], 'failed', failure=failure)


def _finish(connection: Connection, job_id: UUID, status: str, *, failure: str | None = None,
            proposal_id: UUID | None = None, comparison_state: dict | None = None) -> RowMapping:
    return connection.execute(_JOBS.update().where(_JOBS.c.id == job_id).values(
        status=status, snapshot=None, failure=failure, proposal_id=proposal_id, comparison_state=comparison_state,
    ).returning(_JOBS)).mappings().one()


def _status(row: RowMapping) -> DenseJobStatus:
    return DenseJobStatus.model_validate(dict(row, workspace=row['workspace_approval'] is not None))
