"""Schedule the standalone Research Coordinator under its native study grant."""

from pathlib import Path
from typing import Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.managed import RemainingSteps
from langgraph.types import Command, interrupt
from langsmith import tracing_context

from private_client_graph.research.benchmark_v5.providers import CaseProvider
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.progress import ProgressMode

from .agent import coordinator_turn, coordinator_window
from .authority import CapacityError, StudyPlan
from .contracts import RoundRef, Slot
from .outcomes import round_summary
from .standalone_actions import next_actions
from .study import Study, study_status
from .workflow_checkpoint import checkpoint_history, checkpoint_input, checkpoint_status, private_checkpoint
from .workflow_recovery import add_nodes, normal_edge

_CHECKPOINT = 'arh-workflow-v1.sqlite'
_ADVANCE = 'advance'
_EVALUATE = 'paired_evaluation'
_SETTLE = 'settle_case'
_TURN = 'coordinator_turn'
_DECIDE = 'protected_decision'
_CLOSE = 'closure'
_HEADROOM = 'scheduler_pause'
_ROUTES = [_EVALUATE, _SETTLE, _TURN, _DECIDE, _CLOSE, _HEADROOM]


class WorkflowInput(TypedDict):
    grant: str
    revision: str
    profile: Literal['precommitment', 'retained_execution', 'prospective_execution']
    schema_version: int


class WorkflowState(WorkflowInput, total=False):
    turn: int
    phase: str
    mode: ProgressMode
    route: str
    recovery_phase: str
    remaining_steps: RemainingSteps


class ScheduledAction(TypedDict):
    grant: str
    commitment: str
    tool: Literal['await_case', 'evaluate']
    arguments: dict


def run_workflow(study: Study, reason: CaseProvider, *, resume: bool) -> None:
    if _terminal(study):
        return
    plan = study.plan
    profile = plan.spec.standalone_execution
    workflow_profile: Literal['precommitment', 'retained_execution', 'prospective_execution'] = 'retained_execution'
    if plan.spec.precommitment:
        workflow_profile = 'precommitment'
    elif profile and profile.prospective:
        workflow_profile = 'prospective_execution'
    initial: WorkflowInput = {
        'grant': plan.digest, 'revision': plan.revision, 'schema_version': 1, 'profile': workflow_profile,
    }
    config = _config(plan)
    with private_checkpoint(study.directory / _CHECKPOINT, create=True) as saver, tracing_context(enabled=False):
        graph = _workflow(study, reason).compile(checkpointer=saver, name='Autonomous Research Harness')
        snapshot = graph.get_state(config)
        payload = checkpoint_input(snapshot, initial, resume=resume)
        if snapshot.interrupts and not resume:
            study.check_dispatch()
            return
        graph.invoke(payload, config, durability='sync')


def workflow_status(directory: Path, plan: StudyPlan, terminal: dict | None) -> dict:
    history = checkpoint_history(directory / _CHECKPOINT, _config(plan))
    if not history:
        return {'runner': 'langgraph', 'phase': 'terminal' if terminal else 'authorized'}
    status = checkpoint_status(history[0], history[0], history)
    if terminal and status['next_nodes']:
        status['phase'] = 'terminal'
        status['checkpoint']['state'] = 'stopped'
    return status


