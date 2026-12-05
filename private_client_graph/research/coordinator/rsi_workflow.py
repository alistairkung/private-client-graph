"""Run the owner-selected fixed RSI workflow with a private LangGraph checkpoint."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3
import stat

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import CheckpointTuple
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Interrupt
from langsmith import tracing_context

from private_client_graph.research.benchmark_v5.providers import CaseProvider
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record

from .agent import _terminal, coordinator_turn
from .rsi_confirmed import CandidateDiffReview
from .rsi_workflow_campaign import add_campaign, reconcile_promotion
from .rsi_workflow_state import WorkflowBuilder, WorkflowInput, WorkflowState, add_nodes, normal_edge
from .study import Study, study_directory, verify_study


_CHECKPOINT = 'rsi-workflow-v1.sqlite'


def run_workflow(study: Study, reason: CaseProvider, *, candidate_diff_review: CandidateDiffReview | None,
                 resume: bool) -> None:
    """Continue the same grant and operation identities under the Coordinator worker lock."""
    if (study.directory / 'terminal.json').exists():
        return
    if (study.directory / _CHECKPOINT).exists() or (study.directory / 'fixed-baseline' / 'baseline-run.json').exists():
        try:
            report = verify_study(study.root)
            if 'fixed_baseline' in report:
                put_record(study.directory / 'fixed-baseline' / 'baseline-result.json', report['fixed_baseline'])
            reconcile_promotion(study, report)
        except (BlockingIOError, TimeoutError):
            raise
        except (OSError, ValueError, KeyError) as error:
            raise JournalIntegrityError(f'Native RSI custody failed verification: {error}') from error
    # Settle already-published decisions before closing on cancellation or expiry.
    study.check_dispatch()
    config = _config(study.plan.digest, study.plan.spec.attempts)
    with _checkpoint(study.directory, create=True) as saver, tracing_context(enabled=False):
        graph = _workflow(study, reason, candidate_diff_review).compile(checkpointer=saver, name='RSI Improver Harness')
        snapshot = graph.get_state(config)
        if not snapshot.values:
            if resume:
                raise ValueError('This grant has no LangGraph checkpoint to resume')
            payload: WorkflowInput | Command | None = {'grant': study.plan.digest}
        else:
            if snapshot.values.get('grant') != study.plan.digest:
                raise JournalIntegrityError('LangGraph checkpoint differs from the owner grant')
            if not snapshot.next:
                raise JournalIntegrityError('LangGraph stopped without native study closure')
            if snapshot.interrupts and not resume:
                return
            payload = Command(resume=True) if snapshot.interrupts else None
        graph.invoke(payload, config, durability='sync')


def workflow_status(root: Path, grant: str, attempts: int) -> dict:
    """Report checkpoint progress alongside the native status and balances."""
    directory = study_directory(root)
    if not (directory / _CHECKPOINT).exists():
        return {'runner': 'langgraph', 'phase': 'authorized'}
    with _checkpoint(directory, create=False) as saver:
        # Status can race the first run before the saver has initialized its tables.
        schema = saver.conn.execute("SELECT name FROM sqlite_schema WHERE name IN ('checkpoints', 'writes')").fetchall()
        if len(schema) != 2:
            return {'runner': 'langgraph', 'phase': 'authorized'}
        history = list(saver.list(_config(grant, attempts)))
    retained = next((record for record in history if record.config['configurable']['checkpoint_ns'] == ''), None)
    if retained is None:
        return {'runner': 'langgraph', 'phase': 'authorized'}
    active = _active_checkpoint(retained, history[0])
    values = active.checkpoint['channel_values']
    next_nodes = _pending_nodes(active)
    completed = [record.checkpoint['channel_values'].get('phase') for record in reversed(history)
                 if record.metadata.get('source') == 'loop'
                 and not record.checkpoint['channel_values'].get('recovery_phase')]
    pending = [event.value for _, channel, events in retained.pending_writes or ()
               if channel == '__interrupt__' for event in events if isinstance(event, Interrupt)]
    saved_phase = values.get('phase', 'initialization')
    return {'runner': 'langgraph', 'phase': next_nodes[0] if len(next_nodes) == 1 else saved_phase,
            'last_completed_phase': next((phase for phase in reversed(completed) if phase), None),
            'completed_nodes': list(dict.fromkeys(phase for phase in completed if phase)),
            'next_nodes': next_nodes, 'cycle': values.get('cycle'), 'turn': values.get('turn'), 'mode': values.get('mode'),
            'checkpoint': {'id': active.checkpoint['id'], 'saved_at': active.checkpoint['ts'],
                           'state': 'paused' if pending else 'pending' if next_nodes else 'idle'},
            'operator_interrupts': pending}


def _active_checkpoint(root: CheckpointTuple, latest: CheckpointTuple) -> CheckpointTuple:
    if (str(latest.config['configurable']['checkpoint_ns']).startswith('research_team:')
            and 'research_team' in _pending_nodes(root)
            and latest.checkpoint['channel_values'].get('cycle') == root.checkpoint['channel_values'].get('cycle')):
        return latest
    return root


def _pending_nodes(record: CheckpointTuple) -> list[str]:
    # StateGraph 1.2 stores its committed triggers as branch channels. Pending writes
    # belong to tasks in this superstep and can precede promotion of the next checkpoint.
    return sorted(name.removeprefix('branch:to:') for name in record.checkpoint['channel_values']
                  if name.startswith('branch:to:'))


def _workflow(study: Study, reason: CaseProvider, candidate_diff_review: CandidateDiffReview | None):
    policy = study.plan.spec.rsi_study
    assert policy and policy.live
    graph = StateGraph(WorkflowState, input_schema=WorkflowInput)

    def initialize(state: WorkflowState) -> WorkflowState:
        if state['grant'] != study.plan.digest:
            raise JournalIntegrityError('Workflow input differs from the owner grant')
        study.check_dispatch()
        return {'mode': 'verify'}

    def baseline(state: WorkflowState) -> WorkflowState:
        study.check_dispatch()
        study.initial_fixed_baseline()
        return {'mode': 'verify'}

    add_nodes(graph, {'campaign_initialization': initialize, 'baseline_evaluation': baseline},
              recovery='initialization_recovery')
    graph.add_edge(START, 'campaign_initialization')
    normal_edge(graph, 'campaign_initialization', 'baseline_evaluation')
    if policy.live.campaign:
        entry = add_campaign(graph, study, reason)
    elif policy.live.confirmed_execution:
        def confirmed(state: WorkflowState) -> WorkflowState:
            study.check_dispatch()
            study.execute_confirmed_round(candidate_diff_review)
            _terminal(study, 'no_useful_action', 'The separately approved confirmed experiment has settled.')
            return {'mode': 'close'}

        entry = 'confirmed_experiment'
        add_nodes(graph, {entry: confirmed})
        normal_edge(graph, entry, END)
    else:
        entry = _add_single_coordinator(graph, study, reason)
    normal_edge(graph, 'baseline_evaluation', entry)
    return graph


def _add_single_coordinator(graph: WorkflowBuilder, study: Study, reason: CaseProvider) -> str:
    turns = study.directory / 'turns'

    def retained_turns() -> int:
        paths = sorted(turns.glob('*/outcome.json'))
        if any(path.parent.name != f'{index:06d}' for index, path in enumerate(paths)):
            raise JournalIntegrityError('Coordinator turn journal has a gap')
        return len(paths)

    def enter(state: WorkflowState) -> WorkflowState:
        study.initial_recovery_round()
        return {'turn': max(0, retained_turns() - 1), 'mode': 'coordinator_policy'}

    def coordinate(state: WorkflowState) -> WorkflowState:
        index = state['turn']
        count = retained_turns()
        if index < 0 or index not in (count, count - 1):
            raise JournalIntegrityError('Workflow turn differs from the retained Coordinator journal')
        previous = read_record(turns / f'{index - 1:06d}' / 'outcome.json') if index else {}
        coordinator_turn(study, reason, index, previous)
        terminal = (study.directory / 'terminal.json').exists()
        return {'turn': index + 1, 'mode': 'close' if terminal else 'coordinator_policy',
                'route': END if terminal else 'coordinator_turn'}

    add_nodes(graph, {'coordinator_setup': enter, 'coordinator_turn': coordinate})
    normal_edge(graph, 'coordinator_setup', 'coordinator_turn')
    graph.add_conditional_edges('coordinator_turn',
        lambda state: END if state.get('recovery_phase') else state['route'],
        [END, 'coordinator_turn'])
    return 'coordinator_setup'


def _config(grant: str, attempts: int) -> RunnableConfig:
    # A scheduler superstep is independent of provider spend. The ledger protects paid work.
    return {'configurable': {'thread_id': grant}, 'recursion_limit': max(1000, attempts * 4)}


@contextmanager
def _checkpoint(directory: Path, *, create: bool) -> Iterator[SqliteSaver]:
    path = directory / _CHECKPOINT
    if create:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    for file in (path, path.with_name(f'{path.name}-wal'), path.with_name(f'{path.name}-shm')):
        try:
            metadata = file.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise JournalIntegrityError('LangGraph checkpoint requires private owner-controlled files')
    target = f"{path.as_uri()}?mode={'rw' if create else 'ro'}"
    with closing(sqlite3.connect(target, uri=True, check_same_thread=False)) as connection:
        yield SqliteSaver(connection, serde=JsonPlusSerializer(allowed_msgpack_modules=[]))
