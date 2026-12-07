"""Project research request and handoff state from sealed execution records."""

from dataclasses import dataclass
from datetime import datetime
import re

from private_client_graph.api.observatory_contract import Activity, EventCode, PublicEvent, PublicExecution
from private_client_graph.research.coordinator.overnight_review import review_key
from tools.rsi_observatory_records import CampaignRecords

_COMPLETION_TOOL = {
    "direction": "delegate_research",
    "analysis": "submit_analysis",
    "design": "submit_proposals",
    "selection": "decide_research",
}
_TIMEOUTS = {"TimeoutError", "TimeoutException", "ReadTimeout", "ConnectTimeout", "WriteTimeout", "PoolTimeout"}


@dataclass(frozen=True)
class _Turn:
    at: datetime
    phase: str
    recovering: bool
    in_flight: bool
    outcome_at: datetime | None
    completed: bool
    unavailable: bool
    timed_out: bool


def project_execution(records: CampaignRecords, *, terminal: bool) -> tuple[list[PublicEvent], PublicExecution]:
    turns = _turns(records)
    events = _handoff_events(turns)
    exhausted = []
    for path in records.journal.glob("campaign/*/selection.json"):
        sealed = records.read(path)
        if sealed is not None and sealed[1].get("state") == "exhausted":
            exhausted.append(PublicEvent(code="recovery_exhausted", at=sealed[0]))
    events.extend(exhausted)
    if terminal or not turns:
        return events, PublicExecution()

    latest = turns[-1]
    activity: Activity | None = None
    in_flight = latest.in_flight
    if exhausted and max(event.at for event in exhausted) >= latest.at:
        activity, in_flight = "recovery_exhausted", False
    elif latest.completed:
        activity = "handoff_completed"
    elif latest.recovering:
        activity = "recovering_handoff"
    return events, PublicExecution(activity=activity, request_in_flight=in_flight)


def _turns(records: CampaignRecords) -> list[_Turn]:
    authority = records.data(records.journal / "reason-authority.json").get("authorization", "")
    attempts = (records.root / "external-invocations" / authority / "attempts"
                if isinstance(authority, str) and re.fullmatch(r"external-[0-9a-f]{32}", authority) else None)
    turns = []
    for path in records.journal.glob("turns/*/request.json"):
        sealed = records.read(path)
        if sealed is None:
            continue
        at, packet = sealed
        payload = packet.get("payload") or {}
        phase = payload.get("team_phase", "")
        if phase not in _COMPLETION_TOOL:
            continue

        key = review_key(path.parent)
        started = records.read(attempts / f"{key}.started.json") if attempts is not None else None
        finished = records.read(attempts / f"{key}.finished.json") if attempts is not None else None
        outcome = records.read(path.with_name("outcome.json"))
        data = outcome[1] if outcome else {}
        receipt = finished[1] if finished else {}
        completed = data.get("status") == "accepted" and data.get("tool") == _COMPLETION_TOOL[phase]
        unavailable = data.get("status") == "provider_attempt_unavailable" or (
            receipt.get("outcome") in {"uncertain", "failed"} and receipt.get("error_type") in _TIMEOUTS
        )
        turns.append(_Turn(
            at=at, phase=phase,
            recovering=(payload.get("completion_budget") or {}).get("mode") == "validation_recovery",
            in_flight=started is not None and finished is None and outcome is None
                      and not records.data(path.with_name("response.json")),
            outcome_at=outcome[0] if outcome else finished[0] if finished else None,
            completed=completed, unavailable=unavailable,
            timed_out=receipt.get("error_type") in _TIMEOUTS,
        ))
    return sorted(turns, key=lambda turn: turn.at)


def _handoff_events(turns: list[_Turn]) -> list[PublicEvent]:
    events = []
    for index, turn in enumerate(turns):
        previous = turns[index - 1] if index else None
        following = turns[index + 1] if index + 1 < len(turns) else None
        if turn.recovering and (previous is None or not previous.recovering or previous.phase != turn.phase):
            events.append(PublicEvent(code="handoff_recovering", at=turn.at))
        if turn.outcome_at is None:
            continue
        if turn.completed:
            events.append(PublicEvent(code="handoff_completed", at=turn.outcome_at))
        elif turn.unavailable:
            recovery_started = (not turn.recovering and following is not None
                                and following.phase == turn.phase and following.recovering)
            code: EventCode
            if turn.timed_out:
                code = "request_timed_out_recovery" if recovery_started else "request_timed_out"
            else:
                code = "request_unavailable_recovery" if recovery_started else "request_unavailable"
            events.append(PublicEvent(code=code, at=turn.outcome_at))
    return events
