"""Provider-free, fresh-process verification of a complete frozen dense Run."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

from .artifacts import Bundle
from .benchmark_v4 import configured_custody, load_workload
from .benchmark_v4_discovery_origin import DiscoveryOrigin, verify_discovery_origin
from .benchmark_v4_run import require_frozen_plan
from .dense_contracts import FrozenDenseRetrievalPlan
from .dense_execution import phase_report
from .dense_run import DenseTiming, freeze_dense_retrieval
from .digests import value_digest
from .live_accounting import plan_digest
from .run_plan import RunPlan


def replay_dense_run(bundle: Bundle) -> dict:
    custody = configured_custody()
    if custody is None:
        raise ValueError('Dense replay requires verified private Benchmark v4 custody')
    started = perf_counter()
    with bundle.execution_lock(read_only=True):
        workload = load_workload(custody)
        plan = require_frozen_plan(bundle, workload)
        if not isinstance(plan.retrieval, FrozenDenseRetrievalPlan) or plan.run_id is None:
            raise ValueError('Expected a frozen dense reconciliation Run')
        origin = verify_discovery_origin(bundle, workload)
        if not isinstance(origin, DiscoveryOrigin):
            raise ValueError('Dense replay requires a verified Discovery origin')
        timings: dict[str, DenseTiming] = {}
        reproduced = freeze_dense_retrieval(plan.run_id, origin, plan.settings, timings)
        if reproduced != plan.retrieval:
            raise ValueError('Dense roster did not exactly rederive in the bound runtime')
        return {'commitment': replay_commitment(bundle, reproduced), 'condition_count': len(reproduced.conditions),
                'timing': phase_report('independent_roster_replay', started, timings)}


def require_fresh_dense_replay(bundle: Bundle) -> dict:
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not isinstance(plan.retrieval, FrozenDenseRetrievalPlan):
        raise ValueError('Expected a frozen dense reconciliation Run')
    environment = {name: value for name, value in os.environ.items() if name != 'DEEPSEEK_API_KEY'}
    process = subprocess.run([sys.executable, '-m', __name__, str(bundle.path.resolve())],
                             env=environment, capture_output=True, text=True, check=False)
    if process.returncode:
        raise ValueError('Independent provider-free dense roster replay failed in the bound Workbench runtime')
    report = json.loads(process.stdout)
    if report.get('commitment') != replay_commitment(bundle, plan.retrieval) or report.get('condition_count') != 35:
        raise ValueError('Independent dense roster replay does not match the frozen Run')
    return report


def replay_commitment(bundle: Bundle, frozen: FrozenDenseRetrievalPlan) -> str:
    return value_digest({'version': 1, 'plan': plan_digest(bundle), 'retrieval': frozen.model_dump(mode='json')})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    args = parser.parse_args()
    print(json.dumps(replay_dense_run(Bundle.open(args.bundle)), allow_nan=False))


if __name__ == '__main__':
    main()
