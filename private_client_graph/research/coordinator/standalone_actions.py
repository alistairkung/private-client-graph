"""Expose the next standalone study decision without model-authored custody IDs."""
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import create_model

from private_client_graph.research.benchmark_v5.contracts import Contract
from private_client_graph.research.benchmark_v5.retained_case import case_with_custody
from private_client_graph.research.benchmark_v5.storage import read_record

from .context import CASE_EXCERPT_CHARACTERS, eligibility_context
from .contracts import RoundPlan, Slot
from .outcomes import round_summary
from .prospective_continuation import ProspectiveRosterContinuation
from .tool_feedback import ToolValidationError

if TYPE_CHECKING:
    from .study import Study


_CASE_ACTIONS = {'await_case', 'case_status', 'cancel_case', 'inspect_case', 'assess_case'}
_RUN_ACTIONS = {'run_status', 'cancel_run'}
_ROUND_ACTIONS = _CASE_ACTIONS | _RUN_ACTIONS | {'commission', 'evaluate', 'close_round', 'inspect_round'}
_CITATION_GUIDANCE = ('Decide from frozen Sources and the named cohort criteria. To mark eligible, supply 1–8 '
                      'citations with exact Source IDs and nonblank verbatim quotes. Explain mechanism or control '
                      'eligibility, independence and any required pre-run matching. A decline may cite no passages.')


def next_actions(study: 'Study', state: dict, *, closing: bool) -> tuple[dict, tuple[str, ...], str]:
    """Bind only the single owner-pinned round and advertise its current prerequisites."""
    plan = study.standalone_round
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
    context: dict[str, Any] = {'round_id': plan.round_id, 'cases': rows, 'active_slots': pending,
               'awaiting_eligibility': unassessed, 'remaining_by_cohort': required,
               'remaining_commissions': remaining, 'evaluation_ready': ready,
               'commission_slot': commission_slot, 'case_choices': scoped}

    if profile.decision_context:
        context.update(_decision_context(study, directory, plan, context))
        if profile.decision_context == 'pcg-standalone-decision-context-v2':
            context['cases'] = [_compact_case_row(row) for row in rows]
        if profile.continuation:
            if isinstance(profile.continuation, ProspectiveRosterContinuation):
                context['commission_objective'] = 'relationship_coverage'
            gate = directory / 'parent-gate.json'
            if gate.is_file():
                context['parent_gate'] = read_record(gate)
            if controls := study.outstanding_control_commissions(directory):
                context['commissionable_cohorts'] = list(controls)
            elif required.get('mechanism_history_B') and (draft := study.available_mechanism_draft(directory)):
                context['recover_mechanism'] = {'case_id': draft.case_id, 'cohort': draft.cohort, 'brief': draft.brief,
                                                'objective': draft.objective,
                                                'finding_count': len(draft.draft.retained_findings)}
        if profile.completion and (recovery := study.first_control_recovery(directory)):
            context['recover_control'] = {'case_id': recovery.case_id, 'cohort': recovery.cohort,
                                          'brief': recovery.brief, 'objective': recovery.objective}
        if 'closed_round' in context:
            return context, ('finish',), 'Give the scientific interpretation of the recorded shortfall.'
        if 'paired_result' in context:
            return context, ('finish', 'inspect_round'), 'Interpret the paired result and its limitations.'
        if context['active_arms']:
            names = ('cancel_run',) if closing else ('evaluate', 'run_status', 'cancel_run')
            return context, names, 'Resume the bound Evaluation with evaluate, or reconcile it if it cannot proceed.'
        if context['evaluation_blocked']:
            context['evaluation_ready'] = False
            return context, ('close_round',), context['evaluation_blocked']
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
        feedback = ('Use eligibility_packets to assess the Case. Read missing Source text using an advertised ID.'
                    if profile.decision_context else
                    'Assess the admitted Case against its original cohort criteria. Use the frozen Sources and cite verbatim Evidence.')
        return context, ('inspect_case', 'assess_case'), feedback
    if pending:
        return context, ('await_case', 'case_status', 'cancel_case'), 'Reconcile the submitted Case before advancing.'
    if ready:
        tools = ('evaluate',) if profile.schedules_evaluation else ('evaluate', 'close_round')
        return context, tools, 'The roster prerequisites are met. Run or continue paired Evaluation.'
    if remaining < sum(required.values()):
        return context, ('close_round',), 'The remaining commissions cannot complete the four-history roster. Record the shortfall.'
    feedback = ('Commission the bound retained control draft for new reflection and blind qualification.'
                if 'recover_control' in context else 'Commission a fresh independent history in an outstanding cohort.')
    if profile.completion and 'recover_control' not in context:
        feedback += ' Use the remaining authority for a fresh history if the previous failure leaves a feasible control.'
    if profile.continuation:
        if 'recover_mechanism' in context:
            feedback += (' If the retained draft is suitable, copy its exact brief and objective to recover it once. '
                         'Use a different fresh brief to commission a new Mechanism B history.')
        elif controls := study.outstanding_control_commissions(directory):
            feedback += (' Commission both controls before Mechanism B.' if len(controls) == 2
                         or profile.continuation.version == 'pcg-standalone-prospective-continuation-v1'
                         else ' Commission the outstanding control before Mechanism B.')
    return context, ('commission', 'close_round'), feedback


