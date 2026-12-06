"""Single local subprocess, durable commands and explicit restart reconciliation."""
import fcntl
import json
import os
import subprocess
import sys
from threading import Thread
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, TextIO
from uuid import uuid4

from private_client_graph.research.artifacts import Bundle, utc_now, write_json_once
from private_client_graph.research.runner import validate_execution, validate_environment
from private_client_graph.research.retained_graph_plan import RetainedGraphPlan
from private_client_graph.research.run_plan import RunPlan
from .evidence import digest_text
from .execution_contracts import Command, FrozenPlan, LiveApproval, RunStatus
from .planning import open_executable, live_budget, require_live
from .approval import authorize, recover_unified_approval
from .run_lifecycle import latest_event as latest_event


def event(bundle: Bundle, state: str, message: str, invocation: str) -> None:
    write_json_once(bundle.path / 'lifecycle' / f'{uuid4().hex}.json',
        {'at': utc_now(), 'state': state, 'message': message, 'invocation': invocation})


@contextmanager
def command_lock(root: Path) -> Iterator[None]:
    root.mkdir(parents=True, exist_ok=True)
    with (root / '.commands.lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def active_lock(root: Path) -> TextIO | None:
    stream = (root / '.active.lock').open('a')
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        stream.close()
        return None
    return stream


def _active_plan(root: Path) -> str | None:
    lock = active_lock(root)
    if lock is not None:
        lock.close()
        return None
    record = root / '.active.json'
    return json.loads(record.read_text())['plan_id'] if record.exists() else None


def status(root: Path, identity: str) -> RunStatus:
    with command_lock(root):
        return _status(root, identity)


def _status(root: Path, identity: str, executable: tuple[Bundle, FrozenPlan] | None = None) -> RunStatus:
    bundle, plan = executable or open_executable(root, identity)
    latest = _reconciled_event(bundle)
    active = _active_plan(root)
    if latest['state'] in ('running', 'stopping') and active != identity:
        event(bundle, 'interrupted', 'Execution did not resume. Review remaining work before explicit continuation.', latest['invocation'])
        latest = latest_event(bundle)
    if bundle.plan.kind == 'live_experiment':
        from private_client_graph.research.live_accounting import recover_reservations
        recover_reservations(bundle)
    attempts = bundle.attempts()
    current_work = None
    if latest['state'] in ('running', 'stopping'):
        pending = [attempt for attempt in attempts if attempt['status'] == 'uncertain']
        current_work = max(pending, key=lambda attempt: attempt['started_at'])['attempt_id'] if pending else 'Processing frozen inputs and results'
    eligible = plan.preview.eligible_resolution_inputs
    skipped = plan.preview.planned_observations - eligible if eligible is not None and latest['state'] != 'frozen' else 0
    maximum = plan.preview.total_call_maximum
    if maximum is None:
        maximum = eligible if eligible is not None else plan.preview.matrix_call_maximum
    return RunStatus(plan=plan, state=latest['state'], message=latest['message'],
        completed_observations=len(bundle.results()) + skipped, planned_observations=plan.preview.planned_observations,
        attempts=len(attempts), uncertain_attempts=sum(a['status'] == 'uncertain' for a in attempts),
        remaining_attempts=0 if latest['state'] == 'complete' else max(0, maximum - len(attempts)),
        result_id=digest_text(identity), active_plan_id=active, current_work=current_work,
        task_budget=live_budget(root) if bundle.plan.kind == 'live_experiment' else None)


def start(root: Path, identity: str, command: Command, *, continuation: bool = False,
          approval: LiveApproval | None = None, origin: str = '', preauthorized: bool = False,
          resume_unified: bool = False) -> RunStatus:
    with command_lock(root):
        bundle, plan = open_executable(root, identity)
        if command.plan_digest != plan.digest:
            raise ValueError('Command does not match the frozen plan digest')
        validate_environment(bundle)
        live = bundle.plan.kind == 'live_experiment'
        if approval is not None and not live:
            raise ValueError('Live approval requires a live plan')
        unified = _unified(bundle)
        if unified and continuation and (not resume_unified or approval is not None):
            raise ValueError('Unified Run continuation uses the original approval')
        if approval is not None and approval.continuation != continuation:
            raise ValueError('Approval does not match execution or continuation')
        if approval is not None and (approval.request_id != command.request_id or approval.plan_digest != command.plan_digest):
            raise ValueError('Approval does not match the submitted command')
        if unified and approval is not None:
            approval = recover_unified_approval(bundle, approval, origin)
            command = Command(request_id=approval.request_id, plan_digest=approval.plan_digest)
        authorization_id = command.request_id
        if resume_unified:
            authorization_id = _original_approval(bundle, origin)
        if live:
            require_live(root)
            if approval is None and not resume_unified:
                raise ValueError('Explicit live approval is required')
        request = bundle.path / 'commands' / f'{command.request_id}.json'
        value = {**command.model_dump(), 'continuation': continuation}
        if approval is not None:
            value['approval'] = approval.model_dump()
        if resume_unified:
            value['authorization_id'] = authorization_id
        if request.exists():
            if json.loads(request.read_text()) != value:
                raise ValueError('Idempotency key was already used for another command')
            return _status(root, identity)
        if preauthorized and approval is not None:
            if live_budget(root).used != approval.expected_task_usage:
                raise ValueError('Task budget changed after authorization; review a new approval')
        current = _status(root, identity)
        permitted = ('stopped', 'interrupted', 'failed') if continuation else ('frozen',)
        if current.state not in permitted:
            raise ValueError('This lifecycle requires explicit continuation or is already complete')
        lock = active_lock(root)
        if lock is None:
            raise ValueError(f'Another experiment is active: {current.active_plan_id}')
        try:
            if approval is not None:
                authorize(bundle, plan, approval, origin)
            if live:
                bundle.authorization_id = authorization_id
            write_json_once(request, value)
            if isinstance(bundle.plan, RetainedGraphPlan):
                from private_client_graph.research.live_accounting import validate_authorization
                validate_authorization(bundle)
            else:
                validate_execution(bundle, live=live)
            event(bundle, 'running', 'Executing the Agent Design and constructing graphs.'
                  if plan.preview.evidence_call_maximum else 'Running live.' if live else 'Running offline.',
                  command.request_id)
            _launch_worker(root, bundle, identity, command.request_id, lock)
        except Exception:
            if request.exists():
                event(bundle, 'interrupted', 'Worker could not start; explicit continuation required.', command.request_id)
            raise
        finally:
            # Close without LOCK_UN: the child owns the inherited open-file description.
            lock.close()
        return _status(root, identity)


def _unified(bundle: Bundle) -> bool:
    plan = bundle.plan
    if isinstance(plan, RetainedGraphPlan):
        return plan.evidence_stage is not None
    return isinstance(plan, RunPlan) and plan.unified_benchmark_execution


def _original_approval(bundle: Bundle, origin: str) -> str:
    from private_client_graph.research.live_accounting import read_run_authorization

    if not _unified(bundle):
        raise ValueError('Continuation under the original approval requires a unified Run')
    initial = []
    for path in (bundle.path / 'commands').glob('*.json'):
        record = json.loads(path.read_text())
        if record.get('continuation') is False and record.get('approval'):
            initial.append((path.stem, record['approval']))
    if len(initial) != 1:
        raise ValueError('Continuation requires one retained original Run approval')
    invocation, request = initial[0]
    authority = read_run_authorization(bundle, invocation)
    plan = bundle.plan
    ceiling = plan.maximum_attempts + plan.evidence_stage.judge_calls if (
        isinstance(plan, RetainedGraphPlan) and plan.evidence_stage) else plan.max_calls
    if (authority['request'] != request or authority['origin'] != origin
            or not request.get('approved') or authority['invocation_cap'] != ceiling):
        raise ValueError('Continuation does not match the original Run approval')
    return invocation


def stop(root: Path, identity: str, command: Command) -> RunStatus:
    with command_lock(root):
        bundle, plan = _stoppable_run(root, identity)
        if plan.digest != command.plan_digest:
            raise ValueError('Command does not match the frozen plan digest')
        current = _status(root, identity, (bundle, plan))
        if current.state == 'stopping':
            return current
        if current.state != 'running':
            raise ValueError('Only a running experiment can be stopped')
        invocation = latest_event(bundle)['invocation']
        write_json_once(bundle.path / 'stops' / f'{invocation}.json', command.model_dump())
        event(bundle, 'stopping', 'Stopping after the current attempt.', invocation)
        return _status(root, identity, (bundle, plan))


def _stoppable_run(root: Path, identity: str) -> tuple[Bundle, FrozenPlan]:
    if _active_plan(root) == identity and len(identity) == 32 and all(c in '0123456789abcdef' for c in identity):
        bundle = Bundle.open(root / identity)
        invocation = latest_event(bundle)['invocation']
        request = json.loads((bundle.path / 'commands' / f'{invocation}.json').read_text())
        if 'additional_judging' in request:
            # Stopping judgment-only work needs no authority to execute the old graphs.
            return bundle, FrozenPlan.model_validate_json((bundle.path / 'execution.json').read_text())
    return open_executable(root, identity)


def reconcile(root: Path) -> None:
    """Reconcile abandoned commands at startup without dispatching any work."""
    with command_lock(root):
        active = _active_plan(root)
        for authority in root.glob('*/execution.json'):
            try:
                bundle = Bundle.open(authority.parent)
                latest = _reconciled_event(bundle)
                if latest['state'] in ('running', 'stopping') and active != bundle.path.name:
                    event(bundle, 'interrupted', 'Service restarted; explicit continuation required.', latest['invocation'])
            except (OSError, ValueError, KeyError, TypeError):
                # Corrupt artifacts remain inspectable as integrity failures in the read index.
                continue


def _launch_worker(root: Path, bundle: Bundle, identity: str, invocation: str, lock: TextIO) -> None:
    # This hidden pointer is advisory; immutable commands/lifecycle remain authoritative.
    pointer = root / '.active.json'
    temporary = root / '.active.pending'
    temporary.write_text(json.dumps({'plan_id': identity}))
    os.replace(temporary, pointer)
    with (bundle.path / '.worker.log').open('a') as log:
        child = subprocess.Popen([sys.executable, '-m', 'private_client_graph.workbench.worker',
            str(root.resolve()), identity, invocation, str(lock.fileno()), str(os.getpid())],
            pass_fds=(lock.fileno(),), stdout=log, stderr=log, start_new_session=True)
        Thread(target=child.wait, daemon=True).start()


def _reconciled_event(bundle: Bundle) -> dict:
    latest = latest_event(bundle)
    commands = sorted((bundle.path / 'commands').glob('*.json'))
    if latest['state'] == 'frozen' and commands:
        event(bundle, 'interrupted', 'Command publication was interrupted; explicit continuation required.', commands[0].stem)
        return latest_event(bundle)
    return latest
