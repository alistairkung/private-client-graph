from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

import pytest

from tools.rsi_observatory_execution import project_execution
from tools.rsi_observatory_records import CampaignRecords


@pytest.mark.parametrize(("error_type", "failure"), [
    ("ReadTimeout", "request_timed_out"),
    ("DeepSeekStreamError", "request_unavailable"),
])
def test_handoff_status_follows_sealed_execution_records(tmp_path: Path, error_type: str, failure: str):
    root = tmp_path.resolve()
    journal = root / "coordinator"
    authority = f"external-{'a' * 32}"
    attempts = root / "external-invocations" / authority / "attempts"
    now = datetime(2026, 12, 7, 9, 17, tzinfo=timezone.utc)
    records = CampaignRecords(root, journal, now + timedelta(minutes=1))

    def seal(path: Path, second: int, record: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record))
        timestamp = now.timestamp() + second
        os.utime(path, (timestamp, timestamp))

    first = journal / "turns/000111"
    second = journal / "turns/000112"
    seal(journal / "reason-authority.json", 0, {"authorization": authority})
    seal(first / "request.json", 1, {"payload": {"team_phase": "analysis", "completion_budget": {"mode": "ordinary"}}})
    events, activity = project_execution(records, terminal=False)
    assert not events and not activity.request_in_flight

    seal(attempts / "reason-000111.started.json", 2, {"status": "started"})
    assert project_execution(records, terminal=False)[1].request_in_flight
    seal(attempts / "reason-000111.finished.json", 3, {"outcome": "uncertain", "error_type": error_type})
    seal(first / "outcome.json", 4, {"status": "provider_attempt_unavailable"})
    events, activity = project_execution(records, terminal=False)
    assert [event.code for event in events] == [failure]
    assert activity.activity is None and not activity.request_in_flight

    seal(second / "request.json", 5, {
        "payload": {"team_phase": "analysis", "completion_budget": {"mode": "validation_recovery",
                                                                  "shared_remaining": 0}},
    })
    seal(attempts / "reason-000112.started.json", 6, {"status": "started"})
    events, activity = project_execution(records, terminal=False)
    assert [event.code for event in events] == [f"{failure}_recovery", "handoff_recovering"]
    assert events[0].at == now + timedelta(seconds=4)
    assert activity.activity == "recovering_handoff" and activity.request_in_flight
    assert not project_execution(records, terminal=True)[1].request_in_flight

    seal(attempts / "reason-000112.finished.json", 7, {"outcome": "uncertain", "error_type": error_type})
    seal(second / "outcome.json", 8, {"status": "provider_attempt_unavailable"})
    events, activity = project_execution(records, terminal=False)
    assert events[-1].code == failure
    assert activity.activity == "recovering_handoff" and not activity.request_in_flight

    seal(journal / "campaign/0001/selection.json", 9, {"state": "exhausted"})
    events, activity = project_execution(records, terminal=False)
    assert events[-1].code == "recovery_exhausted"
    assert activity.activity == "recovery_exhausted"

    third = journal / "turns/000113"
    seal(third / "request.json", 10, {"payload": {"team_phase": "analysis"}})
    seal(third / "outcome.json", 11, {"status": "accepted", "tool": "submit_analysis"})
    events, activity = project_execution(records, terminal=False)
    assert any(event.code == "handoff_completed" for event in events)
    assert activity.activity == "handoff_completed" and not activity.request_in_flight
    assert project_execution(records, terminal=True)[1].activity is None