def _decision_context(study: 'Study', directory: Path, plan: RoundPlan, context: dict) -> dict:
    cohorts = {cohort.name: cohort for cohort in plan.cohorts}
    packets = []
    for row in context['cases']:
        if row['state'] == 'awaiting_eligibility':
            qualified = case_with_custody(study.root, row['case_id'])
            packets.append({'slot': row['slot'], **eligibility_context(qualified, cohorts[row['cohort']])})
    result_path = directory / 'result.json'
    closure_path = directory / 'closed.json'
    snapshot_path = directory / 'snapshot.json'
    runs = _runs(directory)
    profile = study.plan.spec.standalone_execution
    assert profile is not None
    result: dict[str, Any] = {
        'decision_context': profile.decision_context,
        'eligibility_packets': packets,
        'eligibility_evidence': _CITATION_GUIDANCE,
        'source_inspection': (f'Whole Source text is included where it fits. For missing text, use inspect_case with '
                              f'the advertised Source id and offset 0. A read returns up to {CASE_EXCERPT_CHARACTERS} '
                              f'characters and a next_offset when more text remains.'),
        'commissionable_cohorts': [name for name, remaining in context['remaining_by_cohort'].items() if remaining],
        'runs_by_arm': runs,
        'active_arms': [arm for arm, row in runs.items() if not row['settled']],
        'snapshot': read_record(snapshot_path) if snapshot_path.is_file() else None,
        'evaluation_blocked': None,
    }
    parent = runs.get('baseline')
    if parent and parent['settled'] and (parent['graph_state'] != 'complete' or parent['state'] == 'cancelled'):
        result['evaluation_blocked'] = 'The sealed parent cannot support a Reflector child. Close with the delivery limitation.'
    elif (context['evaluation_ready'] and not result['active_arms'] and 'treatment' not in runs
          and (study.deadline - datetime.now(timezone.utc)).total_seconds() < plan.run_seconds + 1):
        result['evaluation_blocked'] = 'The next native Evaluation window exceeds the study deadline.'
    if result_path.is_file():
        paired = read_record(result_path)
        result['paired_result'] = round_summary(paired)
        result['result_cases'] = [{'index': index, 'case_id': row['case_id']} for index, row in enumerate(paired['cases'])]
    elif closure_path.is_file():
        closure = read_record(closure_path)
        result['closed_round'] = {name: closure[name] for name in ('verdict', 'reason')}
    return result


