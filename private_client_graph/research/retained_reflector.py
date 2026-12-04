"""Verify the common published Exact-Edge parent for retained downstream stages."""
import re
from pathlib import Path
from typing import TYPE_CHECKING

from .artifacts import Bundle
from .benchmark_v4_discovery_origin import ReflectionOrigin
from .live_accounting import retained_run_attempts
from .run_plan import RunPlan

if TYPE_CHECKING:
    from .benchmark_v4 import BenchmarkWorkload
    from .benchmark_v4_run import VerifiedV4Run


def load_published_reflector(root: Path, experiment_id: str, run_id: str, workload: 'BenchmarkWorkload'
                             ) -> tuple[Bundle, RunPlan, list[dict], 'VerifiedV4Run']:
    from .benchmark_v4_run import evaluate_retained_run, graph_stage_complete

    if not re.fullmatch(r'[a-f0-9]{32}', run_id):
        raise ValueError('Invalid retained Reflector Run identity')
    path = root / run_id
    if path.is_symlink() or any(item.is_symlink() for item in path.rglob('*')):
        raise ValueError('Retained Reflector Run cannot contain symlinks')
    bundle = Bundle.open(path)
    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or not plan.is_reflection or plan.benchmark_design().label.version != 2
            or plan.experiment_id != experiment_id or plan.run_id != run_id or plan.execution_mode != 'live'
            or not graph_stage_complete(bundle)):
        raise ValueError('Recovery requires a published Exact-Edge Reflector Run in this Experiment')
    attempts, reasons = retained_run_attempts(bundle)
    if reasons:
        raise ValueError('Reflector origin is missing authoritative receipts')
    verified = evaluate_retained_run(bundle, workload, attempts=attempts)
    if (not isinstance(verified.origin, ReflectionOrigin) or verified.evaluation.summary.state != 'complete'
            or len(verified.results) != len(plan.planned_slots)):
        raise ValueError('Recovery requires verified, complete Reflector graph outcomes')

    return bundle, plan, attempts, verified
