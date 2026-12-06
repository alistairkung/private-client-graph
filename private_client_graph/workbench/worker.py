"""Sequential worker; live dispatch requires durable invocation authority."""
import json
from functools import partial
import os
import sys
from collections.abc import Callable
from pathlib import Path

from private_client_graph.research.demo import recorded_response
from private_client_graph.research.artifacts import BudgetExceeded, Bundle, checksum, write_json_once
from private_client_graph.research.benchmark_v4_run import graph_stage_complete
from private_client_graph.research.retained_graph_plan import RetainedGraphPlan
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.runner import execute
from .planning import open_executable, require_live
from .supervisor import command_lock, event
from .tracing import workbench_tracing


def run(root: Path, identity: str, invocation: str, parent: int) -> None:
    path = root / identity
    request = path / 'commands' / f'{invocation}.json'
    command = json.loads(request.read_text()) if request.is_file() else {}
    if 'additional_judging' in command:
        bundle = Bundle.open(path)
    else:
        bundle, plan = open_executable(root, identity)
    def should_stop() -> bool:
        return (bundle.path / 'stops' / f'{invocation}.json').exists() or os.getppid() != parent
    try:
        if 'additional_judging' in command:
            from .judging_recovery import execute_additional_judging

            evaluation = execute_additional_judging(root, identity, command, should_stop)
            state, message = (_evaluation_outcome(evaluation) if evaluation is not None
                              else ('stopped', 'Additional judging paused before the next attempt.'))
        elif isinstance(bundle.plan, RetainedGraphPlan):
            state, message = _execute_hybrid(root, bundle, invocation, should_stop)
        else:
            state, message = _execute_standard(root, bundle, invocation, plan.preview.invocation_cap, should_stop)
    except BudgetExceeded as error:
        state, message = 'stopped', str(error)
    except Exception as error:
        state, message = 'failed', f'Execution stopped: {type(error).__name__}. Inspect retained artifacts.'
    _finish(root, bundle, state, message, invocation)


def _execute_standard(root: Path, bundle: Bundle, invocation: str, invocation_cap: int,
                      should_stop: Callable[[], bool]) -> tuple[str, str]:
    records = json.loads((bundle.path / 'recorded-responses.json').read_text())
    live = bundle.plan.kind == 'live_experiment'
    provider = partial(recorded_response, records=records)
    stage = bundle.plan.evidence_stage if isinstance(bundle.plan, RunPlan) else None
    if live:
        require_live(root)
        command = json.loads((bundle.path / 'commands' / f'{invocation}.json').read_text())
        bundle.authorization_id = command.get('authorization_id', invocation)
        from private_client_graph.research.provider import invoke_deepseek
        provider = partial(invoke_deepseek, api_key=os.getenv('DEEPSEEK_API_KEY', ''),
                           max_output_tokens=(2048 if isinstance(bundle.plan, RunPlan) and bundle.plan.is_evidence_recovery
                                              else stage.agent_output_tokens if stage else None))
    if not stage or not graph_stage_complete(bundle):
        if stage and stage.derivation_version and any(attempt['status'] == 'uncertain' for attempt in bundle.attempts()):
            return 'stopped', 'Uncertain graph reservations remain charged. Review the retained outcomes.'
        with workbench_tracing(bundle) as tracing:
            session = execute(bundle, provider=provider, live=live, tracing=tracing,
                              max_new_attempts=invocation_cap, should_stop=should_stop)
        if session['stop_reason'] != 'matrix_complete':
            return 'stopped', session['stop_reason']
        if isinstance(bundle.plan, RunPlan) and bundle.plan.unified_benchmark_execution:
            write_json_once(bundle.path / 'graph-complete.json', checksum((bundle.path / 'manifest.json').read_bytes()))
    if stage:
        return _evaluate_evidence(root, bundle, invocation, should_stop)
    return 'complete', 'Execution complete; inspect retained outcomes.'


def _execute_hybrid(root: Path, bundle: Bundle, invocation: str, should_stop: Callable[[], bool]) -> tuple[str, str]:
    from private_client_graph.research.live_accounting import validate_authorization
    from private_client_graph.research.provider import invoke_deepseek
    from .hybrid_execution import execute

    plan = bundle.plan
    assert isinstance(plan, RetainedGraphPlan) and plan.admission is not None
    command = json.loads((bundle.path / 'commands' / f'{invocation}.json').read_text())
    bundle.authorization_id = command.get('authorization_id', invocation)
    grant = validate_authorization(bundle)
    if (command.get('plan_digest') != grant['plan_digest']
            or (bundle.authorization_id == invocation and command.get('approval') != grant['request'])):
        raise ValueError('Worker command differs from the durable Hybrid phase approval')
    provider = partial(invoke_deepseek, api_key=os.getenv('DEEPSEEK_API_KEY', ''),
                       max_output_tokens=plan.admission.output_tokens)
    if plan.evidence_stage and graph_stage_complete(bundle):
        return _evaluate_evidence(root, bundle, invocation, should_stop)
    reason = execute(bundle, provider, should_stop)
    if reason == 'matrix_complete' and plan.evidence_stage:
        write_json_once(bundle.path / 'graph-complete.json', checksum((bundle.path / 'manifest.json').read_bytes()))
        return _evaluate_evidence(root, bundle, invocation, should_stop)
    if reason == 'matrix_complete':
        return 'complete', 'Hybrid graph execution complete. Inspect the retained outcomes.'
    return 'stopped', reason


