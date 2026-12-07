"""Opt-in, lock-free export of fixed RSI Observatory event codes."""

import argparse
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

import httpx

from private_client_graph.api.observatory_contract import EventCode, PublicEvent, PublicResources, PublicTelemetry
from private_client_graph.research.artifacts import write_json_once
from private_client_graph.research.coordinator.authority import Budget, _capacity_rows
from private_client_graph.research.live_accounting import read_task
from private_client_graph.research.retained_inputs import value_digest
from tools.rsi_observatory_execution import project_execution
from tools.rsi_observatory_records import CampaignRecords, project_campaign

POLL_SECONDS = 15
ACTIVITY_WINDOW = timedelta(minutes=15)
CAMPAIGN_LOCATIONS = (
    "rsi-*/live-task.json",
    "rsi-*/study/live-task.json",
    "rsi-*/*/study/live-task.json",
)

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


@dataclass(frozen=True)
class _Study:
    root: Path
    ledger: Path
    started: datetime
    deadline: datetime
    budget: Budget
    campaign: bool
    grant: str
    baseline: str | None

    @property
    def journal(self) -> Path:
        return self.ledger / "coordinator"


def observe(root: Path, receipt_summary: Path | None = None) -> PublicTelemetry:
    return _snapshot(_read_study(root), datetime.now(timezone.utc), receipt_summary)


@dataclass
class WatchState:
    started_at: datetime
    registered_root: Path | None = None
    current: Path | None = None
    published_closures: set[Path] = field(default_factory=set)

    def acknowledge(self, root: Path, snapshot: PublicTelemetry) -> None:
        self.current = root if snapshot.state == "open" else None
        if snapshot.state == "closed":
            self.published_closures.add(root)


def next_publication(runs: Path, watch: WatchState, now: datetime) -> tuple[Path, PublicTelemetry] | None:
    """Follow a live campaign and relay sealed closures independently of activity."""
    if watch.current is not None:
        study = _possible_study(watch.current)
        if study and (_terminal_at(study, now) is not None or _has_activity(study, now)):
            return study.root, _snapshot(study, now)

    registered = watch.registered_root
    roots = _watch_roots(runs)
    if registered is not None and registered not in watch.published_closures:
        roots = iter((registered,))
    open_studies = []
    closures = []
    for root in roots:
        study = _possible_study(root)
        if study is None or study.root in watch.published_closures:
            continue
        terminal = _terminal_at(study, now)
        if terminal is not None:
            if terminal >= watch.started_at or study.root == watch.registered_root:
                closures.append((terminal, str(study.root), study))
        elif _has_activity(study, now) or (study.baseline and study.root == registered and (
            study.started <= now and any((study.ledger / "reservations").glob("*.json"))
        )):
            open_studies.append(study)

    if closures:
        _, _, study = min(closures, key=lambda entry: (entry[0], entry[1]))
        snapshot = _snapshot(study, now)
        return (study.root, snapshot) if snapshot.state == "closed" else None
    if open_studies:
        study = max(open_studies, key=lambda item: (item.started, str(item.root)))
        snapshot = _snapshot(study, now)
        return (study.root, snapshot) if snapshot.state == "open" else None
    if watch.current and (study := _possible_study(watch.current)) and study.baseline:
        return study.root, _snapshot(study, now)
    return None


def _watch_roots(runs: Path) -> Iterator[Path]:
    for pattern in CAMPAIGN_LOCATIONS:
        for registry in runs.glob(pattern):
            root = registry.parent
            if root.resolve() == root:
                yield root


def _terminal_at(study: _Study, now: datetime) -> datetime | None:
    terminal = study.journal / "terminal.json"
    if not terminal.is_file() or terminal.is_symlink():
        return None
    closed_at = datetime.fromtimestamp(terminal.stat().st_mtime, timezone.utc)
    return closed_at if study.started <= closed_at <= now else None