def _workflow(study: Study, reason: CaseProvider) -> StateGraph[WorkflowState, None, WorkflowInput, WorkflowState]:
    graph = StateGraph(WorkflowState, input_schema=WorkflowInput)

    def initialize(state: WorkflowState) -> dict:
        study.initial_standalone_round()
        return {'turn': 0, 'mode': 'explore'}

    def advance(state: WorkflowState) -> dict:
        if _terminal(study):
            return {'route': _CLOSE, 'mode': 'close'}
        # Leave enough steps to enter this interrupt on every invocation.
        if state['remaining_steps'] <= 3:
            return {'route': _HEADROOM, 'mode': 'recover'}
        return _next_action(study, state)

    def coordinate(state: WorkflowState) -> dict:
        index = state['turn']
        directory = _turn_directory(study, index)
        previous = read_record(_turn_directory(study, index - 1) / 'outcome.json') if index else {}
        coordinator_turn(study, reason, index, previous, completion_only=state['route'] == _DECIDE and state['mode'] == 'close')
        if not (directory / 'outcome.json').is_file():
            raise JournalIntegrityError('Coordinator turn returned without a native outcome')
        return {'turn': index + 1}

    def settle_case(state: WorkflowState) -> dict:
        directory = _turn_directory(study, state['turn'])
        retained = _intent(study.plan, directory)
        action = (Slot.model_validate(retained['arguments']) if retained else
                  study.terminal_case_to_settle(study.standalone_round.round_id))
        if action is None:
            raise JournalIntegrityError('No terminal Case matches the scheduled settlement')
        intent = _record_intent(study, directory, 'await_case', action)
        if _scheduled_outcome_exists(study.directory, directory, intent):
            return {'turn': state['turn'] + 1}
        result = study.case_progress(action)
        if 'disposition' not in result:
            raise JournalIntegrityError('Scheduled Case settlement requires a native terminal result')
        return _record_scheduled_outcome(directory, state, intent, result)

    def evaluate(state: WorkflowState) -> dict:
        directory = _turn_directory(study, state['turn'])
        action = RoundRef(round_id=study.standalone_round.round_id)
        if _intent(study.plan, directory) is None:
            status = study_status(study.root)
            if (not coordinator_window(study, status, state['turn']).execution_fits
                    or next_actions(study, status, closing=False)[1] != ('evaluate',)):
                return {}
        intent = _record_intent(study, directory, 'evaluate', action)
        if _scheduled_outcome_exists(study.directory, directory, intent):
            return {'turn': state['turn'] + 1}
        try:
            result = study.evaluate(action)
        except ValueError as error:
            rejected = _blocked_parent_outcome(study.directory / 'rounds' / action.round_id, intent)
            if isinstance(error, (CapacityError, JournalIntegrityError)) or rejected is None:
                raise
            put_record(directory / 'outcome.json', rejected)
            return {'turn': state['turn'] + 1}
        # Each native continuation can return a partial arm. Keep the same intent
        # and yield to the graph before advancing that exact pair.
        return _record_scheduled_outcome(directory, state, intent, result) if 'verdict' in result else {}

    def close(state: WorkflowState) -> dict:
        if not _terminal(study):
            raise JournalIntegrityError('ARH cannot finish without native closure')
        return {'mode': 'close'}

    def pause_for_headroom(state: WorkflowState) -> Command:
        interrupt({'reason': 'scheduler_headroom', 'phase': _ADVANCE})
        return Command(goto=_ADVANCE)

    add_nodes(graph, {'initialize': initialize, _ADVANCE: advance, _TURN: coordinate, _DECIDE: coordinate,
                      _SETTLE: settle_case, _EVALUATE: evaluate, _CLOSE: close})
    graph.add_node(_HEADROOM, pause_for_headroom, destinations=(_ADVANCE,))
    graph.add_edge(START, 'initialize')
    normal_edge(graph, 'initialize', _ADVANCE)
    graph.add_conditional_edges(_ADVANCE, lambda state: END if state.get('recovery_phase') else state['route'],
                                [*_ROUTES, END])
    for node in (_TURN, _DECIDE, _SETTLE, _EVALUATE):
        normal_edge(graph, node, _ADVANCE)
    normal_edge(graph, _CLOSE, END)
    return graph


def _next_action(study: Study, state: WorkflowState) -> dict:
    index = state['turn']
    directory = _turn_directory(study, index)
    outcomes = sorted((study.directory / 'turns').glob('*/outcome.json'))
    if any(path.parent.name != f'{number:06d}' for number, path in enumerate(outcomes)):
        raise JournalIntegrityError('Coordinator turn journal has a gap')
    if index < 0 or index not in (len(outcomes), len(outcomes) - 1):
        raise JournalIntegrityError('Workflow turn differs from the retained Coordinator journal')
    if intent := _intent(study.plan, directory):
        return {'route': _SETTLE if intent['tool'] == 'await_case' else _EVALUATE}
    if (directory / 'outcome.json').exists() or (directory / 'request.json').exists():
        return {'route': _TURN}

    status = study_status(study.root)
    window = coordinator_window(study, status, index)
    mode = window.mode
    profile = study.plan.spec.standalone_execution
    if profile and profile.state_aware_cases:
        if study.terminal_case_to_settle(study.standalone_round.round_id) is not None:
            return {'route': _SETTLE, 'mode': mode}
    study.check_dispatch()
    # Each entry needs an advance and a decision step. Reserve one reconciliation
    # cycle and the final closure in addition to the protected reasoning turns.
    if state['remaining_steps'] <= 2 * study.plan.spec.interpretation_turns + 5:
        mode = 'close'
    elif (profile and profile.schedules_evaluation and window.execution_fits
          and next_actions(study, status, closing=False)[1] == ('evaluate',)):
        return {'route': _EVALUATE, 'mode': mode}
    return {'route': _TURN if mode == 'explore' else _DECIDE, 'mode': mode}


def _turn_directory(study: Study, index: int) -> Path:
    return study.directory / 'turns' / f'{index:06d}'


