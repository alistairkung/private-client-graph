"""Review and dispatch a held assessment against its retained graph publication."""
import json
import os
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from private_client_graph.research.artifacts import Bundle, write_json_once
from private_client_graph.research.live_accounting import task_state
from private_client_graph.research.rolling_funding import funding_for
from private_client_graph.research.semantic_evidence.assessment import (
    execute, frozen_rates, open_plan, prepare_overflow, reservation_snapshot, upper_cost,
)
from private_client_graph.research.semantic_evidence.reporting import report
from private_client_graph.research.semantic_evidence.store import entry, initialize, task_root
from .execution_contracts import Command
from .planning import require_live
from .supervisor import _launch_worker, active_lock, command_lock, event, latest_event


class AdditionalJudgingReview(BaseModel):
    plan_digest: str
    remaining_attempts: int
    maximum_usd: str


class AdditionalJudgingApproval(Command):
    approved: Literal[True]


class AdditionalJudgingStart(BaseModel):
    invocation_id: str


def review_additional_judging(root: Path, identity: str) -> AdditionalJudgingReview:
    root = root.resolve()
    with command_lock(root):
        require_live(root)
        bundle = Bundle.open(root / identity)
        _require_resumable(bundle)
        directory = entry(root, identity, supplementary=True, reliability=True)
        if not directory.exists():
            original, _, _ = open_plan(entry(root, identity))
            hold = original.evaluation_hold
            if hold is None:
                raise ValueError('This Run has no held semantic judgments')
            task = initialize(root)
            state = task_state(Path(task['ledger']))
            required = len(original.novel)
            rates = frozen_rates(original)
            maximum = Decimal(str(hold['required_maximum_usd']))
            directory.parent.mkdir(mode=0o700, exist_ok=True)
            prepare_overflow(bundle.path, directory, task_root=task_root(root),
                task_call_ceiling=max(state['cap'], state['used'] + required), max_usd=maximum, rates=rates)
        return _review(directory)


def start_additional_judging(root: Path, identity: str, command: Command, origin: str) -> None:
    root = root.resolve()
    with command_lock(root):
        require_live(root)
        bundle = Bundle.open(root / identity)
        request = bundle.path / 'commands' / f'{command.request_id}.json'
        record = {'additional_judging': command.plan_digest, 'origin': origin}
        if request.exists():
            if json.loads(request.read_text()) != record:
                raise ValueError('Idempotency key was already used for another command')
            return
        _require_resumable(bundle)
        if funding_for(bundle) is not None:
            raise ValueError('Additional judging requires the showcase rolling funding authority')
        reviewed = _review(entry(root, identity, supplementary=True, reliability=True))
        if reviewed.plan_digest != command.plan_digest:
            raise ValueError('Approval does not match the reviewed additional judging plan')
        lock = active_lock(root)
        if lock is None:
            raise ValueError('Another Run is active')
        try:
            write_json_once(request, record)
            event(bundle, 'running', 'Assessing outstanding semantic judgments.', command.request_id)
            _launch_worker(root, bundle, identity, command.request_id, lock)
        except Exception:
            if request.exists():
                event(bundle, 'interrupted', 'Additional judging could not start.', command.request_id)
            raise
        finally:
            lock.close()


def execute_additional_judging(root: Path, identity: str, command: dict[str, Any],
                               should_stop: Callable[[], bool]) -> dict | None:
    require_live(root)
    directory = entry(root, identity, supplementary=True, reliability=True)
    plan, digest, _ = open_plan(directory)
    if not plan.supplements_assessment_sha256 or command['additional_judging'] != digest:
        raise ValueError('The command requires the verified overflow assessment')
    completed = execute(directory, approved_digest=digest,
        approval_reference=f"Workbench {command['origin']} {digest}",
        verified_rates=frozen_rates(plan), api_key=os.getenv('DEEPSEEK_API_KEY', ''), should_stop=should_stop)
    return report(directory) if completed else None


def _require_resumable(bundle: Bundle) -> None:
    if latest_event(bundle)['state'] not in ('stopped', 'interrupted', 'failed'):
        raise ValueError('Additional judging requires a stopped or interrupted Run')


def _review(directory: Path) -> AdditionalJudgingReview:
    plan, digest, task = open_plan(directory)
    if not plan.supplements_assessment_sha256:
        raise ValueError('This assessment does not finish a held Workbench Run')
    reserved = reservation_snapshot(plan, digest, task).ids
    remaining = len(plan.payable) - len(reserved)
    if remaining <= 0:
        raise ValueError('This assessment has no unreserved judgments')
    state = task_state(Path(task['ledger']))
    if state['used'] + remaining > plan.task_limit:
        raise ValueError('The prepared assessment has insufficient task allowance')
    return AdditionalJudgingReview(plan_digest=digest, remaining_attempts=remaining,
                                   maximum_usd=str(upper_cost(plan, frozen_rates(plan))))
