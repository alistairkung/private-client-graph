from datetime import datetime, timedelta, timezone
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from private_client_graph.api.observatory import observatory_router
from tools.publish_rsi_observatory import sealed_events


def test_public_snapshot_transport_rejects_private_content_and_stale_writes(monkeypatch):
    token = "example" * 8
    monkeypatch.setenv("PCG_OBSERVATORY_PUBLISH_TOKEN", token)
    app = FastAPI()
    app.include_router(observatory_router())
    client = TestClient(app)
    route = "/api/observatory/live"
    credentials = {"Authorization": f"Bearer {token}"}
    now = datetime.now(timezone.utc)
    snapshot = {
        "observed_at": now.isoformat(), "state": "open",
        "resources": {"elapsed_seconds": 30, "requests": 3, "remaining_requests": 7,
                      "receipt_usd": 0.2, "ledger_usd": 1.5},
        "events": [{"at": now.isoformat(), "code": "commitment"}],
    }

    assert client.get(route).status_code == 204
    assert client.put(route, json=snapshot).status_code == 401
    private_event = {"at": now.isoformat(), "code": "commitment", "source": "private source"}
    assert client.put(route, headers=credentials, json={**snapshot, "events": [private_event]}).status_code == 422
    assert client.put(route, headers=credentials, content=b"x" * 33000).status_code == 413
    assert client.put(route, headers=credentials, json=snapshot).status_code == 204
    assert client.put(route, headers=credentials, json=snapshot).status_code == 409

    response = client.get(route)
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["events"] == [{"at": now.isoformat().replace("+00:00", "Z"), "code": "commitment"}]
    assert response.json()["resources"]["receipt_usd"] == 0.2
    assert response.json()["resources"]["ledger_usd"] == 1.5


def test_journal_projection_uses_sealed_public_event_kinds(tmp_path):
    records = {
        "turns/000000/outcome.json": {"status": "accepted", "tool": "submit_analysis", "private": "secret"},
        "turns/000001/outcome.json": {"status": "accepted", "tool": "inspect_private_text"},
        "rounds/test/initial-review.json": {"verdict": "unfaithful"},
        "rounds/test/recovery-review.json": {"verdict": "faithful"},
        "rounds/test/campaign-admission.json": {"job": "private job"},
        "rounds/test/result.json": {"comparison": {"raw": "private result"}},
        "campaign/000/result.json": {"hypothesis_disposition": "inconclusive"},
        "private/source.json": {"status": "accepted", "tool": "submit_analysis"},
    }
    for name, value in records.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
    before = set(tmp_path.rglob("*"))

    events = list(sealed_events(tmp_path, datetime.now(timezone.utc) + timedelta(seconds=1)))

    assert {event.code for event in events} == {"finding", "rejected", "admitted", "paired", "inconclusive"}
    assert all(set(event.model_dump()) == {"code", "at"} for event in events)
    assert set(tmp_path.rglob("*")) == before