def _read_study(root: Path) -> _Study:
    root = root.resolve(strict=True)
    metadata = root.stat()
    if not root.is_dir() or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError("Expected an owner-only RSI study root")
    ledger = Path(read_task(root)["ledger"])
    grant_path = ledger / "coordinator" / "grant.json"
    if grant_path.resolve(strict=True) != grant_path:
        raise ValueError("Study grant must reside in its original ledger")
    grant = json.loads(grant_path.read_bytes())
    plan = grant["plan"]
    if value_digest(plan) != grant["digest"]:
        raise ValueError("Study grant does not match its recorded digest")
    spec = plan["spec"]
    policy = spec.get("rsi_study")
    if not isinstance(policy, dict):
        raise ValueError("Select an RSI study")
    live = policy.get("live")
    campaign = live.get("campaign") if isinstance(live, dict) else None
    if campaign and Path(campaign["root"]) != root:
        raise ValueError("RSI campaign is outside its approved study root")
    started = datetime.fromisoformat(grant["authorized_at"])
    deadline = datetime.fromisoformat(grant.get("dispatch_deadline") or spec["deadline"])
    if started.utcoffset() is None or deadline.utcoffset() is None:
        raise ValueError("Study timestamps must include time zones")
    return _Study(root, ledger, started, deadline, Budget(attempts=spec["attempts"], usd=spec["max_usd"]),
                  bool(campaign), grant["digest"], policy.get("baseline"))


def _possible_study(root: Path) -> _Study | None:
    try:
        study = _read_study(root)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return study if study.campaign else None


def _has_activity(study: _Study, now: datetime) -> bool:
    if (not study.started <= now < study.deadline or (study.journal / "cancel.json").exists()
            or (study.journal / "terminal.json").exists()):
        return False
    earliest = max(study.started, now - ACTIVITY_WINDOW).timestamp()
    latest = now.timestamp()
    try:
        return any(earliest <= path.stat().st_mtime <= latest
                   for path in (study.ledger / "reservations").glob("*.json")
                   if not path.is_symlink())
    except OSError:
        # A record that changed during observation can be retried on the next poll.
        return False


def _snapshot(study: _Study, observed: datetime, receipt_summary: Path | None = None) -> PublicTelemetry:
    ledger = study.ledger
    directory = study.journal
    events = sorted(sealed_events(directory, observed), key=lambda event: (event.at, event.code))
    terminal = next((event.at for event in events if event.code == "closed"), None)

    # Native capacity rows read immutable holds and settlements. The native
    # status command takes the accounting lock and is unsuitable for polling.
    capacity = list(_capacity_rows(ledger))
    committed_attempts = sum(charge.attempts for _, charge in capacity)
    committed_usd = sum((charge.usd for _, charge in capacity), Decimal(0))
    records = CampaignRecords(study.root, directory, observed)
    execution_events, execution = project_execution(records, terminal=terminal is not None)
    # Resolution from provider and handoff records replaces the generic turn event.
    resolved = {event.at for event in execution_events if event.code.startswith("request_")}
    events = sorted(
        [event for event in events if event.code != "blocked" or event.at not in resolved] + execution_events,
        key=lambda event: (event.at, event.code),
    )
    settlements = records.settlements()
    settled = sum((charge for _, charge in settlements), Decimal(0))
    campaign = project_campaign(records, grant=study.grant, baseline=study.baseline, started=study.started,
                                settlements=settlements) if study.campaign and study.baseline else None
    receipts = json.loads(receipt_summary.read_bytes()) if receipt_summary else {}
    estimate = receipts.get("receipt_estimate_total_usd")
    return PublicTelemetry(
        observed_at=observed, state="closed" if terminal else "open", events=events[-100:], campaign=campaign,
        execution=execution,
        resources=PublicResources(
            elapsed_seconds=max(0, int(((terminal or observed) - study.started).total_seconds())),
            requests=sum(path.is_file() for path in (ledger / "reservations").glob("*.json")),
            remaining_requests=max(0, study.budget.attempts - committed_attempts),
            remaining_usd=max(0, float(study.budget.usd - committed_usd)),
            ledger_usd=float(settled),
            receipt_usd=float(estimate) if estimate is not None else None,
        ),
    )


def _validate_archive_directory(path: Path) -> None:
    directory = path.parent
    metadata = directory.stat()
    if (not directory.is_dir() or directory.resolve(strict=True) != directory
            or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077):
        raise ValueError("Terminal archive requires an existing owner-only operator directory")


