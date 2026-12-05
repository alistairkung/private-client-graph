"""Provider-free checks for the retained wrong-slot responses and bound actions."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from private_client_graph.research.benchmark_v5.providers import ProviderResponse
from private_client_graph.research.benchmark_v5.storage import put_record, read_record
from private_client_graph.research.coordinator.agent import _TOOLS, _decode
from private_client_graph.research.coordinator.contracts import Eligibility, Slot
from private_client_graph.research.coordinator.standalone_actions import bind_action, case_input, next_actions
from private_client_graph.research.coordinator.standalone_execution import retained_round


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


def test_multiple_pending_cases_require_a_current_explicit_selection(tmp_path):
    plan = retained_round()
    directory = tmp_path / 'rounds' / plan.round_id
    for slot, case, cohort in (('first', 'f1', plan.cohorts[0].name), ('second', 's2', plan.cohorts[1].name)):
        put_record(directory / 'cases' / f'{slot}.json', {'case_id': case, 'request': {'cohort': cohort}})
    study = SimpleNamespace(root=tmp_path, directory=tmp_path,
        plan=SimpleNamespace(spec=SimpleNamespace(standalone_execution=SimpleNamespace(maximum_commissions=4))))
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
