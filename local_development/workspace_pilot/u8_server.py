"""Run the U8 Workspace qualification on loopback with substituted model responses."""
import argparse
import asyncio
from collections.abc import Sequence
from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
import resource
from secrets import token_urlsafe
import sys
from threading import Event
from time import perf_counter

from fastapi import FastAPI

from local_development.https import serve_https
from private_client_graph.api.app import create_app
from private_client_graph.api.auth import allowed_subjects
from private_client_graph.application.dense_intake import DensePilot
from private_client_graph.application.discovery.dense_folder import DenseDocument, DenseFolder
from private_client_graph.persistence.dense_jobs import supervise_worker
from private_client_graph.research.dense_encoder import EncodedRows, trusted_encoder
from private_client_graph.research.provider import ModelRequest, json_request_envelope

from .seed import require
from .server import ORIGIN
from .u8_pdfs import CORPUS, COUNT, FOLDER_NAME
from .u8_replay import replay_provider
from .u8_seed import ACCOUNT, digest

DATABASE = 'postgresql:///pcg_u8_workspace'


def configure(corpus: Path, prior_pilot: Path) -> DenseFolder:
    frozen = json.loads((corpus / 'corpus.json').read_text())
    drive = json.loads((corpus / 'drive-manifest.json').read_text())
    prior = json.loads((prior_pilot / 'manifest.json').read_text())
    manifest_digest = digest(json.dumps(frozen, sort_keys=True, separators=(',', ':')))
    require(drive['corpus'] == CORPUS and drive['corpus_digest'] == manifest_digest and 'pending' not in drive
            and drive['email'] == prior['email'] == ACCOUNT and drive['subject'] == prior['sub'],
            'Incomplete or mismatched U8 Drive seed')
    require(len(frozen['documents']) == COUNT and len(drive['objects']) == COUNT + 1, 'U8 membership differs')
    folder = drive['objects']['folder']['drive_id']
    documents = []
    for row in frozen['documents']:
        seeded = drive['objects'][row['source_id']]
        require(seeded['parent'] == folder and all(seeded[key] == val for key, val in row.items()),
                'U8 Drive manifest differs from staged Sources')
        documents.append(DenseDocument.model_validate({key: seeded[key] for key in DenseDocument.model_fields}))
    settings = {
        'PCG_GOOGLE_SUB_ALLOWLIST': drive['subject'],
        'PCG_SESSION_SECRET': token_urlsafe(48),
        'PCG_TRUSTED_ORIGIN': ORIGIN,
        'PCG_SESSION_SECONDS': '1800',
        'PCG_WORKSPACE_ENABLED': 'true',
        'PCG_WORKSPACE_SUBJECT': drive['subject'],
        'PCG_WORKSPACE_MAILBOX': ACCOUNT,
        'PCG_WORKSPACE_LABEL': 'unused-u8-mail',
        'PCG_WORKSPACE_FOLDER': folder,
        'PCG_WORKSPACE_LABEL_NAME': 'Not used for U8',
        'PCG_WORKSPACE_FOLDER_NAME': FOLDER_NAME,
        'PCG_WORKSPACE_MESSAGE_IDS': 'unused-u8-mail',
        'PCG_WORKSPACE_FILE_IDS': ','.join(row.drive_id for row in documents),
    }
    for name, prefix, callback in (
        ('signin', 'PCG_GOOGLE', '/auth/callback'),
        ('discovery', 'PCG_WORKSPACE', '/auth/workspace/callback'),
    ):
        web = json.loads((prior_pilot / f'{name}.json').read_text())['web']
        require(ORIGIN + callback in web['redirect_uris'], 'Missing existing pilot redirect URI')
        settings[prefix + '_CLIENT_ID'] = web['client_id']
        settings[prefix + '_CLIENT_SECRET'] = web['client_secret']
    os.environ.update(settings)
    return DenseFolder(tuple(documents))


class _MeasuredEncoder:
    def __init__(self) -> None:
        self.encoder = trusted_encoder()
        startup = self.encoder.startup
        print(f'Pinned encoder model load: {startup.model_load_seconds:.3f}s', flush=True)

    def token_lengths(self, texts: Sequence[str]) -> tuple[int, ...]:
        return self.encoder.token_lengths(texts)

    def encode(self, texts: Sequence[str]) -> EncodedRows:
        rows = self.encoder.encode(texts)
        print(f'Encoded {len(texts)} rows in {rows.inference_seconds:.3f}s inference and '
              f'{rows.tokenize_seconds:.3f}s tokenization', flush=True)
        return rows


def _work(pilot: DensePilot, stop: Event) -> None:
    with supervise_worker() as acquired:
        if acquired:
            while not stop.is_set():
                started = perf_counter()
                before = resource.getrusage(resource.RUSAGE_SELF)
                if pilot.run_next():
                    after = resource.getrusage(resource.RUSAGE_SELF)
                    scale = 1024**2 if sys.platform == 'darwin' else 1024
                    cpu = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
                    print(f'Local Dense job: {perf_counter() - started:.3f}s wall, {cpu:.3f}s CPU, '
                          f'{after.ru_maxrss / scale:.1f} MiB process peak', flush=True)
                else:
                    stop.wait(0.25)


@asynccontextmanager
async def worker_lifespan(app: FastAPI):
    # One local process owns the in-memory Google grant. It never crosses into storage.
    stop = Event()
    worker = asyncio.create_task(asyncio.to_thread(_work, app.state.dense_pilot, stop))
    try:
        yield
    finally:
        stop.set()
        workspace = app.state.workspace_pilot
        with workspace.lock:
            for key in list(workspace.entries):
                workspace.retire(key)
        await worker


def qualification_app(folder: DenseFolder, dense_run: Path) -> FastAPI:
    def observed(request: ModelRequest) -> None:
        print(f'Substituted {request.stage}: {json_request_envelope(request)} request bytes', flush=True)

    app = create_app(dense_pilot=DensePilot(allowed_subjects, replay_provider(dense_run, observed), _MeasuredEncoder),
                     dense_workspace=folder)
    app.state.proposal_analysis = None

    @app.middleware('http')
    async def measure_acquisition(request, call_next):
        operation = request.url.path.removeprefix('/api/matter-proposals/discovery/')
        if operation not in {'start', 'preview', 'preview-next', 'dense-import'}:
            return await call_next(request)
        before = perf_counter()
        response = await call_next(request)
        print(f'Workspace {operation}: HTTP {response.status_code}, {perf_counter() - before:.3f}s', flush=True)
        return response

    app.router.lifespan_context = worker_lifespan
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('prior_pilot', type=Path)
    parser.add_argument('dense_run', type=Path)
    args = parser.parse_args()
    pg_host, pg_port = os.getenv('PGHOST'), os.getenv('PGPORT', '')
    local_database = (
        pg_host == str(args.corpus.resolve() / 'socket') and pg_port == '55482'
    ) or (
        pg_host == '127.0.0.1' and pg_port.isascii() and pg_port.isdecimal() and 1024 < int(pg_port) < 65536
    )
    require(os.getenv('DATABASE_URL') == DATABASE and local_database
            and not os.getenv('PGHOSTADDR') and not os.getenv('PGSERVICE'), 'Use a dedicated local U8 database')
    logging.disable(logging.INFO)
    serve_https(qualification_app(configure(args.corpus, args.prior_pilot), args.dense_run),
                host='127.0.0.1', port=8444)


if __name__ == '__main__':
    main()