def _retain_terminal(path: Path, snapshot: PublicTelemetry) -> None:
    """Retain the first accepted snapshot for this sealed closure."""
    _validate_archive_directory(path)
    closed_at = next((event.at for event in snapshot.events if event.code == "closed"), None)
    if snapshot.state != "closed" or closed_at is None:
        raise ValueError("Expected a terminal Observatory snapshot")
    try:
        write_json_once(path, snapshot.model_dump(mode="json"))
    except FileExistsError:
        if path.is_symlink() or not path.is_file():
            raise ValueError("Terminal archive must be an owner-only regular file") from None
        metadata = path.stat()
        if metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise ValueError("Terminal archive must be an owner-only regular file") from None
        retained = PublicTelemetry.model_validate_json(path.read_bytes())
        if retained.state != "closed" or not any(event.code == "closed" and event.at == closed_at
                                                 for event in retained.events):
            raise ValueError("Terminal archive already contains a different closure") from None
        # The first attempt can link the receipt before a directory sync fails.
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Study root, or the project runs directory with --watch")
    parser.add_argument("url", nargs="?", help="HTTPS application origin")
    parser.add_argument("--receipt-summary", type=Path, help="Optional campaign-local aggregated receipt report")
    parser.add_argument("--watch-from", help="Fixed ISO 8601 cutoff for rediscovering closures after a watcher restart")
    parser.add_argument("--register-root", type=Path, help="Explicitly include a planned campaign in --watch")
    parser.add_argument("--terminal-archive", type=Path, help="Retain the registered study’s accepted terminal snapshot")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--snapshot", action="store_true", help="Print only the sanitized projection, without publishing")
    mode.add_argument("--watch", action="store_true", help="Follow successive live RSI campaigns")
    args = parser.parse_intermixed_args()
    if args.watch and args.receipt_summary:
        parser.error("A receipt summary belongs to one specific study")
    if (args.register_root or args.watch_from) and not args.watch:
        parser.error("--register-root and --watch-from require --watch")
    root = args.root.resolve(strict=True)
    if args.snapshot:
        print(observe(root, args.receipt_summary).model_dump_json())
        return
    if not args.url:
        parser.error("Supply the Observatory HTTPS origin")
    registered = args.register_root.resolve() if args.register_root else None
    if registered is not None and (registered == root or not registered.is_relative_to(root)):
        parser.error("The registered study must be inside the watched directory")
    archive = args.terminal_archive.absolute() if args.terminal_archive else None
    if archive is not None:
        if registered is None:
            parser.error("--terminal-archive requires --register-root")
        operator = root / registered.relative_to(root).parts[0] / "operator"
        if not archive.parent.is_relative_to(operator):
            parser.error("The terminal archive must be in the campaign operator directory")
        try:
            _validate_archive_directory(archive)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    started = datetime.now(timezone.utc)
    if args.watch_from:
        try:
            started = datetime.fromisoformat(args.watch_from)
            if started.utcoffset() is None or started > datetime.now(timezone.utc):
                raise ValueError
        except ValueError:
            parser.error("--watch-from requires a past timestamp with a time zone")
    watch = WatchState(started, registered)
    origin = urlsplit(args.url)
    if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password
            or origin.path not in ("", "/") or origin.query or origin.fragment):
        parser.error("Supply an HTTPS origin")
    token = os.getenv("PCG_OBSERVATORY_PUBLISH_TOKEN", "")
    if len(token) < 32:
        parser.error("Set PCG_OBSERVATORY_PUBLISH_TOKEN")
    with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
        endpoint = f"{args.url.rstrip('/')}/api/observatory/live"
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        pending_archive: tuple[Path, Path, PublicTelemetry] | None = None
        while True:
            try:
                if pending_archive is not None:
                    archive_path, study_root, snapshot = pending_archive
                    _retain_terminal(archive_path, snapshot)
                    watch.acknowledge(study_root, snapshot)
                    pending_archive = None
                else:
                    update = (next_publication(root, watch, datetime.now(timezone.utc)) if args.watch
                              else (root, observe(root, args.receipt_summary)))
                    if update is not None:
                        study_root, snapshot = update
                        exclude = {"campaign"} if snapshot.campaign is None else None
                        client.put(endpoint, headers=headers, content=snapshot.model_dump_json(exclude=exclude)).raise_for_status()
                        if archive is not None and study_root == registered and snapshot.state == "closed":
                            pending_archive = archive, study_root, snapshot
                            continue
                        if args.watch:
                            watch.acknowledge(study_root, snapshot)
                        if args.once or (not args.watch and snapshot.state == "closed"):
                            return
            except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError):
                if args.once:
                    raise SystemExit("No telemetry published")
                if pending_archive is None:
                    print("Telemetry update skipped", flush=True)
                else:
                    print("Accepted terminal snapshot archive pending", flush=True)
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
