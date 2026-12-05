"""Local read-only ASGI entry point. No runner, provider, or credential setup."""
import os
from pathlib import Path
from collections.abc import Callable

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from private_client_graph.persistence.database import database_engine
from .comparison import compare_experiments
from .contracts import Comparison, ExperimentDetail, HistoryPage
from .exploratory_workload import mount_exploratory_workload
from .index import experiment_detail, history_page

PREFIX = '/api/research/v1'


def create_app(*, refresh: Callable[[], None] | None = None, show_exploratory: bool = True) -> FastAPI:
    app = FastAPI(title='PCG Research read-only API', version='1')
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1', '[::1]', 'testserver'])
    root = Path(os.getenv('PCG_RESEARCH_ARTIFACTS', 'runs/research'))

    @app.exception_handler(KeyError)
    async def artifact_incomplete(request, error):
        return JSONResponse(status_code=409, content={'detail': 'Research artifact schema is incomplete.'})

    @app.exception_handler(ValueError)
    async def artifact_invalid(request, error):
        return JSONResponse(status_code=409, content={'detail': str(error)})

    @app.exception_handler(OSError)
    async def artifact_missing(request, error):
        return JSONResponse(status_code=409, content={'detail': 'Required research artifact is unavailable.'})

    @app.exception_handler(SQLAlchemyError)
    async def database_unavailable(request, error):
        return JSONResponse(status_code=503, content={'detail': 'Research index unavailable. Check PostgreSQL and migrations.'})

    @app.get('/health')
    def health():
        with database_engine().connect() as connection:
            connection.execute(text('SELECT 1 FROM research_experiments LIMIT 1'))
        return {'status': 'ok', 'read_only': not getattr(app.state, 'execution_enabled', False)}

    @app.get(f'{PREFIX}/experiments', response_model=HistoryPage)
    def history(q: str = Query('', max_length=300), lifecycle: str | None = None,
                kind: str | None = None, integrity: str | None = None,
                offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100)):
        if refresh is not None:
            refresh()
        return history_page(database_engine(), root, query=q, lifecycle=lifecycle,
                            kind=kind, integrity=integrity, offset=offset, limit=limit)

    def load(identity: str) -> ExperimentDetail:
        if refresh is not None:
            refresh()
        detail = experiment_detail(database_engine(), root, identity)
        if detail is None:
            raise HTTPException(404, 'Experiment not found in the research index.')
        return detail

    @app.get(f'{PREFIX}/experiments/{{identity}}', response_model=ExperimentDetail)
    def detail(identity: str):
        return load(identity)

    @app.get(f'{PREFIX}/comparison', response_model=Comparison)
    def comparison(left: str, right: str):
        if left == right:
            raise HTTPException(422, 'Choose two different experiments.')
        first, second = load(left), load(right)
        if any(item.history.integrity != 'verified' or item.history.freshness != 'current'
               for item in (first, second)):
            raise HTTPException(409, 'Comparison requires current, verified artifacts.')
        return compare_experiments(first, second)

    static = Path(os.getenv('PCG_RESEARCH_WEB', 'web/research-dist'))
    if static.is_dir():
        app.mount('/assets', StaticFiles(directory=static / 'assets'), name='research-assets')

        @app.get('/', include_in_schema=False)
        def frontend():
            return FileResponse(static / 'index.html')

    from private_client_graph.research.benchmark_v4 import BUNDLED_WORKLOAD_PATH, configured_custody
    from .benchmark_v4_api import mount_benchmark_v4
    from .workspace_api import PREFIX as WORKSPACE_PREFIX, mount_workspace_reads
    mount_workspace_reads(app, root, refresh)
    custody = configured_custody()
    if custody is not None:
        mount_benchmark_v4(app, root, WORKSPACE_PREFIX, custody)
        requires_loopback = custody != BUNDLED_WORKLOAD_PATH
    else:
        requires_loopback = show_exploratory and mount_exploratory_workload(app, PREFIX)
    if requires_loopback:
        app.middleware('http')(_require_loopback)
    return app


async def _require_loopback(request: Request, call_next: RequestResponseEndpoint) -> Response:
    if request.client is None or request.client.host not in {'127.0.0.1', '::1'}:
        return JSONResponse({'detail': 'Private Workbench is local only.'}, status_code=403)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    return response


app = create_app()
