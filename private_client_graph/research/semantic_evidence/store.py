"""Locate original and supplementary assessments beside private Run artifacts."""
import json
import re
from pathlib import Path

from private_client_graph.research.artifacts import Bundle, write_json_once
from private_client_graph.research.live_accounting import initialize_task, read_task, task_lock

from .assessment import RELIABLE_SUPPLEMENTARY_DIRECTORY, SUPPLEMENTARY_DIRECTORY, open_plan
from .inputs import verify_run_manifest

TASK_LABEL = 'Semantic Evidence provider accounting'


def task_root(root: Path) -> Path:
    return root / 'semantic-evidence'


def initialize(root: Path) -> dict:
    root = root.resolve()
    if not root.is_dir() or root.stat().st_mode & 0o077:
        raise ValueError('Semantic Evidence requires the private Research artifact directory')
    directory = task_root(root)
    directory.mkdir(mode=0o700, exist_ok=True)
    with task_lock(directory):
        if (directory / 'live-task.json').exists():
            return read_task(directory)
        existing = list((directory / 'task-ledgers').glob('live-*'))
        if not existing:
            return initialize_task(directory, TASK_LABEL)
        return _recover_task_registration(directory, existing)


def _recover_task_registration(directory: Path, candidates: list[Path]) -> dict:
    if len(candidates) != 1 or (directory / 'external-invocations').exists():
        raise ValueError('The Semantic Evidence task registry is incomplete; restore it from custody')
    ledger, = candidates
    if set(path.name for path in ledger.iterdir()) != {'task.json'}:
        raise ValueError('The Semantic Evidence task registry has retained state; restore it from custody')
    record = json.loads((ledger / 'task.json').read_text())
    if (record.get('version') != 1 or record.get('label') != TASK_LABEL or record.get('task_id') != ledger.name
            or record.get('root') != str(directory) or record.get('ledger') != str(ledger)):
        raise ValueError('The incomplete Semantic Evidence task record does not match its original location')
    write_json_once(directory / 'live-task.json', record)
    return read_task(directory)


def entry(root: Path, run_id: str, *, supplementary: bool = False, reliability: bool = False) -> Path:
    if not re.fullmatch(r'[a-f0-9]{32}', run_id):
        raise ValueError('Invalid Benchmark v4 Run ID')
    directory = task_root(root)
    if supplementary:
        directory /= RELIABLE_SUPPLEMENTARY_DIRECTORY if reliability else SUPPLEMENTARY_DIRECTORY
    return directory / run_id


def find(root: Path, run_id: str, *, supplementary: bool = False, legacy_pair: bool = False) -> Path | None:
    directory = entry(root, run_id, supplementary=supplementary, reliability=not legacy_pair)
    if supplementary and not legacy_pair and not directory.exists():
        directory = entry(root, run_id, supplementary=True)
    if not (directory / 'plan.json').is_file() or not (directory / 'plan-sha256.json').is_file():
        return None
    plan, _, _ = open_plan(directory)
    run = root / run_id
    if not (plan.matched_prompt_sha256 or plan.historical_plan_sha256):
        Bundle.open(run)
    verify_run_manifest(run, plan.inputs)
    return directory


def require(root: Path, run_id: str, *, supplementary: bool = False) -> Path:
    path = find(root, run_id, supplementary=supplementary)
    if path is None:
        raise ValueError(f'No Semantic Evidence assessment for Run {run_id}')
    return path
