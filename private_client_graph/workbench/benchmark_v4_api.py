"""Local inspection of the installed Benchmark v4 roster."""
from pathlib import Path

from fastapi import FastAPI, HTTPException

from private_client_graph.research.benchmark_v4 import BenchmarkRoster, configured_custody, load_roster
from .benchmark_cost import BenchmarkCostResult, benchmark_cost_result, read_ci_cost_results
from .benchmark_v4 import load_private_workload
from .benchmark_v4_inspection import inspect_frozen_input
from .architecture_baseline_api import mount_architecture_baseline
from .run_inspection import RunObservation
from .semantic_evidence_api import mount_semantic_evidence


def mount_benchmark_v4(app: FastAPI, root: Path, prefix: str) -> bool:
    if configured_custody() is None:
        return False
    if not root.is_absolute() or root.resolve() != root or not root.is_dir() or root.stat().st_mode & 0o077:
        raise ValueError('Benchmark v4 requires a private absolute Research artifact directory')
    mount_semantic_evidence(app, root, prefix)
    mount_architecture_baseline(app)

    from .hybrid_study import HybridStudy, read_hybrid_study

    @app.get(f'{prefix}/benchmark-v4/hybrid-study', response_model=HybridStudy | None)
    def hybrid_study():
        try:
            return read_hybrid_study(root)
        except (ValueError, OSError, KeyError):
            raise HTTPException(409, 'The retained Hybrid study could not be verified.') from None

    @app.get(f'{prefix}/benchmark-v4/cost-results', response_model=list[BenchmarkCostResult])
    def ci_cost_results():
        try:
            return read_ci_cost_results(root)
        except (OSError, ValueError):
            raise HTTPException(409, 'The imported CI Benchmark cost results could not be read.') from None

    @app.get(f'{prefix}/benchmark-v4/cost-results/{{run_id}}', response_model=BenchmarkCostResult)
    def cost_result(run_id: str):
        try:
            return benchmark_cost_result(root, run_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Benchmark Run was not found.') from None
        except (KeyError, OSError, ValueError):
            raise HTTPException(409, 'The Benchmark cost result could not be verified.') from None

    @app.get(f'{prefix}/benchmark-v4', response_model=BenchmarkRoster)
    def roster() -> BenchmarkRoster:
        return load_roster()

    @app.get(f'{prefix}/benchmark-v4/inputs/{{identity}}', response_model=RunObservation)
    def inspect(identity: str) -> RunObservation:
        result = inspect_frozen_input(load_private_workload(), identity)
        if result is None:
            raise HTTPException(404, 'Input is outside the frozen Benchmark v4 roster')
        return result

    return True
