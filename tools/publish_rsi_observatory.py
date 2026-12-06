"""Opt-in, lock-free export of fixed event codes from one RSI study."""

import argparse
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

import httpx

from private_client_graph.api.observatory import EventCode, PublicEvent, PublicResources, PublicTelemetry
from private_client_graph.research.coordinator.authority import _capacity_rows, open_grant, study_ledger

Rule = Callable[[dict], EventCode | None]
TURN_EVENTS: dict[str, EventCode] = {
    "submit_analysis": "finding",
    "submit_proposals": "proposal",
    "investigate_intervention": "inquiry",
    "revise_team_handoff": "revision",
    "clarify_team_evidence": "clarification",
}
VERDICTS: dict[str, EventCode] = {
    "untested": "untested", "disconfirmed": "disconfirmed",
    "inconclusive": "inconclusive", "supported": "supported",
}


def _turn(record: dict) -> EventCode | None:
    if record.get("status") != "accepted":
        return "blocked"
    code = TURN_EVENTS.get(record.get("tool", ""))
    if code == "proposal" and record.get("result", {}).get("mechanism_revision_reason"):
        return "revision"
    return code


def _failed_implementation(record: dict) -> EventCode | None:
    implementation = record.get("implementation")
    if isinstance(implementation, dict) and implementation.get("disposition") != "passed":
        return "rejected"
    return None


def _review(record: dict) -> EventCode | None:
    return "rejected" if record.get("verdict") != "faithful" else None


def _result(record: dict) -> EventCode | None:
    return "paired" if "comparison" in record else None


def _fixed(code: EventCode) -> Rule:
    return lambda _record: code


RULES: tuple[tuple[str, Rule], ...] = (
    ("fixed-baseline/baseline-result.json", _fixed("baseline")),
    ("turns/*/outcome.json", _turn),
    ("rsi-investigation-*/result.json", _fixed("inquiry_result")),
    ("campaign/*/rfis/*/request.json", _fixed("rfi")),
    ("campaign/*/rfis/*/resolution.json",
     lambda record: "rfi_resolved" if record.get("disposition") == "clarify" else "rfi_unresolved"),
    ("rounds/*/plan.json", _fixed("commitment")),
    ("rounds/*/result.json", _result),
    ("rsi-live-implementation*/request.json", _fixed("coding_started")),
    ("rsi-live-implementation*/seal.json", _fixed("coding_sealed")),
    ("rsi-live-implementation*/result.json", _failed_implementation),
    ("rsi-live-implementation-repair-*/request.json", _fixed("recovery")),
    ("rounds/*/initial-review.json", _review),
    ("rounds/*/recovery-review.json", _review),
    ("rounds/*/campaign-admission.json", _fixed("admitted")),
    ("campaign/*/result.json", lambda record: VERDICTS.get(record.get("hypothesis_disposition", ""))),
    ("promotions/*.json", _fixed("promoted")),
    ("terminal.json", _fixed("closed")),
)


def sealed_events(directory: Path, observed_at: datetime) -> Iterator[PublicEvent]:
    for pattern, classify in RULES:
        for path in directory.glob(pattern):
            if not path.is_file() or path.is_symlink():
                continue
            at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            if at > observed_at:
                continue
            if code := classify(json.loads(path.read_bytes())):
                yield PublicEvent(code=code, at=at)


def observe(root: Path, receipt_summary: Path | None = None) -> PublicTelemetry:
    plan, _ = open_grant(root)
    if plan.spec.rsi_study is None:
        raise ValueError("Select an RSI study")
    ledger = study_ledger(root)
    directory = ledger / "coordinator"
    grant = json.loads((directory / "grant.json").read_bytes())
    started = datetime.fromisoformat(grant["authorized_at"])
    observed = datetime.now(timezone.utc)
    events = sorted(sealed_events(directory, observed), key=lambda event: (event.at, event.code))
    terminal = next((event.at for event in events if event.code == "closed"), None)

    # Native capacity rows read immutable holds and settlements. The native
    # status command takes the accounting lock and is unsuitable for polling.
    capacity = list(_capacity_rows(ledger))
    committed_attempts = sum(charge.attempts for _, charge in capacity)
    committed_usd = sum((charge.usd for _, charge in capacity), Decimal(0))
    settled = sum((Decimal(json.loads(path.read_bytes())["usd"])
                   for path in (directory / "settled").glob("*.json")), Decimal(0))
    receipts = json.loads(receipt_summary.read_bytes()) if receipt_summary else {}
    estimate = receipts.get("receipt_estimate_total_usd")
    return PublicTelemetry(
        observed_at=observed, state="closed" if terminal else "open", events=events[-100:],
        resources=PublicResources(
            elapsed_seconds=max(0, int(((terminal or observed) - started).total_seconds())),
            requests=sum(path.is_file() for path in (ledger / "reservations").glob("*.json")),
            remaining_requests=max(0, plan.spec.attempts - committed_attempts),
            remaining_usd=max(0, float(plan.spec.max_usd - committed_usd)),
            ledger_usd=float(settled),
            receipt_usd=float(estimate) if estimate is not None else None,
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("url", help="HTTPS application origin")
    parser.add_argument("--receipt-summary", type=Path, help="Optional campaign-local aggregated receipt report")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    origin = urlsplit(args.url)
    if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password
            or origin.path not in ("", "/") or origin.query or origin.fragment):
        parser.error("Supply an HTTPS origin")
    token = os.getenv("PCG_OBSERVATORY_PUBLISH_TOKEN", "")
    if len(token) < 32:
        parser.error("Set PCG_OBSERVATORY_PUBLISH_TOKEN")
    with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
        while True:
            try:
                snapshot = observe(args.root.resolve(), args.receipt_summary)
                result = client.put(f"{args.url.rstrip('/')}/api/observatory/live",
                                    headers={"Authorization": f"Bearer {token}",
                                             "Content-Type": "application/json"},
                                    content=snapshot.model_dump_json())
                result.raise_for_status()
                if args.once or snapshot.state == "closed":
                    return
            except (OSError, ValueError, KeyError, httpx.HTTPError):
                if args.once:
                    raise SystemExit("No telemetry published")
                print("Telemetry update skipped", flush=True)
            time.sleep(15)


if __name__ == "__main__":
    main()
