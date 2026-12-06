"""Public projection of one opt-in Observatory telemetry stream."""

from datetime import datetime, timedelta, timezone
from hmac import compare_digest
import os
from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

EventCode = Literal[
    "baseline", "finding", "proposal", "inquiry", "inquiry_result", "revision", "clarification",
    "rfi", "rfi_resolved", "rfi_unresolved", "commitment", "coding_started", "coding_sealed",
    "admitted", "rejected", "paired", "recovery", "blocked", "untested", "disconfirmed",
    "inconclusive", "supported", "promoted", "closed",
]
Count = Annotated[int, Field(ge=0, le=10_000_000)]
Dollars = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)]


class PublicEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: EventCode
    at: AwareDatetime


class PublicResources(BaseModel):
    model_config = ConfigDict(extra="forbid")
    elapsed_seconds: Count
    requests: Count | None = None
    remaining_requests: Count | None = None
    remaining_usd: Dollars | None = None
    ledger_usd: Dollars | None = None
    receipt_usd: Dollars | None = None


class PublicTelemetry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observed_at: AwareDatetime
    state: Literal["open", "closed"]
    events: list[PublicEvent] = Field(max_length=100)
    resources: PublicResources


def observatory_router() -> APIRouter:
    """Keep only the latest public snapshot in this service process."""
    router = APIRouter(prefix="/api/observatory")
    token = os.getenv("PCG_OBSERVATORY_PUBLISH_TOKEN", "")
    latest: PublicTelemetry | None = None
    headers = {"Cache-Control": "no-store"}

    @router.get("/live", response_model=PublicTelemetry)
    async def read_latest(response: Response) -> PublicTelemetry | Response:
        response.headers.update(headers)
        return latest if latest else Response(status_code=204, headers=headers)

    @router.put("/live", include_in_schema=False)
    async def publish(request: Request) -> Response:
        nonlocal latest
        authorization = request.headers.get("authorization", "").encode()
        if len(token) < 32 or not compare_digest(authorization, f"Bearer {token}".encode()):
            return Response(status_code=401, headers=headers)

        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 32 * 1024:
                return Response(status_code=413, headers=headers)
            body.extend(chunk)
        try:
            snapshot = PublicTelemetry.model_validate_json(body)
        except ValidationError:
            return Response(status_code=422, headers=headers)

        now = datetime.now(timezone.utc)
        if not now - timedelta(minutes=2) <= snapshot.observed_at <= now + timedelta(seconds=10):
            return Response(status_code=422, headers=headers)
        if any(event.at > snapshot.observed_at for event in snapshot.events):
            return Response(status_code=422, headers=headers)
        if latest and snapshot.observed_at <= latest.observed_at:
            return Response(status_code=409, headers=headers)
        latest = snapshot
        return Response(status_code=204, headers=headers)

    return router
