"""Read approved, frozen v4 artifacts through the native evaluator."""

from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING

from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v4 import configured_custody, load_workload
from private_client_graph.research.benchmark_v4_run import evaluate_retained_run
from private_client_graph.research.live_accounting import retained_run_attempts
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.workbench.artifacts import artifact_digest
from private_client_graph.workbench.benchmark_contracts import BenchmarkRun

if TYPE_CHECKING:
    from .authority import HistoricalRun


def _check_private(path: Path) -> None:
    if not path.is_dir() or path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError('Approved historical artifacts require existing owner-only custody')


def inspect_retained_history(approved: 'HistoricalRun', condition: str = '') -> dict:
    _check_private(approved.root)
    if approved.custody is not None:
        _check_private(approved.custody)
    path = approved.root / approved.run_id
    if path.is_symlink() or artifact_digest(path) != approved.artifact:
        raise ValueError('Historical Run differs from its approved artifact commitment')
    bundle = Bundle.open(path)
    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or not plan.benchmark_v4_sha256
        or plan.experiment_id != approved.experiment_id or plan.run_id != approved.run_id
        or bundle.manifest['provenance'].get('git_sha') != approved.revision):
        raise ValueError('Historical Run does not match the approved Benchmark v4 identity')
    if plan.kind != 'live_experiment':
        raise ValueError('Approved matched history requires retained live development observations')

    custody = approved.custody or configured_custody()
    if custody is None:
        raise ValueError('Approved historical Run requires verified Benchmark v4 reference custody')
    workload = load_workload(custody)
    attempts, accounting_warnings = retained_run_attempts(bundle)
    if accounting_warnings:
        raise ValueError('Historical Run has incomplete attempt custody')
    retained = evaluate_retained_run(bundle, workload, attempts=attempts)
    mixed = retained.evaluation
    if mixed.summary.state != 'complete':
        raise ValueError('Approved historical Run must be settled')
    qualified = BenchmarkRun.from_protocol(mixed.qualified, workload.qualified,
                                           workload.family_details, retained.results, include_coverage=True)
    if qualified.scope_identity != approved.scope or artifact_digest(path) != approved.artifact:
        raise ValueError('Historical Run does not match its approved scope and artifact')

    result = approved.model_dump(mode='json', exclude={'root', 'custody'})
    result['design'] = plan.benchmark_design().label.model_dump(mode='json')
    result['parent_run_id'] = plan.retained_discovery_lineage.run_id if plan.retained_discovery_lineage else None
    if not condition:
        return {
            **result,
            'summary': {'state': mixed.summary.state, 'cohort': asdict(qualified.cohort),
                        'family_macro_f1': qualified.family_macro_f1},
            'conditions': [{'condition': row.condition, 'outcome': row.outcome} for row in qualified.observations],
        }
    row = next((item for item in qualified.observations if item.condition == condition), None)
    if row is None:
        raise ValueError('Choose a qualified Condition in the approved historical Run')
    native = retained.results.get(condition)
    diagnostic = row.model_dump(mode='json', exclude={'expected', 'parsed_prediction'})
    if native and native.reflection:
        diagnostic['reflection'] = native.reflection.model_dump(mode='json')
    return {**result, 'condition': row.condition, 'outcome': row.outcome, 'failure': row.failure_detail,
            'diagnostic': diagnostic}
