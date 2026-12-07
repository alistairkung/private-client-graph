"""Public projection of one opt-in Observatory telemetry stream."""

from datetime import datetime, timedelta, timezone
from hmac import compare_digest
import os
from pathlib import Path

from fastapi import APIRouter, Request, Response
from pydantic import ValidationError

from .observatory_contract import PublicArchiveEntry, PublicId, PublicTelemetry
from .observatory_store import ObservatoryStore


def observatory_router() -> APIRouter:
    router = APIRouter(prefix="/api/observatory")
    token = os.getenv("PCG_OBSERVATORY_PUBLISH_TOKEN", "")
    directory = os.getenv("PCG_OBSERVATORY_DATA_DIR")
    store = ObservatoryStore(Path(directory) if directory else None)
    headers = {"Cache-Control": "no-store"}

    @router.get("/live", response_model=PublicTelemetry)
    async def read_latest(response: Response) -> PublicTelemetry | Response:
        response.headers.update(headers)
        return store.latest() or Response(status_code=204, headers=headers)

    @router.get("/archive", response_model=list[PublicArchiveEntry])
    async def list_archive(response: Response) -> list[PublicArchiveEntry]:
        response.headers.update(headers)
        return store.archive()

    @router.get("/archive/{campaign_id}", response_model=PublicTelemetry)
    async def read_archive(campaign_id: PublicId, response: Response) -> PublicTelemetry | Response:
        snapshot = store.campaigns.get(campaign_id)
        response.headers.update(headers)
        if snapshot and snapshot.state == "closed":
            return snapshot
        return Response(status_code=404, headers=headers)

    @router.put("/live", include_in_schema=False)
    async def publish(request: Request) -> Response:
        authorization = request.headers.get("authorization", "").encode()
        if len(token) < 32 or not compare_digest(authorization, f"Bearer {token}".encode()):
            return Response(status_code=401, headers=headers)

        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 1024 * 1024:
                return Response(status_code=413, headers=headers)
            body.extend(chunk)
        try:
            snapshot = PublicTelemetry.model_validate_json(body)
            if snapshot.campaign is None and len(body) > 32 * 1024:
                return Response(status_code=413, headers=headers)
        except ValidationError:
            return Response(status_code=413 if len(body) > 32 * 1024 else 422, headers=headers)

        now = datetime.now(timezone.utc)
        if not now - timedelta(minutes=2) <= snapshot.observed_at <= now + timedelta(seconds=10):
            return Response(status_code=422, headers=headers)
        if any(event.at > snapshot.observed_at for event in snapshot.events):
            return Response(status_code=422, headers=headers)
        if snapshot.campaign and (snapshot.campaign.started_at > snapshot.observed_at or any(
            item.completed_at > snapshot.observed_at for item in snapshot.campaign.evaluations
        ) or any(row.committed_at > snapshot.observed_at for row in snapshot.campaign.rounds)):
            return Response(status_code=422, headers=headers)
        try:
            accepted = store.accept(snapshot)
        except OSError:
            return Response(status_code=503, headers=headers)
        return Response(status_code=204 if accepted else 409, headers=headers)

    return router
