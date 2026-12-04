"""Verify the default ASGI entry point inside the shipped application image."""

import asyncio
from base64 import b64encode
from importlib.util import find_spec
import json
import os
from time import time

from httpx import ASGITransport, AsyncClient
from itsdangerous import TimestampSigner

os.environ.update({
    "PCG_GOOGLE_CLIENT_ID": "production-test.apps.googleusercontent.com",
    "PCG_GOOGLE_CLIENT_SECRET": "test-only",
    "PCG_GOOGLE_SUB_ALLOWLIST": "synthetic-subject",
    "PCG_SESSION_SECRET": "production-test-session-secret-at-least-32-characters",
    "PCG_TRUSTED_ORIGIN": "https://example.test",
    "PCG_LOCAL_DENSE": "1",
    "PCG_LOCAL_DENSE_SUBJECTS": "synthetic-subject",
    "PCG_WORKSPACE_ENABLED": "true",
    "PCG_WORKSPACE_CLIENT_ID": "workspace-test.apps.googleusercontent.com",
    "PCG_WORKSPACE_CLIENT_SECRET": "test-only",
    "PCG_WORKSPACE_SUBJECT": "synthetic-subject",
    "PCG_WORKSPACE_MAILBOX": "synthetic@example.test",
    "PCG_WORKSPACE_LABEL": "synthetic-label",
    "PCG_WORKSPACE_LABEL_NAME": "Synthetic label",
    "PCG_WORKSPACE_FOLDER": "synthetic-folder",
    "PCG_WORKSPACE_FOLDER_NAME": "Synthetic folder",
    "PCG_WORKSPACE_MESSAGE_IDS": "synthetic-message",
    "PCG_WORKSPACE_FILE_IDS": "synthetic-file",
})


async def verify() -> None:
    from private_client_graph.api.app import app
    from private_client_graph.api.auth import CSRF_COOKIE, SESSION_COOKIE

    assert app.state.dense_pilot is None
    assert app.state.workspace_dense is False
    assert find_spec("local_development") is None

    session = b64encode(json.dumps({"sub": "synthetic-subject", "expires": time() + 60}).encode())
    cookie = TimestampSigner(os.environ["PCG_SESSION_SECRET"]).sign(session).decode()
    origin = os.environ["PCG_TRUSTED_ORIGIN"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url=origin, headers={"origin": origin}) as client:
        client.cookies.set(SESSION_COOKIE, cookie)
        access = (await client.get("/api/access")).json()
        assert access["can_write"] and access["workspace_discovery"] and access["workspace_connection"]
        assert "dense_intake" not in access
        client.headers["x-csrftoken"] = client.cookies[CSRF_COOKIE]
        assert (await client.post("/api/matter-proposals", json={})).status_code == 422
        assert (await client.post("/api/matter-proposals/discovery/import", json={})).status_code == 422
        assert (await client.post("/api/matter-proposals/dense-jobs", json={})).status_code in (404, 405)
        assert (await client.post("/api/matter-proposals/discovery/dense-import", json={})).status_code in (404, 405)


if __name__ == "__main__":
    asyncio.run(verify())
