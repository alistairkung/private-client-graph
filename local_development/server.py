"""Run the real protected application with only external providers substituted."""

import os
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from starlette.responses import RedirectResponse

from local_development.google import GoogleBoundary
from local_development.workspace import fixture_client
from private_client_graph.api.discovery import discovery_router
from local_development.https import serve_https
from local_development.model import extract_fixture, extract_source_fixtures
from private_client_graph.api.app import create_app
from private_client_graph.application import matter_proposals
from private_client_graph.application.proposal_config import ProposalAnalysisConfig
from private_client_graph.models import ExtractionResult, SourcedExtractionResult
from private_client_graph.models.source import Source

DEFAULT_ORIGIN = "https://localhost:8443"


def create_local_app(origin: str = DEFAULT_ORIGIN) -> FastAPI:
    # Substitute the complete external-dispatch boundary, never grant live authority.
    matter_proposals._extract_proposal = _local_extraction
    matter_proposals._extract_proposal_sources = _local_source_extraction
    workspace = discovery_router(fixture_client())
    if os.getenv("PCG_LOCAL_DENSE") == "1":
        from local_development.dense import dense_worker_lifespan, local_pilot

        application = create_app(discovery_router=workspace, dense_pilot=local_pilot())
        application.router.lifespan_context = dense_worker_lifespan
    else:
        application = create_app(discovery_router=workspace)
    if application.state.auth_config is None:
        raise RuntimeError("Local authentication configuration is missing or invalid")
    if application.state.auth_config.origin != origin:
        raise RuntimeError("PCG_TRUSTED_ORIGIN must match the local HTTPS origin")
    GoogleBoundary(origin + "/_development/google").install(application)

    async def google_authorization(request: Request) -> RedirectResponse:
        params = request.query_params
        callback = origin + "/auth/callback?" + urlencode(
            {"state": params["state"], "code": params["nonce"]}
        )
        return RedirectResponse(callback, status_code=302)

    application.add_api_route(
        "/_development/google", google_authorization, methods=["GET"]
    )
    _place_development_provider_before_static_files(application)
    return application


def _place_development_provider_before_static_files(application: FastAPI) -> None:
    # create_app mounts the frontend at `/`, so the development-only provider
    # route must precede that catch-all route to remain reachable in a browser.
    development_provider = application.router.routes.pop()
    application.router.routes.insert(0, development_provider)


def _local_extraction(source: str, config: ProposalAnalysisConfig | None) -> ExtractionResult:
    del config
    return extract_fixture(source, llm=None)


def _local_source_extraction(
    sources: list[Source], config: ProposalAnalysisConfig | None,
) -> SourcedExtractionResult:
    del config
    return extract_source_fixtures(sources)


def serve() -> None:
    host = "127.0.0.1" if os.getenv("PCG_LOCAL_DENSE") == "1" else "0.0.0.0"
    serve_https(create_local_app(), host=host, port=8443)


if __name__ == "__main__":
    serve()