def _intent(plan: StudyPlan, directory: Path) -> ScheduledAction | None:
    path = directory / 'scheduler-action.json'
    if not path.exists():
        return None
    record = read_record(path)
    profile = plan.spec.standalone_execution
    arguments = record.get('arguments')
    if (profile is None or record.get('grant') != plan.digest or record.get('commitment') != profile.precommitment
            or record.get('tool') not in ('await_case', 'evaluate')
            or not isinstance(arguments, dict) or arguments.get('round_id') != plan.standalone_round().round_id
            or set(record) != {'grant', 'commitment', 'tool', 'arguments'}
            or (directory / 'request.json').exists()):
        raise JournalIntegrityError('ARH scheduled action differs from the retained grant and turn')
    if (record['tool'] == 'await_case' and not profile.state_aware_cases
            or record['tool'] == 'evaluate' and not profile.schedules_evaluation):
        raise JournalIntegrityError('This retained profile cannot schedule the recorded action')
    return ScheduledAction(grant=record['grant'], commitment=record['commitment'],
                           tool=record['tool'], arguments=arguments)


def _record_intent(study: Study, directory: Path, tool: Literal['await_case', 'evaluate'],
                   action: RoundRef) -> ScheduledAction:
    profile = study.plan.spec.standalone_execution
    if profile is None:
        raise JournalIntegrityError('This ARH profile has no native execution authority')
    intent = ScheduledAction(grant=study.plan.digest, commitment=profile.precommitment,
                             tool=tool, arguments=action.model_dump(mode='json'))
    if (retained := _intent(study.plan, directory)) is not None and retained != intent:
        raise JournalIntegrityError('ARH scheduled action changed on re-entry')
    put_record(directory / 'scheduler-action.json', dict(intent))
    return intent


def verify_scheduled_actions(directory: Path, plan: StudyPlan, terminal: dict | None) -> None:
    """Verify automatic turn outcomes against native records without opening the saver."""
    for path in (directory / 'turns').glob('*/scheduler-action.json'):
        intent = _intent(plan, path.parent)
        assert intent is not None
        if not _scheduled_outcome_exists(directory, path.parent, intent) and terminal is not None:
            if terminal['reason'] not in ('owner_cancelled', 'limits_reached', 'integrity_stop'):
                raise JournalIntegrityError('Terminal ARH study has an unfinished scheduled action')


def _scheduled_outcome_exists(study_directory: Path, directory: Path, intent: ScheduledAction) -> bool:
    path = directory / 'outcome.json'
    if not path.is_file():
        return False
    outcome = read_record(path)
    if not isinstance(outcome, dict):
        raise JournalIntegrityError('ARH scheduled outcome is not a native outcome record')
    round_id = intent['arguments']['round_id']
    native = study_directory / 'rounds' / round_id
    if intent['tool'] == 'await_case':
        action = Slot.model_validate(intent['arguments'])
        receipt = native / 'completed-cases' / f'{action.slot}.json'
        result = read_record(receipt) if receipt.is_file() else None
    else:
        result_path = native / 'result.json'
        if not result_path.is_file() and outcome == _blocked_parent_outcome(native, intent):
            return True
        if result_path.is_file():
            result = round_summary(read_record(result_path))
        elif (native / 'parent-gate.json').is_file() and not read_record(native / 'parent-gate.json')['allowed']:
            closure = native / 'closed.json'
            result = read_record(closure) if closure.is_file() else None
        else:
            result = None
    if result is None or outcome != {'status': 'accepted', 'tool': intent['tool'],
                                     'arguments': intent['arguments'], 'result': result}:
        raise JournalIntegrityError('ARH scheduled outcome differs from its native result')
    return True


def _blocked_parent_outcome(directory: Path, intent: ScheduledAction) -> dict | None:
    path = directory / 'baseline-result.json'
    if path.is_file():
        parent = read_record(path)
        if parent['graph_state'] != 'complete' or parent['state'] == 'cancelled':
            return {'status': 'rejected', 'tool': intent['tool'], 'arguments': intent['arguments'],
                    'reason': 'The sealed parent cannot support a Reflector child.', 'parent': parent['run_id']}
    return None


def _record_scheduled_outcome(directory: Path, state: WorkflowState, intent: ScheduledAction, result: dict) -> dict:
    put_record(directory / 'outcome.json', {'status': 'accepted', 'tool': intent['tool'],
                                           'arguments': intent['arguments'], 'result': result})
    return {'turn': state['turn'] + 1}


def _terminal(study: Study) -> bool:
    return (study.directory / 'terminal.json').exists()


def _config(plan: StudyPlan) -> RunnableConfig:
    return {'configurable': {'thread_id': plan.digest}, 'recursion_limit': max(1000, plan.spec.attempts * 4)}
