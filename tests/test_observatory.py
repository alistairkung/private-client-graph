import fcntl
import os

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import MagicMock, Mock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from private_client_graph.api.observatory import observatory_router
from private_client_graph.research.retained_inputs import value_digest
from tools import publish_rsi_observatory as publisher
from tools.publish_rsi_observatory import WatchState, next_publication, sealed_events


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

    watch = WatchState(now)
    with monkeypatch.context() as read_only:
        read_only.setattr(os, "mkdir", forbidden)
        read_only.setattr(fcntl, "flock", forbidden)
        current, snapshot = next_publication(tmp_path, watch, now)
    assert current == first
    assert snapshot.state == "open"
    assert snapshot.resources.requests == 1
    watch.acknowledge(current, snapshot)

    reservation = second_journal.parent / "reservations"
    reservation.mkdir()
    _record_at(reservation / "first.json", now)
    assert next_publication(tmp_path, watch, now)[0] == first
    _record_at(first_journal / "terminal.json", now)

    current, snapshot = next_publication(tmp_path, watch, now)
    assert current == first
    assert snapshot.state == "closed"
    assert snapshot.events[-1].code == "closed"
    watch.acknowledge(current, snapshot)
    assert next_publication(tmp_path, watch, now)[0] == second


def test_watcher_waits_when_only_closed_cancelled_or_relocated_campaigns_exist(tmp_path):
    now = datetime.now(timezone.utc)
    started = now - timedelta(minutes=2)
    _study(tmp_path, "rsi-closed", started, activity=started, terminal=now)
    _, journal = _study(tmp_path, "rsi-cancelled", started, activity=started)
    _record_at(journal / "cancel.json", now)
    root, _ = _study(tmp_path, "hidden", started, activity=started)
    (tmp_path / "rsi-linked").symlink_to(root.parent.parent, target_is_directory=True)

    assert next_publication(tmp_path, WatchState(now + timedelta(seconds=1)), now) is None


@pytest.mark.parametrize("quiet", [False, True])
def test_starter_closure_publishes_without_a_recent_reservation(tmp_path, quiet):
    now = datetime.now(timezone.utc)
    started = now - timedelta(minutes=30)
    root, journal = _study(
        tmp_path, "rsi-starter-architecture-discovery-20261206", started,
        activity=started if quiet else None,
    )
    watch = WatchState(started - timedelta(seconds=1))
    if quiet:
        observed_root, snapshot = next_publication(tmp_path, watch, started + timedelta(seconds=1))
        watch.acknowledge(observed_root, snapshot)
    assert next_publication(tmp_path, watch, now) is None
    _record_at(journal / "terminal.json", now + timedelta(seconds=1))

    observed_root, snapshot = next_publication(tmp_path, watch, now + timedelta(seconds=2))
    assert observed_root == root
    assert snapshot.state == "closed"
    assert snapshot.events[-1].code == "closed"
    assert snapshot.resources.requests == int(quiet)
    watch.acknowledge(observed_root, snapshot)
    assert next_publication(tmp_path, watch, now + timedelta(seconds=3)) is None


def test_late_registration_recovers_only_the_requested_closure(tmp_path):
    now = datetime.now(timezone.utc)
    started, closed = now - timedelta(hours=1), now - timedelta(minutes=5)
    root, _ = _study(tmp_path, "rsi-starter-architecture-discovery-20261206", started, terminal=closed)
    _study(tmp_path, "rsi-old-unregistered", started, terminal=closed)
    other, _ = _study(tmp_path, "rsi-other-active", now - timedelta(minutes=1), activity=now)
    watch = WatchState(now, registered_root=root)

    observed_root, snapshot = next_publication(tmp_path, watch, now)
    assert observed_root == root
    assert snapshot.state == "closed"
    watch.acknowledge(observed_root, snapshot)
    assert next_publication(tmp_path, watch, now)[0] == other