def _runs(directory: Path) -> dict:
    runs = {}
    for arm in ('baseline', 'treatment'):
        path = directory / f'{arm}-run.json'
        if path.is_file():
            settled = directory / f'{arm}-result.json'
            result = read_record(settled) if settled.is_file() else {}
            runs[arm] = {'run_id': read_record(path)['run_id'], 'settled': bool(result),
                         'state': result.get('state'), 'graph_state': result.get('graph_state')}
    return runs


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
            admission = case_with_custody(root, record['case_id']).admission
            assert admission is not None
            matching = {'source_titles': [source.title for source in admission.reference.sources],
                        'formal_target_count': len(admission.reference.proofs),
                        'multi_source_targets': sum(proof.multi_source == 'qualified' for proof in admission.reference.proofs)}
        rows.append({'slot': path.stem, 'case_id': record['case_id'], 'cohort': record['request']['cohort'],
                     'retained': record.get('retained', False), 'state': state, 'matching_context': matching,
                     **{name: terminal[name] for name in ('disposition', 'reason', 'objective_outcome') if name in terminal}})
    return rows


def _compact_case_row(row: dict) -> dict:
    if row['state'] == 'awaiting_eligibility':
        return row
    result = {key: value for key, value in row.items() if key != 'objective_outcome'}
    reason = row.get('reason')
    if isinstance(reason, str) and len(reason) > 512:
        result['reason'] = f'{reason[:512]}…'
    if outcome := row.get('objective_outcome'):
        result['objective_outcome'] = {key: outcome[key] for key in ('status', 'scientific_admission', 'criteria_met')}
    return result


def case_input(name: str, native: type[Contract], selected: dict) -> type[Contract]:
    omitted = {'round_id'} if name in _ROUND_ACTIONS else set()
    if name == 'commission' or (name in _CASE_ACTIONS and len(selected['case_choices']) == 1):
        omitted.add('slot')
    if selected.get('decision_context'):
        if name == 'commission':
            omitted.update(('extended_resources', 'resource_rationale'))
            if 'recover_control' in selected:
                omitted.update(('brief', 'objective'))
            if 'commission_objective' in selected:
                omitted.add('objective')
            if len(selected['commissionable_cohorts']) == 1:
                omitted.add('cohort')
        elif name in _RUN_ACTIONS and len(selected['active_arms']) == 1:
            omitted.add('arm')
        elif name == 'finish' and 'closed_round' in selected:
            omitted.add('reason')
    if not omitted:
        return native
    fields: dict[str, Any] = {key: (field.annotation, field) for key, field in native.model_fields.items() if key not in omitted}
    return create_model(f'{native.__name__}CurrentInput', __base__=Contract, **fields)


def bind_action(name: str, action: Contract, native: type[Contract], selected: dict) -> Contract:
    """Resolve only the bindings retained on the request that produced this response."""
    values = action.model_dump()
    if name == 'finish' and selected.get('decision_context') and 'closed_round' in selected:
        return native.model_validate({'reason': 'no_useful_action', **values})
    if name not in _ROUND_ACTIONS:
        return action
    round_id = selected['round_id']
    if name == 'commission':
        if recovery := selected.get('recover_control'):
            values.update(brief=recovery['brief'], objective=recovery['objective'])
        if 'commission_objective' in selected:
            values['objective'] = selected['commission_objective']
        cohorts = selected.get('commissionable_cohorts',
                               [cohort for cohort, required in selected['remaining_by_cohort'].items() if required])
        if 'cohort' not in values and len(cohorts) == 1:
            values['cohort'] = cohorts[0]
        if values.get('cohort') not in cohorts:
            message = (f'Choose an outstanding cohort: {", ".join(cohorts)}.' if selected.get('decision_context') else
                       'Choose a cohort with an outstanding requirement in the current round.')
            raise ToolValidationError(name, field='cohort', code='unavailable_cohort', message=message)
        values['slot'] = selected['commission_slot']
    elif name in _CASE_ACTIONS:
        slots = selected['case_choices']
        slot = slots[0] if len(slots) == 1 else values.get('slot')
        if slot is None or slot not in slots:
            raise ToolValidationError(name, field='slot', code='unknown_case_slot',
                                      message=f'Choose one of the outstanding Case slots: {", ".join(slots)}.')
        # Validate even a host-bound slot before it can become a path component.
        values['slot'] = Slot(round_id=round_id, slot=slot).slot
    if selected.get('decision_context'):
        _check_decision_inputs(name, values, selected)
    return native.model_validate({'round_id': round_id, **values})


