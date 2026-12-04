"""Read old retrieval Runs through an operator-configured, provider-free verifier."""
from collections.abc import Sequence
import json
import os
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING

from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.retrieval_execution import verify_registered_binding
from private_client_graph.research.run_plan import RunPlan
from .artifacts import artifact_digest

if TYPE_CHECKING:
    from .run_inspection import RunDetail

_UNAVAILABLE = 'Exact historical retrieval replay is unavailable. Sealed canonical results remain in the architecture leaderboard.'
_RUNTIME_UNAVAILABLE = 78
_READ = """
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd()))
from private_client_graph.research.artifacts import Bundle
from private_client_graph.workbench.artifacts import artifact_digest
try:
    from private_client_graph.research.retrieval_execution import verify_registered_binding
except ModuleNotFoundError as error:
    if error.name != 'private_client_graph.research.retrieval_execution':
        raise
    from private_client_graph.research.retrieval_run import verify_retrieval_binding as verify_registered_binding

view, root, run_id, experiment, conditions = sys.argv[1:]
root = Path(root)
bundle = Bundle.open(root / run_id)
try:
    verify_registered_binding(bundle.plan.retrieval)
except (OSError, ValueError):
    sys.exit(78)
if view == 'detail':
    from types import SimpleNamespace
    from private_client_graph.workbench import run_inspection
    from private_client_graph.workbench.workspaces import experiment_path, read_record, run_is_archived

    def selected_experiment(request_root, identity):
        if request_root != root or identity != experiment:
            raise ValueError('Historical reads are scoped to one verified Run')
        path = experiment_path(root, identity)
        workspace = read_record(path / 'workspace.json')
        membership = read_record(path / 'runs' / f'{run_id}.json')
        if (workspace['schema_version'] != 1 or workspace['id'] != identity
                or membership['experiment_id'] != identity or membership['run_id'] != run_id
                or run_is_archived(root, identity, run_id)):
            raise ValueError('Historical Run membership differs from the selected workspace')
        return SimpleNamespace(run_ids=[run_id])

    # The current Workbench validates the full workspace. The archived reader only needs membership;
    # its old draft parser cannot recognise newer Agent Designs in the append-only draft history.
    run_inspection.read_experiment = selected_experiment
    print(run_inspection.read_run(root, experiment, run_id).model_dump_json())
elif view == 'diagnostics':
    from private_client_graph.research.benchmark_v4 import configured_custody, load_workload
    from private_client_graph.research.retrieval_diagnostics import diagnose_condition
    workload = load_workload(configured_custody())
    rows = {condition: diagnose_condition(bundle, workload, condition) for condition in json.loads(conditions)}
    print(json.dumps({'digest': artifact_digest(bundle.path), 'rows': rows}, allow_nan=False))
else:
    raise ValueError('Unknown historical replay view')
"""


class HistoricalReplayUnavailable(ValueError):
    def __init__(self) -> None:
        super().__init__(_UNAVAILABLE)


def read_historical_run(bundle: Bundle, experiment_id: str, digest: str) -> 'RunDetail | None':
    if not _needs_original_verifier(bundle):
        return None
    from .run_inspection import RunDetail

    detail = RunDetail.model_validate_json(_read_original(bundle, 'detail', experiment_id))
    if (detail.id != bundle.path.name or detail.experiment_id != experiment_id
            or detail.artifact_digest != digest or artifact_digest(bundle.path) != digest):
        raise ValueError('Historical inspection differs from the frozen Run or its current artifacts')
    return detail.model_copy(update={'can_archive': False})


def read_historical_diagnostics(bundle: Bundle, condition_ids: Sequence[str]) -> dict[str, dict] | None:
    if not _needs_original_verifier(bundle):
        return None
    assert isinstance(bundle.plan, RunPlan) and bundle.plan.retrieval is not None
    digest = artifact_digest(bundle.path)
    record = json.loads(_read_original(bundle, 'diagnostics', bundle.plan.experiment_id or '', condition_ids))
    rows = record['rows']
    if (record['digest'] != digest or artifact_digest(bundle.path) != digest or set(rows) != set(condition_ids)
            or any(rows[condition]['receipt_sha256'] != bundle.plan.retrieval.conditions[condition].receipt_sha256
                   for condition in condition_ids)):
        raise ValueError('Historical diagnostics differ from the sealed retrieval receipts')
    return rows


def _needs_original_verifier(bundle: Bundle) -> bool:
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or plan.retrieval is None:
        return False
    try:
        verify_registered_binding(plan.retrieval)
    except (OSError, ValueError):
        return True
    return False


def _read_original(bundle: Bundle, view: str, experiment: str, conditions: Sequence[str] = ()) -> str:
    plan = bundle.plan
    lexical_dense = isinstance(plan, RunPlan) and plan.is_lexical_dense_reconciliation
    prefix = 'PCG_HISTORICAL_LEXICAL_DENSE' if lexical_dense else 'PCG_HISTORICAL_RETRIEVAL'
    checkout = Path(os.getenv(f'{prefix}_CHECKOUT', ''))
    interpreter = Path(os.getenv(f'{prefix}_PYTHON', ''))
    if not (checkout.is_absolute() and checkout.is_dir() and interpreter.is_absolute() and interpreter.is_file()):
        raise HistoricalReplayUnavailable()
    environment = {name: os.environ[name] for name in ('PATH', 'PCG_BENCHMARK_V4_CUSTODY', 'PCG_DENSE_MODEL_DIR')
                   if name in os.environ}
    try:
        process = subprocess.run(
            [str(interpreter), '-I', '-B', '-c', _READ, view, str(bundle.path.parent.resolve()),
             bundle.path.name, experiment, json.dumps(list(conditions))],
            cwd=checkout, env=environment, capture_output=True, text=True, check=False, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise HistoricalReplayUnavailable() from error
    if process.returncode == _RUNTIME_UNAVAILABLE:
        raise HistoricalReplayUnavailable()
    if process.returncode != 0:
        raise ValueError('Historical retrieval integrity verification failed in the configured original verifier')
    return process.stdout