def test_watcher_retries_delivery_and_retains_the_accepted_terminal_snapshot(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    root, _ = _study(tmp_path, "rsi-starter-architecture-discovery-20261206", now - timedelta(minutes=2),
                     terminal=now - timedelta(minutes=1))
    archive = root.parent.parent / "operator" / "opencode-observatory-terminal.json"
    archive.parent.mkdir(mode=0o700)
    before = set(root.rglob("*"))
    monkeypatch.setenv("PCG_OBSERVATORY_PUBLISH_TOKEN", "test-token" * 4)
    app = FastAPI()
    app.include_router(observatory_router())
    receiving_app = TestClient(app)
    route = "/api/observatory/live"
    monkeypatch.setattr("sys.argv", ["publisher", "--watch", str(tmp_path), "--register-root", str(root),
                                   "--terminal-archive", str(archive), "https://observatory.example"])
    client = Mock()
    client.post.side_effect = AssertionError("The publisher must not dispatch provider requests")
    attempts = []
    writes = []
    write_json_once = publisher.write_json_once

    def save(path, payload):
        assert path == archive
        assert receiving_app.get(route).json() == payload
        writes.append(payload)
        if len(writes) == 1:
            raise OSError("Substituted operator storage failure")
        write_json_once(path, payload)

    def put(url, *, headers, content):
        assert url == f"https://observatory.example{route}"
        assert not archive.exists()
        attempts.append(json.loads(content))
        if len(attempts) == 1:
            return httpx.Response(503, request=httpx.Request("PUT", url))
        return receiving_app.put(route, headers=headers, content=content)

    def sleep(_):
        if archive.exists():
            raise InterruptedError

    client.put.side_effect = put
    client_context = MagicMock()
    client_context.__enter__.return_value = client
    monkeypatch.setattr(publisher.httpx, "Client", Mock(return_value=client_context))
    monkeypatch.setattr(publisher.time, "sleep", sleep)
    with monkeypatch.context() as retry:
        retry.setattr(publisher, "write_json_once", save)
        with pytest.raises(InterruptedError):
            publisher.main()

    assert [snapshot["state"] for snapshot in attempts] == ["closed", "closed"]
    assert all(snapshot["resources"]["requests"] == 0 for snapshot in attempts)
    received = receiving_app.get(route).json()
    assert received["state"] == "closed"
    assert received["events"][-1]["code"] == "closed"
    assert writes == [received, received]
    assert json.loads(archive.read_bytes()) == received
    assert archive.stat().st_mode & 0o077 == 0
    assert set(root.rglob("*")) == before

    # A retry after a restart has a later publish timestamp, but the same closure.
    later = publisher.PublicTelemetry.model_validate(received).model_copy(
        update={"observed_at": now + timedelta(seconds=1)},
    )
    publisher._retain_terminal(archive, later)
    assert json.loads(archive.read_bytes()) == received


def test_terminal_archive_destination_cannot_be_in_the_study(tmp_path, monkeypatch, capsys):
    root, _ = _study(tmp_path, "rsi-starter-architecture-discovery-20261206", datetime.now(timezone.utc))
    archive = root / "observatory-terminal.json"
    monkeypatch.setattr("sys.argv", ["publisher", "--watch", str(tmp_path), "--register-root", str(root),
                                   "--terminal-archive", str(archive), "https://observatory.example"])

    with pytest.raises(SystemExit) as exit_error:
        publisher.main()

    assert exit_error.value.code == 2
    assert "campaign operator directory" in capsys.readouterr().err
    assert not archive.exists()


def _seal(path, at, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    os.utime(path, (at.timestamp(), at.timestamp()))


def _fixed_report(root, journal, at, *, architecture, run_id, score, round_id=None, comparison=None):
    snapshot = "a" * 64
    publication = {
        "snapshot": snapshot, "live": {"runtime": {"candidate": architecture}, "round_id": round_id},
        "observations": {"hidden-case": {"paid_calls": int(round_id is not None), "expenditure_usd": None,
                                         "outcome": "scored", "prediction": "private proof"}},
    }
    publication_id = value_digest(publication)
    binding = {"request": {"snapshot": snapshot, "protected_rsi_graph": publication_id}}
    report = {
        "run_id": run_id, "snapshot": snapshot, "graph_state": "complete", "graph_f1": score,
        "evidence_adjusted_f1": score, "proof_completion": score,
        "cases": [{"id": "hidden-case", "evidence": "private proof"}], "operations": {"architecture_usd": 0},
    }
    _seal(root / "v5-rsi-graphs" / f"{publication_id}.json", at, publication)
    _seal(root / run_id / "v5-binding.json", at, binding)
    _seal(root / run_id / "v5-report.json", at, report)
    _seal(journal / "fixed-evaluations" / architecture / "run.json", at, {
        "run_id": run_id, "plan_digest": value_digest(binding), "publication": publication_id, "comparison": comparison,
    })
    return report


def test_publishes_canonical_result_before_pair_and_review_without_leaking_records(tmp_path):
    now = datetime.now(timezone.utc)
    started = now - timedelta(minutes=3)
    root, journal = _study(tmp_path.resolve(), "rsi-canonical-backfill", started, activity=started)
    grant_path = journal / "grant.json"
    grant = json.loads(grant_path.read_text())
    baseline, candidate = "b" * 40, "c" * 40
    grant["plan"]["spec"]["rsi_study"]["baseline"] = baseline
    grant["digest"] = value_digest(grant["plan"])
    _seal(grant_path, started, grant)

    baseline_run, candidate_run = "1" * 32, "2" * 32
    left = _fixed_report(root, journal, started, architecture=baseline, run_id=baseline_run, score=0.2)
    at = now - timedelta(seconds=1)
    round_id = "r1-extract-canonicalize"
    directory = journal / "rounds" / round_id
    plan = {"round_id": round_id, "hypothesis": {"mechanism": "private proof"}, "exploratory": False,
            "outcome": {"metric": "graph_f1", "support_at_least": 0.01, "disconfirm_at_most": 0}}
    _seal(directory / "plan.json", started, {"plan": plan, "digest": value_digest(plan)})
    comparison = {"incumbent": baseline_run}
    comparison_id = value_digest(comparison)
    _seal(root / "v5-comparisons" / f"{comparison_id}.json", at, comparison)
    _seal(journal / "settled" / "cost.json", at, {"usd": "10.25"})
    right = _fixed_report(root, journal, at, architecture=candidate, run_id=candidate_run, score=0.8,
                          round_id=round_id, comparison=comparison_id)

    snapshot = publisher.observe(root)
    assert snapshot.campaign is not None
    campaign = snapshot.campaign
    row = campaign.rounds[0]
    assert row.review == "pending" and row.disposition is None and not row.deltas
    assert row.comparator == campaign.baseline == campaign.incumbent
    assert campaign.evaluations[-1].id == row.evaluation
    assert campaign.evaluations[-1].graph_f1 == 0.8
    assert campaign.evaluations[-1].application_usd is None
    assert campaign.evaluations[-1].research_ledger_usd == 10.25
    for private in ("private proof", "hidden-case", candidate_run, left["snapshot"]):
        assert private not in snapshot.model_dump_json()

    _seal(directory / "result.json", at, {"measurement_classification": "awaiting_fidelity_review",
                                        "hypothesis_disposition": "untested",
                                        "comparison": {"left": left, "right": right, "deltas": {"graph_f1": 0.6}}})
    _seal(directory / "initial-review.json", at, {"verdict": "uncertain", "rationale": "private proof"})
    _seal(journal / "campaign/000/result.json", at, {"round": round_id, "hypothesis_disposition": "untested"})
    settled = publisher.observe(root).campaign
    assert settled is not None
    assert settled.evaluations == campaign.evaluations
    assert settled.rounds[0].review == "uncertain"
    assert settled.rounds[0].exploratory
    assert settled.rounds[0].disposition == "untested"
    assert settled.rounds[0].deltas == {"graph_f1": 0.6}


def test_durable_campaign_replay_is_idempotent_and_cannot_supersede_newer_live_campaign(tmp_path, monkeypatch):
    token = "example" * 8
    monkeypatch.setenv("PCG_OBSERVATORY_PUBLISH_TOKEN", token)
    monkeypatch.setenv("PCG_OBSERVATORY_DATA_DIR", str(tmp_path))

    def client():
        app = FastAPI()
        app.include_router(observatory_router())
        return TestClient(app)

    transport = client()
    now = datetime.now(timezone.utc)
    headers = {"Authorization": f"Bearer {token}"}
    route = "/api/observatory/live"
    archive = "/api/observatory/archive"
    first = {"observed_at": now.isoformat(), "state": "closed", "events": [],
             "resources": {"elapsed_seconds": 30},
             "campaign": {"id": "0123456789abcdef", "started_at": (now - timedelta(hours=1)).isoformat(),
                          "rounds": [], "evaluations": []}}
    later = {**first, "state": "open", "campaign": {**first["campaign"], "id": "1123456789abcdef",
                                                    "started_at": (now - timedelta(minutes=1)).isoformat()}}
    archive_id = first["campaign"]["id"]
    assert transport.put(route, json=later, headers=headers).status_code == 204
    assert transport.put(route, json=first, headers=headers).status_code == 204
    assert transport.put(route, json=first, headers=headers).status_code == 204

    restarted = client()
    assert restarted.get(route).json()["campaign"]["id"] == later["campaign"]["id"]
    assert restarted.get(archive).json()[0]["id"] == archive_id
    assert restarted.get(f"{archive}/{archive_id}").json()["state"] == "closed"
    assert restarted.get(f'{archive}/{later["campaign"]["id"]}').status_code == 404
    assert restarted.put(route, json={**first, "state": "open"}, headers=headers).status_code == 409
    assert restarted.put(route, json={**first, "campaign": {**first["campaign"], "private": "secret"}},
                         headers=headers).status_code == 422
