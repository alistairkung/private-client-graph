"""Availability and validation for the standalone single-action interface."""
from typing import TYPE_CHECKING

from .context import HistoryQuery, InspectRound, rsi_round_references
from .contracts import Commission, NotebookRef, ResearchNote, RoundRef, RunRef, Slot
from .study import read_round_plan
from .tool_feedback import ToolValidationError

if TYPE_CHECKING:
    from .notebook import Notebook
    from .study import Study


SINGLE_ACTION = (
    'Choose exactly one advertised native tool and submit one call. Wait for its result before choosing another '
    'action. Multiple calls in one response are rejected in full, including multiple reads.'
)


def standalone_menu(study: 'Study', state: dict, notebook: 'Notebook', offered: tuple[str, ...],
                    *, mode: str) -> tuple[tuple[str, ...], dict]:
    plan = study.plan.spec
    allowed = {'finish', 'record_research', 'inspect_document'}
    references: dict = {'history_labels': [run.label for run in plan.approved_history],
                        'notebook_turns': sorted(notebook.entries)}
    if references['history_labels']:
        allowed.add('inspect_history')
    if references['notebook_turns']:
        allowed.add('inspect_notebook')
        if mode == 'decide':
            offered = (*offered, 'inspect_notebook')
    if plan.precommitment:
        names = ('commit_round', 'finish') if mode == 'close' else tuple(
            name for name in offered if name in allowed | {'commit_round'})
        return names, {**references, 'checkpoint_only': True}
    if not state['open_rounds']:
        allowed.add('commit_round')
    references.update(_round_actions(study, state))
    allowed.update(references['round_actions'])
    return tuple(name for name in offered if name in allowed), references


def _round_actions(study: 'Study', state: dict) -> dict:
    rounds = rsi_round_references(study, state)
    active_cases = {row['id'] for row in state['active_children'] if row['kind'] == 'case'}
    active_runs = {row['id'] for row in state['active_children'] if row['kind'] == 'evaluation'}
    actions: dict[str, dict] = {}
    open_rounds = set(state['open_rounds'])
    for identity, handles in rounds.items():
        progress = state['round_progress'].get(identity, {})
        settled_cases = {row['case_id'] for row in progress.get('commissioning', ())}
        slots = handles['cases_by_slot']
        pending_slots = [slot for slot, case in slots.items() if case in active_cases]
        terminal_slots = [slot for slot, case in slots.items() if case in settled_cases]
        arms = handles['runs_by_arm']
        corpus = study.directory / 'rounds' / identity
        if slots:
            actions.setdefault('case_status', {})[identity] = list(slots)
        if terminal_slots:
            actions.setdefault('inspect_case', {})[identity] = terminal_slots
        if arms:
            actions.setdefault('run_status', {})[identity] = list(arms)
        if handles['completed_case_ids']:
            actions.setdefault('inspect_round', {})[identity] = list(range(len(handles['completed_case_ids'])))
        if identity not in open_rounds:
            continue
        unsealed = not (corpus / 'snapshot.json').exists()
        if pending_slots:
            actions.setdefault('await_case', {})[identity] = pending_slots
            actions.setdefault('cancel_case', {})[identity] = pending_slots
        if unsealed and terminal_slots:
            actions.setdefault('assess_case', {})[identity] = terminal_slots
        running_arms = [arm for arm, run in arms.items() if run in active_runs]
        if running_arms:
            actions.setdefault('cancel_run', {})[identity] = running_arms
        if not state['active_children']:
            actions.setdefault('close_round', {})[identity] = []
        cohorts = read_round_plan(corpus).cohorts
        eligible = progress.get('eligibility', ())
        counts = {row.name: sum(item['eligible'] and item['cohort'] == row.name for item in eligible)
                  for row in cohorts}
        commissionable = [row.name for row in cohorts if counts[row.name] < row.count]
        if unsealed and not state['active_children'] and commissionable:
            actions.setdefault('commission', {})[identity] = commissionable
        if not pending_slots and (not unsealed or all(counts[row.name] >= row.minimum for row in cohorts)):
            actions.setdefault('evaluate', {})[identity] = []
    return {'round_actions': actions}


def require_standalone_references(name: str, action, references: dict) -> None:
    if isinstance(action, HistoryQuery) and action.label not in references['history_labels']:
        raise _reference_error(name, 'label', references['history_labels'])
    turns = references['notebook_turns']
    if isinstance(action, NotebookRef) and action.turn not in turns:
        raise _reference_error(name, 'turn', turns)
    if isinstance(action, ResearchNote):
        issues = [f'observations.{index}.turns.{position}'
                  for index, observation in enumerate(action.observations)
                  for position, turn in enumerate(observation.turns) if turn not in turns]
        if issues:
            error = _reference_error(name, issues[0], turns)
            detail = error.issues[0]
            error.issues = [{**detail, 'field': field} for field in issues[:6]]
            raise error
    if isinstance(action, RoundRef) and name != 'commit_round':
        choices = references.get('round_actions', {}).get(name, {})
        if action.round_id not in choices:
            raise _reference_error(name, 'round_id', list(choices))
        keys = choices[action.round_id]
        field = ('cohort' if isinstance(action, Commission) else 'slot' if isinstance(action, Slot)
                 else 'arm' if isinstance(action, RunRef) else 'index' if isinstance(action, InspectRound) else None)
        if field and getattr(action, field) not in keys:
            raise _reference_error(name, field, keys)


def _reference_error(tool: str, field: str, choices: list) -> ToolValidationError:
    return ToolValidationError(tool, field=field, code='unknown_study_reference',
                               message=f'Choose {field} from the retained identifiers: {choices[-32:]}.')


def standalone_rejection(error: ToolValidationError, names: tuple[str, ...]) -> dict:
    result = error.rejection()
    details = result['validation_feedback']
    for issue in details['issues']:
        field = issue['field']
        if field == 'tool_calls':
            issue['path'] = ['tool_calls']
        elif field == 'arguments':
            issue['path'] = ['tool_calls', 0, 'arguments']
        else:
            issue['path'] = ['tool_calls', 0, 'arguments', *(
                int(part) if part.isdecimal() else part for part in field.split('.'))]
    details['instruction'] = SINGLE_ACTION
    details['available_tools'] = list(names)
    return result
