"""Expose the next standalone study decision without model-authored custody IDs."""
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import create_model

from private_client_graph.research.benchmark_v5.contracts import Contract
from private_client_graph.research.benchmark_v5.storage import read_record

from .contracts import Slot
from .tool_feedback import ToolValidationError

if TYPE_CHECKING:
    from .study import Study


_CASE_ACTIONS = {'await_case', 'case_status', 'cancel_case', 'inspect_case', 'assess_case'}
_ROUND_ACTIONS = _CASE_ACTIONS | {'commission', 'evaluate', 'close_round', 'inspect_round', 'run_status', 'cancel_run'}


def next_actions(study: 'Study', state: dict, *, closing: bool) -> tuple[dict, tuple[str, ...], str]:
    """Bind only the single owner-pinned round and advertise its current prerequisites."""
    from .standalone_execution import retained_round

    plan = retained_round()
    directory = study.directory / 'rounds' / plan.round_id
    rows = _case_rows(study.root, directory)
    pending = [row['slot'] for row in rows if row['state'] == 'active']
    unassessed = [row['slot'] for row in rows if row['state'] == 'awaiting_eligibility']
    scoped = unassessed or pending
    enrolled = {cohort.name: sum(row['cohort'] == cohort.name and row['state'] == 'eligible' for row in rows)
                for cohort in plan.cohorts}
    required = {cohort.name: cohort.count - enrolled[cohort.name] for cohort in plan.cohorts}
    profile = study.plan.spec.standalone_execution
    assert profile is not None
    counts = sum(not row['retained'] for row in rows)
    remaining = profile.maximum_commissions - counts
    ready = not any(required.values()) and not scoped
    used = {row['slot'] for row in rows}
    commission_slot = next(f'commission_{index:02d}' for index in range(1, len(used) + 2)
                           if f'commission_{index:02d}' not in used)
    context = {'round_id': plan.round_id, 'cases': rows, 'active_slots': pending,
               'awaiting_eligibility': unassessed, 'remaining_by_cohort': required,
               'remaining_commissions': remaining, 'evaluation_ready': ready,
               'commission_slot': commission_slot, 'case_choices': scoped}

    if plan.round_id not in state['open_rounds']:
        menu = ('inspect_round', 'finish') if state['round_progress'].get(plan.round_id, {}).get('verdict') else ('finish',)
        return context, menu, 'Interpret the terminal outcome of the frozen round.'
    active_runs = [child for child in state.get('active_children', ()) if child['kind'] == 'evaluation']
    if active_runs and not closing:
        return context, ('evaluate', 'run_status', 'cancel_run'), 'Continue or reconcile the active paired Evaluation.'
    if closing:
        return context, ('await_case', 'cancel_case') if pending else ('cancel_run',) if active_runs else ('close_round',), (
            'Reconcile active work if needed, then give a defensible terminal interpretation.')
    if unassessed:
        return context, ('inspect_case', 'assess_case'), (
            'Assess the admitted Case against its original cohort criteria. Use the frozen Sources and cite verbatim Evidence.')
    if pending:
        return context, ('await_case', 'case_status', 'cancel_case'), 'Reconcile the submitted Case before advancing.'
    if ready:
        return context, ('evaluate', 'close_round'), 'The roster prerequisites are met. Run or continue paired Evaluation.'
    if remaining < sum(required.values()):
        return context, ('close_round',), 'The remaining commissions cannot complete the four-history roster. Record the shortfall.'
    return context, ('commission', 'close_round'), 'Commission a fresh independent history in an outstanding cohort.'


def _case_rows(root: Path, directory: Path) -> list[dict]:
    rows = []
    for path in sorted((directory / 'cases').glob('*.json')):
        record = read_record(path)
        settled = directory / 'completed-cases' / path.name
        decision = directory / 'eligibility' / path.name
        terminal = read_record(settled) if settled.is_file() else {}
        state = 'active'
        if decision.is_file():
            state = 'eligible' if read_record(decision)['eligible'] else 'ineligible'
        elif terminal:
            state = 'awaiting_eligibility' if terminal['disposition'] == 'admitted' else 'settled'
        matching = {}
        if terminal.get('disposition') == 'admitted':
            from private_client_graph.research.benchmark_v5.retained_case import case_with_custody

            admission = case_with_custody(root, record['case_id']).admission
            assert admission is not None
            matching = {'source_titles': [source.title for source in admission.reference.sources],
                        'formal_target_count': len(admission.reference.proofs),
                        'multi_source_targets': sum(proof.multi_source == 'qualified' for proof in admission.reference.proofs)}
        rows.append({'slot': path.stem, 'case_id': record['case_id'], 'cohort': record['request']['cohort'],
                     'retained': record.get('retained', False), 'state': state, 'matching_context': matching,
                     **{name: terminal[name] for name in ('disposition', 'reason', 'objective_outcome') if name in terminal}})
    return rows


def case_input(name: str, native: type[Contract], selected: dict) -> type[Contract]:
    if name not in _ROUND_ACTIONS:
        return native
    omitted = {'round_id'}
    if name == 'commission' or (name in _CASE_ACTIONS and len(selected['case_choices']) == 1):
        omitted.add('slot')
    fields: dict[str, Any] = {key: (field.annotation, field) for key, field in native.model_fields.items() if key not in omitted}
    return create_model(f'{native.__name__}CurrentInput', __base__=Contract, **fields)


def bind_action(name: str, action: Contract, native: type[Contract], selected: dict) -> Contract:
    """Resolve only the bindings retained on the request that produced this response."""
    if name not in _ROUND_ACTIONS:
        return action
    values = action.model_dump()
    round_id = selected['round_id']
    if name == 'commission':
        if selected['remaining_by_cohort'].get(values['cohort'], 0) <= 0:
            raise ToolValidationError(name, field='cohort', code='unavailable_cohort',
                                      message='Choose a cohort with an outstanding requirement in the current round.')
        values['slot'] = selected['commission_slot']
    elif name in _CASE_ACTIONS:
        slots = selected['case_choices']
        slot = slots[0] if len(slots) == 1 else values.get('slot')
        if slot is None or slot not in slots:
            raise ToolValidationError(name, field='slot', code='unknown_case_slot',
                                      message=f'Choose one of the outstanding Case slots: {", ".join(slots)}.')
        # Validate even a host-bound slot before it can become a path component.
        values['slot'] = Slot(round_id=round_id, slot=slot).slot
    return native.model_validate({'round_id': round_id, **values})