def _check_decision_inputs(name: str, values: dict, selected: dict) -> None:
    if name in ('inspect_case', 'assess_case'):
        eligibility = next(row for row in selected['eligibility_packets'] if row['slot'] == values['slot'])
        sources = {source['id']: source for source in eligibility['sources']}
        if name == 'inspect_case':
            _check_source(name, 'source_id', values['source_id'], sources)
            size = sources[values['source_id']]['characters']
            if values['offset'] >= max(1, size):
                raise ToolValidationError(name, field='offset', code='source_offset_out_of_range',
                    message=f'Use an offset from 0 to {max(0, size - 1)} for the selected Source.')
        else:
            for index, citation in enumerate(values['evidence']):
                _check_source(name, f'evidence.{index}.source_id', citation['source_id'], sources)
    elif name in _RUN_ACTIONS:
        arms = selected['active_arms']
        if len(arms) == 1:
            values['arm'] = arms[0]
        elif values.get('arm') not in arms:
            raise ToolValidationError(name, field='arm', code='unbound_arm',
                                      message=f'Choose an active arm: {", ".join(arms)}.')
    elif name == 'inspect_round':
        indices = [str(row['index']) for row in selected['result_cases']]
        if str(values['index']) not in indices:
            raise ToolValidationError(name, field='index', code='unknown_result_index',
                                      message=f'Choose a Case index from result_cases: {", ".join(indices)}.')


def _check_source(name: str, field: str, source_id: str, sources: dict) -> None:
    if source_id not in sources:
        raise ToolValidationError(name, field=field, code='unknown_source',
            message=f'Choose an exact Source ID: {", ".join(sources)}. Titles and the Case ID are descriptive only.')


def describe_decision_tool(name: str, schema: dict) -> str:
    """Explain where the remaining tool arguments come from."""
    fields = {
        'inspect_case': {'source_id': 'Copy an exact id from current_study_decision.eligibility_packets.sources.',
                         'offset': 'Use 0 to start, or next_offset from that Source’s last excerpt.'},
        'assess_case': {'eligible': 'Your scientific eligibility decision for the advertised cohort.',
                        'rationale': 'Explain the cohort criteria, Source grounds and any limitations.',
                        'evidence': _CITATION_GUIDANCE},
        'commission': {'cohort': 'Copy one name from commissionable_cohorts.',
                       'brief': 'Describe a new independent history for the selected cohort and matching criteria.',
                       'objective': 'Use relationship_coverage for scorable relationships. For an absence-of-support objective, use negative_control only if it fits the frozen criteria.'},
        'inspect_round': {'index': 'Copy the zero-based index of a history from result_cases.'},
        'close_round': {'rationale': 'Explain the precommitted shortfall or blocker shown in current_study_decision.'},
        'finish': {'reason': 'Use objective_achieved for a completed controlled pair, including an inconclusive result, or no_useful_action when no informative work remains.',
                   'interpretation': 'Summarize both verdicts, or explain the prerequisite that prevented measurement.'},
    }.get(name, {})
    definitions = schema['properties']
    for field, description in fields.items():
        if field in definitions:
            definitions[field]['description'] = description
    if 'slot' in definitions:
        definitions['slot']['description'] = 'Copy a slot from current_study_decision.case_choices.'
    if 'arm' in definitions:
        definitions['arm']['description'] = 'Copy a label from current_study_decision.active_arms.'
    return {
        'inspect_case': 'Pass one advertised Source ID. The Source inventory is already in eligibility_packets.',
        'assess_case': _CITATION_GUIDANCE,
        'commission': 'The host binds the new slot and any single remaining cohort. Keep cohort criteria fixed.',
        'evaluate': 'The host freezes the eligible roster before starting the sealed parent, then runs its exact Reflector child.',
        'finish': 'Use paired_result or closed_round for the scientific interpretation.',
    }.get(name, '')
