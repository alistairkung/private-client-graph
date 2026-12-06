import fcntl
import os

from datetime import datetime, timedelta, timezone
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from private_client_graph.api.observatory import observatory_router
from private_client_graph.research.retained_inputs import value_digest
from tools.publish_rsi_observatory import next_publication, sealed_events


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


def _study(runs, name, started, *, activity=None, terminal=None, rsi=True):
    root = runs / name / "opencode" / "study"
    root.mkdir(parents=True, mode=0o700)
    ledger = root / "task-ledgers" / "live-test"
    coordinator = ledger / "coordinator"
    coordinator.mkdir(parents=True)
    registry = {"root": str(root), "ledger": str(ledger), "task_id": "live-test"}
    (root / "live-task.json").write_text(json.dumps(registry))
    (ledger / "task.json").write_text(json.dumps(registry))
    spec = {"attempts": 20, "max_usd": "5.00"}
    if rsi:
        spec["rsi_study"] = {"live": {"campaign": {"root": str(root), "future_field": True}}}
    plan = {"spec": spec}
    grant = {"plan": plan, "digest": value_digest(plan), "authorized_at": started.isoformat(),
             "dispatch_deadline": (started + timedelta(hours=8)).isoformat()}
    (coordinator / "grant.json").write_text(json.dumps(grant))
    if activity is not None:
        path = ledger / "reservations" / "provider-call.json"
        path.parent.mkdir()
        _record_at(path, activity)
    if terminal is not None:
        _record_at(coordinator / "terminal.json", terminal)
    return root, coordinator


def _record_at(path, when):
    path.write_text("{}")
    os.utime(path, (when.timestamp(), when.timestamp()))


def test_watcher_hands_off_between_campaigns_without_writing_or_locking(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    started = now - timedelta(minutes=2)
    first, first_journal = _study(tmp_path, "rsi-first", started, activity=started)
    second, second_journal = _study(tmp_path, "rsi-second", now - timedelta(minutes=1))
    _study(tmp_path, "rsi-old", started, activity=started, terminal=now - timedelta(seconds=30))
    _study(tmp_path, "rsi-inactive", now - timedelta(minutes=40), activity=now - timedelta(minutes=20))
    _study(tmp_path, "rsi-unrelated", started, activity=started, rsi=False)

    def forbidden(*args, **kwargs):
        pytest.fail("The Observatory tried to create a directory or take a file lock")

    with monkeypatch.context() as read_only:
        read_only.setattr(os, "mkdir", forbidden)
        read_only.setattr(fcntl, "flock", forbidden)
        current, snapshot = next_publication(tmp_path, None, now)
    assert current == first
    assert snapshot.state == "open"
    assert snapshot.resources.requests == 1

    reservation = second_journal.parent / "reservations"
    reservation.mkdir()
    _record_at(reservation / "first.json", now)
    assert next_publication(tmp_path, first, now)[0] == first
    _record_at(first_journal / "terminal.json", now)

    current, snapshot = next_publication(tmp_path, first, now)
    assert current == first
    assert snapshot.state == "closed"
    assert snapshot.events[-1].code == "closed"
    assert next_publication(tmp_path, None, now)[0] == second


def test_watcher_waits_when_only_closed_cancelled_or_relocated_campaigns_exist(tmp_path):
    now = datetime.now(timezone.utc)
    started = now - timedelta(minutes=2)
    _study(tmp_path, "rsi-closed", started, activity=started, terminal=now)
    _, journal = _study(tmp_path, "rsi-cancelled", started, activity=started)
    _record_at(journal / "cancel.json", now)
    root, _ = _study(tmp_path, "hidden", started, activity=started)
    (tmp_path / "rsi-linked").symlink_to(root.parent.parent, target_is_directory=True)

    assert next_publication(tmp_path, None, now) is None
