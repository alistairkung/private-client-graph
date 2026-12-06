"""Provider-free checks for the retained wrong-slot responses and bound actions."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from private_client_graph.research.benchmark_v5.contracts import ConstructionReflection, ModelRoute, ObjectiveOutcome
from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse, input_fits, packet_wire_input
from private_client_graph.research.benchmark_v5.storage import put_record, read_record
from private_client_graph.research.coordinator.agent import _TOOLS, _decode
from private_client_graph.research.coordinator.context import InspectCase, include_decision_sources, inspect_case
from private_client_graph.research.coordinator.contracts import Eligibility, Slot
from private_client_graph.research.coordinator.standalone_actions import bind_action, case_input, next_actions
from private_client_graph.research.coordinator.standalone_execution import retained_round
from private_client_graph.research.coordinator.tool_feedback import ToolValidationError


FIXTURE = Path(__file__).parent / 'fixtures/benchmark_v5/standalone-wrong-slot-trajectory.json'


def test_retained_wrong_slot_trajectory_cannot_act_past_pending_eligibility():
    retained = read_record(FIXTURE)
    selection = {'round_id': retained_round().round_id, 'case_choices': [retained['admitted_slot']]}
    native = {name: _TOOLS[name][0] for name in ('inspect_case', 'assess_case')}
    inputs = {name: case_input(name, contract, selection) for name, contract in native.items()}
    assert 'slot' not in inputs['assess_case'].model_fields
    assert 'round_id' not in inputs['assess_case'].model_fields
    for row in retained['turns']:
        response = ProviderResponse(output={}, raw_content=None, finish_reason=row['finish_reason'],
                                    tool_calls=row['tool_calls'])
        with pytest.raises(ValueError):
            _decode(response, tuple(inputs), corrective_feedback=True, extra_tools=inputs)
    case = inputs['assess_case'].model_validate({'eligible': True, 'rationale': 'Review the frozen documentary record.',
        'evidence': [{'source_id': 'S3', 'quote': 'She did not ask me to amend the deed today.'}]})
    bound = bind_action('assess_case', case, Eligibility, selection)
    assert isinstance(bound, Eligibility)
    assert bound.slot == retained['admitted_slot']
    assert bound.evidence == case.evidence


def _standalone_study(root, plan, *, maximum_commissions=4, decision_context=None, completion=False):
    profile = SimpleNamespace(maximum_commissions=maximum_commissions, decision_context=decision_context,
                              completion=completion, schedules_evaluation=completion, continuation=None)
    return SimpleNamespace(root=root, directory=root, standalone_round=plan, first_control_recovery=lambda _: None,
                           plan=SimpleNamespace(spec=SimpleNamespace(standalone_execution=profile)))


def test_multiple_pending_cases_require_a_current_explicit_selection(tmp_path):
    plan = retained_round()
    directory = tmp_path / 'rounds' / plan.round_id
    for slot, case, cohort in (('first', 'f1', plan.cohorts[0].name), ('second', 's2', plan.cohorts[1].name)):
        put_record(directory / 'cases' / f'{slot}.json', {'case_id': case, 'request': {'cohort': cohort}})
    study = _standalone_study(tmp_path, plan)
    state = {'open_rounds': [plan.round_id]}
    projection, names, _ = next_actions(study, state, closing=False)
    assert names == ('await_case', 'case_status', 'cancel_case')
    assert projection['case_choices'] == ['first', 'second']
    contract = case_input('await_case', Slot, projection)
    with pytest.raises(ValueError, match='slot'):
        contract.model_validate({})
    with pytest.raises(ValueError, match='Choose one of the outstanding Case slots'):
        bind_action('await_case', contract.model_validate({'slot': 'other'}), Slot, projection)
    assert bind_action('await_case', contract.model_validate({'slot': 'second'}), Slot, projection).slot == 'second'
    for slot, case_id in (('first', 'f1'), ('second', 's2')):
        put_record(directory / 'completed-cases' / f'{slot}.json', {'case_id': case_id, 'disposition': 'failed'})
    projection, names, _ = next_actions(study, state, closing=False)
    assert projection['remaining_commissions'] == 2
    assert names == ('close_round',)


def test_retained_wrong_source_trajectory_gets_current_choices():
    retained = read_record(FIXTURE.with_name('standalone-wrong-source-trajectory.json'))
    source_ids = retained['source_ids']
    selection = {
        'decision_context': 'pcg-standalone-decision-context-v1',
        'round_id': retained_round().round_id,
        'case_choices': ['eligible_pending'],
        'eligibility_packets': [{'slot': 'eligible_pending', 'case_id': retained['case_id'],
                                 'sources': [{'id': key, 'characters': 5000} for key in source_ids]}],
    }
    contract = _TOOLS['inspect_case'][0]
    bound_input = case_input('inspect_case', contract, selection)
    for row in retained['turns']:
        response = ProviderResponse(output={}, finish_reason=row['finish_reason'], tool_calls=row['tool_calls'])
        name, action = _decode(response, ('inspect_case',), extra_tools={'inspect_case': bound_input})
        with pytest.raises(ToolValidationError) as denied:
            bind_action(name, action, contract, selection)
        issue, = denied.value.rejection()['validation_feedback']['issues']
        assert issue['field'] == 'source_id' and issue['code'] == 'unknown_source'
        assert all(key in issue['message'] for key in source_ids)

    for args in ({'source_id': '', 'offset': 0}, {'source_id': source_ids[0], 'offset': 5000}):
        with pytest.raises(ToolValidationError):
            bind_action('inspect_case', bound_input.model_validate(args), contract, selection)
    corrected = bound_input.model_validate({'source_id': source_ids[0], 'offset': 4500})
    bound = bind_action('inspect_case', corrected, contract, selection)
    assert bound.model_dump() == {'round_id': selection['round_id'], 'slot': 'eligible_pending',
                                  'source_id': source_ids[0], 'offset': 4500}


def test_full_documents_use_only_remaining_serialized_allowance(tmp_path, monkeypatch):
    texts = ('signed disposition', '\f' * 6000, 'related filing')
    sources = [SimpleNamespace(id=f'paper{i}', text=content) for i, content in enumerate(texts)]
    packet = Packet(
        stage='coordinate', prompt='Assess frozen Sources.', route=ModelRoute(input_limit=5000),
        payload={'current_study_decision': {'eligibility_packets': [{
            'case_id': 'case',
            'sources': [{'id': item.id, 'title': item.id, 'characters': len(item.text)} for item in sources],
        }]}}, output_schema={},
    )
    result = SimpleNamespace(admission=SimpleNamespace(reference=SimpleNamespace(sources=sources)))
    monkeypatch.setattr('private_client_graph.research.coordinator.context.case_with_custody', lambda *_: result)
    packed = include_decision_sources(packet, SimpleNamespace(root=tmp_path))
    assert input_fits(packed, *packet_wire_input(packed))
    inventory = packed.payload['current_study_decision']['eligibility_packets'][0]['sources']
    assert [item['id'] for item in inventory] == [item.id for item in sources]
    assert [item.get('text') for item in inventory] == [texts[0], None, texts[2]]
    assert 'text' not in packet.payload['current_study_decision']['eligibility_packets'][0]['sources'][0]

    study = SimpleNamespace(root=tmp_path, case_identifier=lambda _: 'case', plan=SimpleNamespace(
        spec=SimpleNamespace(standalone_execution=SimpleNamespace(decision_context=True)),
    ))
    action = InspectCase(round_id='round', slot='slot', source_id=inventory[1]['id'])
    first = inspect_case(study, action)
    last = inspect_case(study, action.model_copy(update={'offset': first['next_offset']}))
    assert first['excerpt'] + last['excerpt'] == texts[1]
    assert last['next_offset'] is None


def test_only_achievable_operations_offered_after_parent_failure_and_closure(tmp_path):
    plan = retained_round()
    directory = tmp_path / 'rounds' / plan.round_id
    study = _standalone_study(tmp_path, plan, decision_context='pcg-standalone-decision-context-v1')
    put_record(directory / 'baseline-run.json', {'run_id': 'parent'})
    put_record(directory / 'baseline-result.json', {'state': 'complete_with_failures', 'graph_state': 'incomplete'})
    state = {'open_rounds': [plan.round_id]}
    projection, names, feedback = next_actions(study, state, closing=False)
    assert names == ('close_round',)
    assert feedback == projection['evaluation_blocked']
    assert projection['runs_by_arm']['baseline']['run_id'] == 'parent'
    put_record(directory / 'closed.json', {'verdict': 'inconclusive', 'reason': feedback})
    projection, names, _ = next_actions(study, {'open_rounds': []}, closing=True)
    assert names == ('finish',)
    assert projection['closed_round']['verdict'] == 'inconclusive'
    native = _TOOLS['finish'][0]
    contract = case_input('finish', native, projection)
    assert 'reason' not in contract.model_fields
    action = contract.model_validate({'interpretation': 'Parent delivery prevented paired comparison.'})
    assert bind_action('finish', action, native, projection).reason == 'no_useful_action'


def test_completion_offers_fresh_control_after_recovery_failure(tmp_path, monkeypatch):
    plan = retained_round()
    rows = [{'slot': group.name, 'state': 'eligible', 'cohort': group.name, 'retained': True}
            for group in plan.cohorts[:3]]
    control = plan.cohorts[-1].name
    rows.append({'slot': 'commission_01', 'state': 'settled', 'cohort': control, 'retained': False})
    monkeypatch.setattr('private_client_graph.research.coordinator.standalone_actions._case_rows', lambda *_: rows)
    study = _standalone_study(tmp_path, plan, maximum_commissions=3, completion=True,
                              decision_context='pcg-standalone-decision-context-v1')
    decision, names, feedback = next_actions(study, {'open_rounds': [plan.round_id]}, closing=False)
    assert names == ('commission', 'close_round')
    assert 'fresh history' in feedback
    assert decision['remaining_commissions'] == 2 and decision['commissionable_cohorts'] == [control]
    assert 'recover_control' not in decision
    native = _TOOLS['commission'][0]
    contract = case_input('commission', native, decision)
    assert 'cohort' not in contract.model_fields and 'brief' in contract.model_fields
    action = contract.model_validate({'brief': 'A new independent documentary history.', 'objective': 'relationship_coverage'})
    assert bind_action('commission', action, native, decision).cohort == control


def test_expanded_reflection_requires_protected_disposition_and_keeps_legacy_ceiling():
    with pytest.raises(ValueError, match='eight turns and two repairs'):
        ConstructionReflection(draft_turns=20, draft_repairs=3)
    with pytest.raises(ValueError, match='three protected completion turns'):
        ConstructionReflection(version='pcg-v5-construction-reflection-v2', draft_turns=20, draft_repairs=3)
    profile = ConstructionReflection.model_validate({
        'version': 'pcg-v5-construction-reflection-v2', 'draft_turns': 20, 'draft_repairs': 3,
        'findings': 'pcg-v5-reflection-findings-v1', 'execution': {'max_inspections': 3},
        'progress': {'discretionary_turns': 17, 'stagnation_turns': 5, 'completion_turns': 3},
    })
    assert profile.progress.completion_turns == 3 and profile.draft_repairs == 3


def test_compact_interpretation_keeps_outcomes_without_repeating_settled_case_rationales(tmp_path):
    plan = retained_round()
    directory = tmp_path / 'rounds' / plan.round_id
    reason = 'An unresolved material documentary contradiction. ' * 170
    outcome = ObjectiveOutcome(status='incomplete', reason=reason, scientific_admission=False, criteria_met=False,
                               qualification_rounds=0, reserved_input_tokens=0, reserved_output_tokens=0)
    for index in range(8):
        slot = f'commission_{index + 1:02}'
        put_record(directory / 'cases' / f'{slot}.json', {'case_id': slot, 'request': {'cohort': plan.cohorts[0].name}})
        put_record(directory / 'completed-cases' / f'{slot}.json', {
            'case_id': slot, 'disposition': 'failed', 'reason': reason, 'objective_outcome': outcome.model_dump(mode='json'),
        })
    put_record(directory / 'closed.json', {'verdict': 'inconclusive', 'reason': 'No Case met the cohort requirements.'})
    state = {'open_rounds': []}
    for version in ('v1', 'v2'):
        study = _standalone_study(tmp_path, plan, maximum_commissions=8,
                                  decision_context=f'pcg-standalone-decision-context-{version}')
        decision, names, _ = next_actions(study, state, closing=True)
        packet = Packet(stage='coordinate', prompt='Interpret the retained outcome.', payload=decision,
                        route=ModelRoute(input_limit=131072, wire_byte_limit=131072), output_schema={})
        assert names == ('finish',)
        assert input_fits(packet, *packet_wire_input(packet)) == (version == 'v2')
        assert len(decision['cases']) == 8 and not decision['remaining_commissions']
        outcome_keys = {'status', 'scientific_admission', 'criteria_met'}
        for row in decision['cases']:
            assert row['disposition'] == 'failed'
            if version == 'v2':
                assert row['reason'] == f'{reason[:512]}…'
                assert row['objective_outcome'] == outcome.model_dump(include=outcome_keys)
            else:
                assert row['reason'] == reason
    assert read_record(directory / 'completed-cases' / 'commission_01.json')['reason'] == reason
