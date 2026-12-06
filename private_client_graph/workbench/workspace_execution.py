"""Persistent-workspace commands using the existing local execution safeguards."""
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

from private_client_graph.persistence.database import database_engine
from .benchmark_v4 import default_benchmark_draft
from .approval import authorize
from .execution_contracts import Command, FrozenPlan, LiveApproval, Preview, RunStatus
from .judging_recovery import (
    AdditionalJudgingApproval, AdditionalJudgingReview, AdditionalJudgingStart,
    review_additional_judging, start_additional_judging,
)
from .planning import open_executable, require_live
from .run_archive import archive_run
from .run_planning import copy_run_draft, freeze_run, preview_run
from .supervisor import command_lock, latest_event, start, stop
from .workspace_api import PREFIX
from .workspace_contracts import (CopyRunDraft, CreateExperiment, DraftUpdate, FreezeRun,
                                 RunConfiguration, RunDraft, WorkspaceDetail, RunAuthorization)
from .workspace_index import rebuild_workspaces
from .workspaces import create_experiment, read_experiment, update_draft


def prepare_authorization(root: Path, identity: str, approval: LiveApproval, origin: str) -> None:
    with command_lock(root):
        bundle, frozen = open_executable(root, identity)
        require_live(root)
        if frozen.preview.evidence_call_maximum is not None:
            raise ValueError('Authorize and start a unified Run in one action')
        if bundle.plan.kind != 'live_experiment':
            raise ValueError('Only live Runs require provider authorization')
        permitted = ('stopped', 'interrupted', 'failed') if approval.continuation else ('frozen',)
        if latest_event(bundle)['state'] not in permitted:
            raise ValueError('Authorization requires a frozen Run or explicit continuation')
        authorize(bundle, frozen, approval, origin)


def start_run(root: Path, identity: str, command: Command, *, continuation: bool = False,
              origin: str) -> RunStatus:
    bundle, frozen = open_executable(root, identity)
    approval = None
    if continuation and frozen.preview.evidence_call_maximum is not None:
        return start(root, identity, command, continuation=True, origin=origin, resume_unified=True)
    if bundle.plan.kind == 'live_experiment':
        record = json.loads((bundle.path / 'authorizations' / f'{command.request_id}.json').read_text())
        approval = LiveApproval.model_validate(record['request'])
        if approval.continuation != continuation or record['origin'] != origin:
            raise ValueError('Start does not match the authorized invocation')
    return start(root, identity, command, continuation=continuation, approval=approval,
                 origin=origin, preauthorized=approval is not None)


def mount_workspace_commands(app: FastAPI, root: Path) -> None:
    def refresh():
        rebuild_workspaces(database_engine(), root)

    def writable(experiment_id: str) -> WorkspaceDetail:
        workspace = read_experiment(root, experiment_id)
        if workspace.read_only_import:
            raise HTTPException(405, 'Imported Benchmark workspaces are read-only.')
        return workspace

    def member(experiment_id: str, identity: str):
        if identity not in writable(experiment_id).run_ids:
            raise ValueError('Run does not belong to this Experiment')

    @app.post(f'{PREFIX}/experiments', response_model=WorkspaceDetail)
    def create(command: CreateExperiment):
        result = create_experiment(root, command, initial_draft=default_benchmark_draft(root))
        refresh()
        return result

    @app.put(f'{PREFIX}/experiments/{{experiment_id}}/draft', response_model=RunDraft)
    def draft(experiment_id: str, command: DraftUpdate):
        writable(experiment_id)
        if (command.configuration.retained_run_id
                and command.configuration.retained_experiment_id != experiment_id):
            raise ValueError('Retained inputs must remain in the original Experiment')
        preview_run(command.configuration, root)
        result = update_draft(root, experiment_id, command)
        refresh()
        return result

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/draft/copy', response_model=RunDraft)
    def copy(experiment_id: str, command: CopyRunDraft):
        writable(experiment_id)
        result = copy_run_draft(root, experiment_id, command)
        refresh()
        return result

    @app.post(f'{PREFIX}/preview', response_model=Preview)
    def preview(configuration: RunConfiguration):
        return preview_run(configuration, root)

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/runs', response_model=FrozenPlan)
    def freeze(experiment_id: str, command: FreezeRun):
        writable(experiment_id)
        result = freeze_run(root, experiment_id, command)
        refresh()
        return result

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/runs/{{run_id}}/archive', response_model=WorkspaceDetail)
    def archive(experiment_id: str, run_id: str):
        archive_run(root, experiment_id, run_id)
        refresh()
        return read_experiment(root, experiment_id)

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/runs/{{run_id}}/authorize', response_model=RunAuthorization)
    def approval(experiment_id: str, run_id: str, command: LiveApproval, request: Request):
        member(experiment_id, run_id)
        prepare_authorization(root, run_id, command, request.headers['origin'])
        return RunAuthorization(invocation_id=command.request_id)

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/runs/{{run_id}}/authorize-and-start', response_model=RunStatus)
    def approve_and_start(experiment_id: str, run_id: str, command: LiveApproval, request: Request):
        member(experiment_id, run_id)
        _, frozen = open_executable(root, run_id)
        if command.continuation or frozen.preview.evidence_call_maximum is None:
            raise ValueError('This action requires a unified Benchmark v4 Run')
        return start(root, run_id, Command(request_id=command.request_id, plan_digest=command.plan_digest),
                     continuation=command.continuation, approval=command, origin=request.headers['origin'])

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/runs/{{run_id}}/additional-judging/review',
              response_model=AdditionalJudgingReview)
    def review_judging(experiment_id: str, run_id: str):
        member(experiment_id, run_id)
        return review_additional_judging(root, run_id)

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/runs/{{run_id}}/additional-judging/authorize-and-start',
              response_model=AdditionalJudgingStart)
    def approve_judging(experiment_id: str, run_id: str, command: AdditionalJudgingApproval, request: Request):
        member(experiment_id, run_id)
        start_additional_judging(root, run_id, command, request.headers['origin'])
        return AdditionalJudgingStart(invocation_id=command.request_id)

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/runs/{{run_id}}/start', response_model=RunStatus)
    def begin(experiment_id: str, run_id: str, command: Command, request: Request):
        member(experiment_id, run_id)
        return start_run(root, run_id, command, origin=request.headers['origin'])

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/runs/{{run_id}}/continue', response_model=RunStatus)
    def resume(experiment_id: str, run_id: str, command: Command, request: Request):
        member(experiment_id, run_id)
        return start_run(root, run_id, command, continuation=True, origin=request.headers['origin'])

    @app.post(f'{PREFIX}/experiments/{{experiment_id}}/runs/{{run_id}}/stop', response_model=RunStatus)
    def halt(experiment_id: str, run_id: str, command: Command):
        member(experiment_id, run_id)
        return stop(root, run_id, command)
