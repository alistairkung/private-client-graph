"""Launch a localhost Dense worker that can only return known synthetic fixtures."""
import asyncio
from contextlib import asynccontextmanager
import logging
from multiprocessing import get_context
from multiprocessing.synchronize import Event
import os

from fastapi import FastAPI
from sqlalchemy.exc import SQLAlchemyError

from private_client_graph.api.auth import allowed_subjects
from private_client_graph.application.dense_intake import DensePilot
from private_client_graph.extraction.final_supported_relationships import relationship_key
from private_client_graph.persistence.dense_jobs import supervise_worker
from private_client_graph.research.dense_encoder import trusted_encoder
from private_client_graph.research.provider import ModelRequest, ModelResponse

from .model import extract_source_fixtures

_LOGGER = logging.getLogger(__name__)


def local_pilot() -> DensePilot:
    return DensePilot(_local_subjects, _fixture_provider, trusted_encoder)


def _local_subjects() -> set[str]:
    if os.getenv('PCG_LOCAL_DENSE') != '1':
        return set()
    configured = {value.strip() for value in os.getenv('PCG_LOCAL_DENSE_SUBJECTS', '').split(',')}
    try:
        return configured & allowed_subjects()
    except ValueError:
        return set()


def _fixture_provider(request: ModelRequest, *, max_output_tokens: int) -> ModelResponse:
    if max_output_tokens != 8192:
        raise ValueError('Unexpected fixture output ceiling')
    if request.stage in ('graph_worker', 'evidence_worker'):
        assert request.sources is not None
        candidates = extract_source_fixtures(request.sources).model_dump(mode='json')['relationships']
        return ModelResponse(payload={'relationships': candidates, 'findings': []})
    packet = request.retrieved_reconciliation
    if request.stage != 'reconciliation' or packet is None:
        raise ValueError('Unexpected provider-free request')
    by_relationship: dict[tuple[str, str, str], dict] = {}
    for item in packet.workers['graph_worker'].candidates:
        candidate = item.candidate
        if item.evidence_reference is None:
            raise ValueError('Fixture candidate has no verified Evidence')
        key = relationship_key(candidate.source_name, candidate.relationship_type, candidate.target_name)
        relationship = by_relationship.setdefault(key, {
            'relationship': dict(zip(('source_name', 'relationship_type', 'target_name'), key, strict=True)),
            'anchor': item.reference, 'evidence_refs': [], 'rationale': 'Known synthetic fixture quotation.',
        })
        if item.evidence_reference not in relationship['evidence_refs']:
            relationship['evidence_refs'].append(item.evidence_reference)
    return ModelResponse(payload={'relationships': list(by_relationship.values())})


def _run_worker(stop: Event) -> None:
    pilot = local_pilot()
    try:
        with supervise_worker() as acquired:
            if not acquired:
                return
            while not stop.is_set():
                if not pilot.run_next():
                    stop.wait(0.5)
    except SQLAlchemyError:
        _LOGGER.error('Local Dense worker could not use the job store')


@asynccontextmanager
async def dense_worker_lifespan(_app: FastAPI):
    context = get_context('spawn')
    stop = context.Event()
    async def supervise() -> None:
        while not stop.is_set():
            worker = context.Process(target=_run_worker, args=(stop,), daemon=True)
            worker.start()
            try:
                while worker.is_alive() and not stop.is_set():
                    await asyncio.sleep(0.5)
            finally:
                await asyncio.to_thread(_reap, worker)
            if not stop.is_set():
                await asyncio.sleep(1)

    supervisor = asyncio.create_task(supervise())
    try:
        yield
    finally:
        stop.set()
        await supervisor


def _reap(worker) -> None:
    worker.join(2)
    if worker.is_alive():
        worker.terminate()
        worker.join(2)
    if worker.is_alive():
        worker.kill()
        worker.join()
    worker.close()
