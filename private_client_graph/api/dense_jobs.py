"""Private synthetic Dense job admission and status."""
from time import time
from uuid import UUID

from fastapi import APIRouter, Request, Response
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from private_client_graph.application.dense_intake import DensePilot
from private_client_graph.application.dense_intake_contracts import DenseJobStatus
from private_client_graph.application.proposal_errors import ProposalFailure
from private_client_graph.persistence import dense_jobs

from .auth import allowed_subjects, available_auth_config
from .matter_proposals import bundle_inputs
from .proposal_upload import proposal_form

PATH = '/api/matter-proposals/dense-jobs'


def dense_job_router(pilot: DensePilot) -> APIRouter:
    router = APIRouter(prefix=PATH)

    @router.post('', status_code=202, response_model=DenseJobStatus)
    async def submit(request: Request, response: Response) -> DenseJobStatus:
        subject = require_dense_subject(request, pilot)
        try:
            request_id = UUID(request.headers.get('idempotency-key', ''))
        except ValueError:
            raise ProposalFailure('dense_request_id_required', 'Supply a valid intake request ID.') from None
        async with proposal_form(request) as form:
            if 'sources' not in form:
                raise ProposalFailure('invalid_sources', 'Dense analysis requires a synthetic PDF bundle.')
            metadata, inputs = await bundle_inputs(form)
        try:
            job = await run_in_threadpool(pilot.submit, subject, request_id, metadata, inputs)
        except SQLAlchemyError:
            raise _unavailable() from None
        response.headers['Location'] = f'{PATH}/{job.id}'
        return job

    @router.get('/{job_id}', response_model=DenseJobStatus)
    def status(job_id: UUID, request: Request) -> DenseJobStatus:
        subject = require_dense_subject(request, pilot)
        try:
            return _found(dense_jobs.get(job_id, subject))
        except SQLAlchemyError:
            raise _unavailable() from None

    @router.delete('/{job_id}', response_model=DenseJobStatus)
    def cancel(job_id: UUID, request: Request) -> DenseJobStatus:
        subject = require_dense_subject(request, pilot)
        try:
            return _found(dense_jobs.cancel(job_id, subject))
        except SQLAlchemyError:
            raise _unavailable() from None

    return router


def require_dense_subject(request: Request, pilot: DensePilot) -> str:
    if available_auth_config(request) is None:
        raise ProposalFailure('authentication_unavailable', 'Authentication is unavailable.', status_code=503)
    session = request.scope.get('session', {})
    subject = session.get('sub')
    expiry = session.get('expires')
    if not isinstance(subject, str) or not isinstance(expiry, (int, float)) or time() >= expiry:
        raise ProposalFailure('sign_in_required', 'Sign in again to access Dense analysis.', status_code=401)
    if subject not in allowed_subjects() or not pilot.eligible(subject):
        raise ProposalFailure('dense_access_denied', 'Dense analysis access is unavailable.', status_code=403)
    return subject


def _found(job: DenseJobStatus | None) -> DenseJobStatus:
    if job is None:
        raise ProposalFailure('dense_job_not_found', 'Dense analysis job not found.', status_code=404)
    return job


def _unavailable() -> ProposalFailure:
    return ProposalFailure('dense_jobs_unavailable', 'The Dense analysis job could not be checked.',
                           status_code=503, retryable=True)
