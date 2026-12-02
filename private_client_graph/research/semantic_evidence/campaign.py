"""Reconstruct a task's judge connectivity from its original reservations and receipt seals."""
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from private_client_graph.research.artifacts import write_json_once
from private_client_graph.research.evidence_stage import RELIABILITY_POLICY
from private_client_graph.research.live_accounting import task_lock

from .execution_policy import FaultState, ProviderOutcome

if TYPE_CHECKING:
    from .assessment import Plan


@dataclass(frozen=True)
class CampaignHistory:
    faults: FaultState = FaultState()
    stopped_plan: str | None = None


@contextmanager
def dispatch_session(plan: 'Plan', digest: str, task: dict[str, Any]) -> Iterator[FaultState | None]:
    """Serialize policy-enabled assessment phases sharing a task's authority."""
    if plan.reliability_policy is None:
        yield None
        return
    registry = _registry(task)
    registry.mkdir(mode=0o700, exist_ok=True)
    with task_lock(registry):
        record = registry / f'{digest}.json'
        path = str(Path(plan.directory).resolve())
        if record.exists():
            if json.loads(record.read_text()) != path:
                raise ValueError('The campaign plan registration changed.')
        else:
            write_json_once(record, path)
        state = campaign_history(task).faults
        state.require_dispatch()
        yield state


def campaign_history(task: dict[str, Any]) -> CampaignHistory:
    from .assessment import _receipt_path, dispatch_outcome, open_plan, read_receipt, reservation_snapshot

    registry = _registry(task)
    ledger = Path(task['ledger'])
    rows = {path.stem: json.loads(path.read_text()) for path in (ledger / 'reservations').glob('*.json')}
    registered = set()
    attempts: list[tuple[str, str, ProviderOutcome]] = []
    for record in registry.glob('*.json'):
        directory = Path(json.loads(record.read_text()))
        plan, digest, source_task = open_plan(directory)
        if digest != record.stem or source_task != task or plan.reliability_policy != RELIABILITY_POLICY:
            raise ValueError('A campaign registration differs from its frozen plan and task.')
        snapshot = reservation_snapshot(plan, digest, task)
        prefix = (json.loads((plan.ledger_root / plan.inputs.extractor_run / 'manifest.json').read_text())['experiment_id']
                  if plan.run_plan_sha256 else snapshot.authorization)
        for item in plan.payable:
            if item.id not in snapshot.ids:
                if _receipt_path(directory, item).exists():
                    raise ValueError('A retained receipt lacks its reservation. Further dispatch stopped.')
                continue
            if plan.run_plan_sha256:
                identity = f'{prefix}-evidence-{item.id}'
            else:
                identity = f'{snapshot.authorization}-{item.id}'
            started = rows.get(identity)
            if started is None or not _policy_row(started) or identity in registered:
                raise ValueError('A campaign reservation differs from its retained authority.')
            if started != json.loads(_start_record(plan, item.id, started).read_text()):
                raise ValueError('A retained campaign start differs from the task reservation.')
            registered.add(identity)
            receipt = read_receipt(directory, plan, item, snapshot)
            if receipt is None:
                if _receipt_path(directory, item).exists():
                    raise ValueError('A retained receipt lacks its completion seal. Further dispatch stopped.')
                continue
            started_at = started.get('started_at') or started['created_at']
            attempts.append((started_at, digest, dispatch_outcome(plan, receipt)))
    if registered != {identity for identity, row in rows.items() if _policy_row(row)}:
        raise ValueError('A campaign reservation is missing its plan registration.')
    faults = FaultState()
    for _, digest, outcome in sorted(attempts, key=lambda entry: entry[0]):
        faults = faults.advance(outcome)
        if faults.stop:
            return CampaignHistory(faults, digest)
    return CampaignHistory(faults)


def campaign_stop(task: dict[str, Any], digest: str) -> str | None:
    try:
        stream = (_registry(task) / '.lock').open('rb')
    except FileNotFoundError:
        return None
    with stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        history = campaign_history(task)
    return history.faults.stop if history.stopped_plan == digest else None


def _start_record(plan: 'Plan', comparison_id: str, row: dict) -> Path:
    if plan.run_plan_sha256:
        return plan.ledger_root / plan.inputs.extractor_run / 'attempts' / f'evidence-{comparison_id}.started.json'
    return (plan.ledger_root / 'external-invocations' / row['authorization'] / 'attempts'
            / f'{comparison_id}.started.json')


def _policy_row(row: dict) -> bool:
    return (row.get('request', {}).get('reliability_policy') == RELIABILITY_POLICY
            or row.get('purpose', '').endswith(f' {RELIABILITY_POLICY}'))


def _registry(task: dict[str, Any]) -> Path:
    return Path(task['ledger']) / RELIABILITY_POLICY
