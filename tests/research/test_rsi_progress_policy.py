"""Regression coverage for fixed DeepSeek research progress and tool correction."""

from types import SimpleNamespace

import pytest

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record
from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse
from private_client_graph.research.coordinator import agent
from private_client_graph.research.coordinator.contracts import Finish
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_ROUTE, with_previous_tool
from private_client_graph.research.coordinator.notebook import FixedProgress, Notebook
from private_client_graph.research.retained_inputs import value_digest


def _diagnosis(case_id='case-one'):
    return {'status': 'accepted', 'tool': 'diagnose_development', 'arguments': {'case_id': case_id},
            'result': {'status': 'analyzed', 'run_id': 'baseline', 'case_id': case_id}}


def test_fixed_research_focuses_after_invalid_replies_but_credits_new_diagnosis():
    progress = FixedProgress()
    for _ in range(6):
        progress.record({'status': 'rejected'}, advanced=False)
    assert progress.focus and not progress.closing
    progress.record(_diagnosis(), advanced=False)
    assert progress.context() == {'turns_since_experimental_advance': 7, 'unproductive_turns': 0,
        'consecutive_corrections': 0, 'new_empirical_observations': 1, 'remaining_turns_before_progress_closure': 21}
    progress.record(_diagnosis(), advanced=False)
    progress.record(_diagnosis('other-case'), advanced=False)
    assert progress.observations == 2 and progress.drift == 0
    assert not progress.focus


def test_distinct_diagnoses_cannot_extend_the_hard_interval_and_formal_progress_resets_it():
    progress = FixedProgress()
    for index in range(27):
        progress.record(_diagnosis(f'case-{index}'), advanced=False)
    assert progress.focus and not progress.closing and progress.observations == 27
    progress.record(_diagnosis('case-28'), advanced=False)
    assert progress.closing
    progress.record({'status': 'accepted', 'tool': 'commit_round'}, advanced=True)
    assert not progress.focus and not progress.closing and progress.observations == 0
    progress.record(_diagnosis('case-28'), advanced=False)
    assert progress.observations == 0 and progress.drift == 1


def test_notebook_distinguishes_replayed_reads_and_incomplete_evaluation_from_advances(tmp_path):
    outcomes = [
        _diagnosis(),
        {'status': 'retained_observation', 'tool': 'diagnose_development'},
        {'status': 'accepted', 'tool': 'evaluate', 'arguments': {'round_id': 'first'},
         'result': {'state': 'pending'}},
        {'status': 'accepted', 'tool': 'evaluate', 'arguments': {'round_id': 'first'},
         'result': {'hypothesis_disposition': 'refuted'}},
        {'status': 'accepted', 'tool': 'inspect_document', 'arguments': {'path': 'README.md'},
         'result': {'excerpt': 'Application requirements.'}},
    ]
    for index, outcome in enumerate(outcomes):
        put_record(tmp_path / 'turns' / f'{index:06d}' / 'outcome.json', outcome)
    assert Notebook(tmp_path).fixed_progress.context() == {
        'turns_since_experimental_advance': 1, 'unproductive_turns': 1, 'consecutive_corrections': 0,
        'new_empirical_observations': 0, 'remaining_turns_before_progress_closure': 27,
    }



def test_rejected_reasoning_requires_its_original_provider_completion(tmp_path):
    coordinator = tmp_path / 'coordinator'
    first = coordinator / 'turns' / '000000'
    following = first.with_name('000001')
    ownership = 'external-' + 'a' * 32
    packet = Packet(stage='coordinate', prompt='Select one action.', route=DIRECT_ROUTE, output_schema={},
                    payload={'last_tool_result': {'reason': 'None ran'}})
    calls = [{'id': name, 'type': 'function',
              'function': {'name': 'inspect_document', 'arguments': '{}'}} for name in ('call-1', 'call-2')]
    reply = ProviderResponse(output={}, finish_reason='tool_calls', reasoning_content='Original response.',
                             tool_calls=calls)
    previous = {'status': 'rejected', 'validation_feedback': {'issues': [{'code': 'multiple_tool_calls'}]}}
    put_record(first / 'request.json', packet.model_dump(mode='json'))
    put_record(first / 'response.json', reply.model_dump(mode='json'))
    put_record(coordinator / 'reason-authority.json', {'authorization': ownership})
    put_record(coordinator / 'capacity' / 'reason-000000.json', {
        'kind': 'reasoning', 'digest': value_digest(packet.model_dump(mode='json')),
    })
    put_record(tmp_path / 'external-invocations' / ownership / 'attempts' / 'reason-000000.finished.json', {
        'authorization': ownership, 'attempt_id': 'reason-000000', 'outcome': 'completed',
        'artifact_sha256': value_digest(reply.model_dump(mode='json')),
    })
    following_packet = with_previous_tool(packet, following, previous, rejection_root=tmp_path)
    assert [item['tool_call_id'] for item in following_packet.native_history if item['role'] == 'tool'] == [
        'call-1', 'call-2']
    changed_request = packet.model_copy(update={'payload': {'historical_content': 'Tampered previous input.'}})
    (first / 'request.json').write_text(changed_request.model_dump_json())
    with pytest.raises(JournalIntegrityError, match='paid commitment'):
        with_previous_tool(packet, following, previous, rejection_root=tmp_path)
    (first / 'request.json').write_text(packet.model_dump_json())
    changed = reply.model_copy(update={'reasoning_content': 'Tampered response.'})
    (first / 'response.json').write_text(changed.model_dump_json())
    with pytest.raises(JournalIntegrityError, match='sealed provider completion'):
        with_previous_tool(packet, following, previous, rejection_root=tmp_path)


@pytest.mark.parametrize(('requested', 'recorded'), [
    ('objective_achieved', 'objective_achieved'),
    ('no_useful_action', 'progress_limit'),
])
def test_closing_preserves_a_validated_scientific_objective(tmp_path, monkeypatch, requested, recorded):
    def unused(*args, **kwargs):
        raise AssertionError('A terminal tool must not execute a research operation')

    study = SimpleNamespace(root=tmp_path, directory=tmp_path, reconcile_terminal=lambda: None,
        pending_recovery_operation=lambda: None,
        plan=SimpleNamespace(spec=SimpleNamespace(rsi_study=SimpleNamespace(stopping_condition='Supported effect.'))))
    method_names = ('commit_round', 'commission', 'case_progress', 'await_case', 'cancel_commission',
                    'assess_case', 'evaluate', 'run_progress', 'cancel_run', 'close_round', 'admit_rsi',
                    'implement_rsi', 'promote_candidate')
    for name in method_names:
        setattr(study, name, unused)
    monkeypatch.setattr(agent, 'study_status', lambda root: {
        'active_children': [], 'round_progress': {'first': {'verdict': 'supports'}},
    })
    monkeypatch.setattr(agent, '_terminal', lambda study, reason, interpretation: {'reason': reason})
    action = Finish(reason=requested, interpretation='The controlled outcome supports the granted objective.')
    assert agent._apply(study, tmp_path, 'finish', action, Notebook(tmp_path),
                        terminal_override='progress_limit') == {'reason': recorded}