def _evaluate_evidence(root: Path, bundle: Bundle, invocation: str, should_stop: Callable[[], bool]) -> tuple[str, str]:
    from private_client_graph.research.semantic_evidence.assessment import (
        RELIABLE_SUPPLEMENTARY_DIRECTORY, SUPPLEMENTARY_DIRECTORY, execute_for_run, freeze,
    )
    from private_client_graph.research.semantic_evidence.inputs import extract_inputs
    from private_client_graph.research.semantic_evidence.reporting import report
    from private_client_graph.research.semantic_evidence.store import entry
    from .benchmark_v4 import load_private_workload

    assert isinstance(bundle.plan, (RunPlan, RetainedGraphPlan)) and bundle.plan.evidence_stage
    stage = bundle.plan.evidence_stage
    with command_lock(root):
        if should_stop():
            return 'stopped', 'Evidence assessment paused before the next attempt.'
        event(bundle, 'running', 'Assessing evidence equivalence for the final graphs.', invocation)
    directory = entry(root, bundle.path.name)
    if not directory.exists():
        directory.parent.mkdir(mode=0o700, exist_ok=True)
        external_donors = tuple(Path(path) for path in stage.donor_roots)
        if any(path.resolve() != path or not path.is_dir() or path.stat().st_mode & 0o077 for path in external_donors):
            raise ValueError('Frozen judge custody root changed')
        donors = sorted({
            path.parent for pattern in ('*/plan.json', f'{SUPPLEMENTARY_DIRECTORY}/*/plan.json',
                                        f'{RELIABLE_SUPPLEMENTARY_DIRECTORY}/*/plan.json')
            for path in directory.parent.glob(pattern)
            if path.parent != directory and not path.parent.is_symlink()
        })
        donors = sorted(set(donors) | {
            path.parent for origin in external_donors
            for pattern in ('phases/*/plan.json', 'plans/*/plan.json', 'semantic-evidence/*/plan.json',
                            'semantic-evidence/pair-v2-reliability-v1/*/plan.json')
            for path in origin.glob(pattern) if path.parent != directory and path.resolve() == path
        })
        task_cap = bundle.plan.task_call_cap if isinstance(bundle.plan, RunPlan) else (
            bundle.plan.admission.remainder_task_cap if bundle.plan.admission else 0)
        freeze(directory, extract_inputs(bundle.path, load_private_workload(), version=stage.scorer), task_root=root,
               task_call_ceiling=task_cap, pricing=stage.pricing,
               max_usd=stage.judge_max_usd, run=bundle, donors=donors)
    # The active worker already owns the Workbench slot. Let a concurrent
    # retrieval inspection finish before taking the assessment's exclusive lock.
    if not execute_for_run(bundle, directory, api_key=os.getenv('DEEPSEEK_API_KEY', ''), should_stop=should_stop,
                           wait_for_inspection=True):
        return 'stopped', 'Evidence assessment paused before the next attempt.'
    return _evaluation_outcome(report(directory))


def _evaluation_outcome(evaluation: dict) -> tuple[str, str]:
    if evaluation.get('evaluation_hold'):
        return 'stopped', evaluation['evaluation_hold']['reason']
    state = evaluation['state']
    if state == 'pending':
        return 'failed', 'Evidence assessment has interrupted or unsealed attempts. Reserved attempts will not be retried.'
    if state == 'complete_with_failures' or evaluation.get('warnings'):
        return 'complete', 'Completed with evaluation warnings.'
    return 'complete', 'Evaluation complete.'


def _finish(root: Path, bundle: Bundle, state: str, message: str, invocation: str) -> None:
    with command_lock(root):
        event(bundle, state, message, invocation)
    # Indexing failure cannot erase execution or trigger a retry of the experiment.
    from private_client_graph.persistence.database import database_engine
    from .index import rebuild_index
    rebuild_index(database_engine(), root)


if __name__ == '__main__':
    root, identity, invocation, inherited_lock, parent = sys.argv[1:]
    try:
        run(Path(root), identity, invocation, int(parent))
    finally:
        os.close(int(inherited_lock))
