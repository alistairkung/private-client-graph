"""Rederive the complete lexical–dense roster in a fresh provider-free process."""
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
from .digests import value_digest
from .lexical_dense_contracts import FrozenLexicalDenseRetrievalPlan
from .lexical_dense_execution import phase_report
from .lexical_dense_run import LexicalDenseTiming, freeze_lexical_dense_retrieval
from .live_accounting import plan_digest
from .run_plan import RunPlan


def replay_lexical_dense_run(bundle: Bundle) -> dict:
    custody = configured_custody()
    if custody is None:
        raise ValueError('Lexical–dense replay requires verified private Benchmark v4 custody')
    started = perf_counter()
    with bundle.execution_lock(read_only=True):
        workload = load_workload(custody)
        plan = require_frozen_plan(bundle, workload)
        if not isinstance(plan.retrieval, FrozenLexicalDenseRetrievalPlan) or plan.run_id is None:
            raise ValueError('Expected a frozen lexical–dense reconciliation Run')
        origin = verify_discovery_origin(bundle, workload)
        if not isinstance(origin, DiscoveryOrigin):
            raise ValueError('Lexical–dense replay requires a verified Discovery origin')
        timings: dict[str, LexicalDenseTiming] = {}
        reproduced = freeze_lexical_dense_retrieval(plan.run_id, origin, plan.settings, timings)
        if reproduced != plan.retrieval:
            raise ValueError('Lexical–dense roster did not exactly rederive in the bound runtime')
        return {'commitment': replay_commitment(bundle, reproduced), 'condition_count': len(reproduced.conditions),
                'timing': phase_report('independent_roster_replay', started, timings)}


def require_fresh_lexical_dense_replay(bundle: Bundle) -> dict:
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not isinstance(plan.retrieval, FrozenLexicalDenseRetrievalPlan):
        raise ValueError('Expected a frozen lexical–dense reconciliation Run')
    environment = {name: os.environ[name] for name in (
        'PATH', 'PCG_BENCHMARK_V4_CUSTODY', 'PCG_DENSE_MODEL_DIR',
    ) if name in os.environ}
    process = subprocess.run(
        [sys.executable, '-m', __name__, str(bundle.path.resolve())], cwd=Path(__file__).resolve().parents[2],
        env=environment, capture_output=True, text=True, check=False)
    if process.returncode:
        raise ValueError('Independent provider-free lexical–dense replay failed in the bound Workbench runtime')
    report = json.loads(process.stdout)
    if report.get('commitment') != replay_commitment(bundle, plan.retrieval) or report.get('condition_count') != 35:
        raise ValueError('Independent lexical–dense roster replay does not match the frozen Run')
    return report


def replay_commitment(bundle: Bundle, frozen: FrozenLexicalDenseRetrievalPlan) -> str:
    return value_digest({'version': 1, 'plan': plan_digest(bundle), 'retrieval': frozen.model_dump(mode='json')})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    print(json.dumps(replay_lexical_dense_run(Bundle.open(parser.parse_args().bundle)), allow_nan=False))
