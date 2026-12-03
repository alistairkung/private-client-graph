import json
from pathlib import Path

import pytest

from private_client_graph.research.benchmark_v5.agent_execution import execute_tool_task
from private_client_graph.research.benchmark_v5.artifact_tools import ArtifactTools, CorrectQuotations, RejectedAction
from private_client_graph.research.benchmark_v5.contracts import Limits, ModelRoute
from private_client_graph.research.benchmark_v5.providers import ProviderResponse
from private_client_graph.research.benchmark_v5.reviewer import ReviewerResponse, canonicalize_review
from private_client_graph.research.benchmark_v5.storage import Journal
from private_client_graph.research.benchmark_v5.workflow import stage_packet


def test_retained_endpoint_swap_is_rejected_and_the_reviewer_replans(tmp_path):
    fixture = json.loads((Path(__file__).parents[1] / 'fixtures/v5_review_remediation_scope.json').read_text())
    initial, prior_proposal = fixture['original'], fixture['rejected_response']['artifact']
    payload = {'sources': fixture['sources'], 'cutoff': fixture['cutoff']}
    packet = stage_packet('review', payload, ModelRoute(), ReviewerResponse)
    limits = Limits.model_validate({'tool_execution': {'stages': ['review'], 'model_turns': 3, 'tool_actions': 3}})
    action = {'tool': 'correct_quotations', 'edits': []}
    for path in fixture['paths']:
        item = prior_proposal
        for segment in path:
            item = item[segment]
        text = next(source['text'] for source in payload['sources'] if source['id'] == item['source_id'])
        start = text.index(item['quote'])
        action['edits'].append({'path': path, 'selection': {'source_id': item['source_id'],
                                                             'start': start, 'end': start + len(item['quote'])}})

    requests = []

    def provider(request):
        requests.append(request)
        if len(requests) == 1:
            return ProviderResponse(output=initial)
        context = request.payload['task']
        assert request.payload['original_input'] == payload
        if len(requests) == 2:
            return ProviderResponse(output={'reflection': 'Fix both observed defects.',
                                            'action': {**action, 'artifact': prior_proposal}})
        if len(requests) == 3:
            assert context['feedback']['status'] == 'rejected'
            assert context['draft'] == initial
            outside = {**action['edits'][0], 'path': ['relationships', 0, 'target']}
            return ProviderResponse(output={'reflection': 'Try adding a direction change as a patch.',
                                            'action': {**action, 'edits': [action['edits'][0], outside]}})
        if len(requests) == 4:
            assert context['feedback']['status'] == 'rejected'
            assert context['draft'] == initial
            return ProviderResponse(output={'reflection': 'Submit only the permitted quotation changes.', 'action': action})
        raise AssertionError('A valid last-turn correction requires no additional model action')

    def validate(value):
        canonicalize_review(value, source_ids=[source['id'] for source in payload['sources']])

    result = execute_tool_task(Journal(tmp_path, limits, provider), 'seat', packet, ReviewerResponse, validate=validate)
    assert len(requests) == 4
    terminal = json.loads((tmp_path/'attempts/seat.terminal.json').read_text())
    assert terminal['agent_outcome'] == 'accepted validated correction'
    assert [opinion.edge for opinion in result.relationships] == [row.edge for row in ReviewerResponse.model_validate(initial).relationships]
    replay = execute_tool_task(Journal(tmp_path, limits, None, replay=True), 'seat', packet, ReviewerResponse,
                               validate=validate)
    assert replay == result


def test_reconsideration_requires_preapproval_and_uses_original_sources(tmp_path):
    from private_client_graph.research.benchmark_v5.remediation import RemediationFailure

    sources = [{'id': 'deed', 'title': 'Appointment', 'text': 'Marta Bell is trustee of Alder Trust.'}]
    packet = stage_packet('review', {'sources': sources}, ModelRoute(), ReviewerResponse)
    bad = {'source': 'deed', 'target': 'Alder Trust', 'predicate': 'trustee_of', 'position': 'support',
           'confidence': 'medium', 'timing': 'at cutoff', 'reason': 'Deed records appointment.', 'routes': []}
    initial = {'relationships': [bad], 'unresolved': ['Review the dated appointment.'], 'contradictions': []}

    def validate(value):
        canonicalize_review(value, source_ids=('deed',))

    for enabled in (False, True):
        work = tmp_path / str(enabled)
        work.mkdir()
        limits = Limits.model_validate({'tool_execution': {'stages': ['review'], 'reviewer_reconsideration': enabled}})
        calls = []

        def provider(request):
            calls.append(request)
            if len(calls) == 1:
                return ProviderResponse(output=initial)
            context = request.payload['task']
            if len(calls) == 2:
                assert context['diagnostic']['kind'] == 'endpoint_representation'
                return ProviderResponse(output={'reflection': 'The frozen deed names the trustee.', 'action': {
                    'tool': 'reconsider', 'opinions': [{**bad, 'source': 'Marta Bell'}], 'unresolved': [],
                }})
            assert not enabled, 'A validated reconsideration completes without another call'
            assert context['feedback']['status'] == 'rejected' and context['draft'] == initial
            return ProviderResponse(output={'reflection': 'The action exceeded my authority.', 'action': {
                'tool': 'declare_inability', 'reason': 'The invalid entity is unresolved.',
            }})

        journal = Journal(work, limits, provider)
        replay = Journal(work, limits, None, replay=True)
        if enabled:
            accepted = execute_tool_task(journal, 'seat', packet, ReviewerResponse, validate=validate)
            assert accepted.relationships[0].source == 'Marta Bell'
            assert accepted.unresolved == initial['unresolved']
            assert execute_tool_task(replay, 'seat', packet, ReviewerResponse, validate=validate) == accepted
        else:
            for recorder in (journal, replay):
                with pytest.raises(RemediationFailure, match='invalid entity is unresolved'):
                    execute_tool_task(recorder, 'seat', packet, ReviewerResponse, validate=validate)
        assert len(calls) == (2 if enabled else 3)


def test_tool_policy_accepts_valid_uncertainty_without_a_recovery_turn(tmp_path):
    limits = Limits.model_validate({'tool_execution': {'stages': ['review']}})
    packet = stage_packet('review', {'sources': []}, ModelRoute(), ReviewerResponse)
    valid = {'relationships': [], 'unresolved': ['The documentary appointment date is unclear.'], 'contradictions': []}
    result = execute_tool_task(Journal(tmp_path, limits, lambda p: ProviderResponse(output=valid)),
                               'seat', packet, ReviewerResponse)
    assert result.unresolved == valid['unresolved']
    assert len(list((tmp_path/'attempts').glob('*.start.json'))) == 1


def test_tool_task_resumes_without_redispatching_an_uncertain_turn(tmp_path):
    from private_client_graph.research.benchmark_v5.remediation import RemediationFailure

    class DeliveryInterrupted(BaseException):
        pass

    limits = Limits.model_validate({'tool_execution': {'stages': ['review']}})
    packet = stage_packet('review', {'sources': []}, ModelRoute(), ReviewerResponse)
    calls = []

    def provider(request):
        calls.append(request)
        if len(calls) == 1:
            return ProviderResponse(output={})
        if len(calls) == 2:
            return ProviderResponse(output={'reflection': 'Inspect the invalid draft.', 'action': {'tool': 'inspect'}})
        raise DeliveryInterrupted()

    with pytest.raises(DeliveryInterrupted):
        execute_tool_task(Journal(tmp_path, limits, provider), 'seat', packet, ReviewerResponse)
    with pytest.raises(RemediationFailure, match='uncertain'):
        execute_tool_task(Journal(tmp_path, limits, lambda p: pytest.fail('An uncertain attempt was reissued')),
                          'seat', packet, ReviewerResponse)
    with pytest.raises(RemediationFailure, match='uncertain'):
        execute_tool_task(Journal(tmp_path, limits, None, replay=True), 'seat', packet, ReviewerResponse)
    assert len(calls) == 3
    assert len(list((tmp_path/'attempts').glob('*.tool.json'))) == 1


def quotation_review(source_id, quote):
    return {
        'relationships': [{
            'source': 'Marta Bell', 'target': 'Alder Trust', 'predicate': 'trustee_of', 'position': 'support',
            'confidence': 'medium', 'timing': 'at cutoff', 'reason': 'Deed records appointment.',
            'routes': [{'complete': True, 'members': [{'source_id': source_id, 'quote': quote}]}],
        }],
        'unresolved': [], 'contradictions': [],
    }


def test_search_passage_builds_verbatim_unicode_quote_and_completes_on_last_turn(tmp_path):
    exact = 'Marta Bell’s acceptance — signed.'
    text = '📜 Filed\n' + exact + '\nEnd of file.'
    sources = [{'id': 'deed', 'title': 'Appointment', 'text': text}]
    packet = stage_packet('review', {'sources': sources}, ModelRoute(), ReviewerResponse)
    limits = Limits.model_validate({'tool_execution': {'stages': ['review'], 'model_turns': 2, 'tool_actions': 2}})
    requests = []

    def provider(request):
        requests.append(request)
        if len(requests) == 1:
            return ProviderResponse(output=quotation_review('deed', "Marta Bell's acceptance - signed."))
        if len(requests) == 2:
            return ProviderResponse(output={'reflection': 'Find the signed sentence.', 'action': {
                'tool': 'search_sources', 'query': exact,
            }})
        assert len(requests) == 3
        task = request.payload['task']
        passage = task['feedback']['matches'][0]['match']
        assert (passage['start'], passage['end']) == (text.index(exact), text.index(exact)+len(exact))
        return ProviderResponse(output={'reflection': 'Select the returned verbatim passage.', 'action': {
            'tool': 'correct_quotations',
            'edits': [{'path': task['diagnostic']['paths'][0], 'selection': {'passage_id': passage['passage_id']}}],
        }})

    result = execute_tool_task(Journal(tmp_path, limits, provider), 'seat', packet, ReviewerResponse)
    assert len(requests) == 3
    assert result == ReviewerResponse.model_validate(quotation_review('deed', exact))
    action_record = json.loads((tmp_path/'attempts/agent-seat-2.tool.json').read_text())
    assert action_record['feedback']['automatic_completion'] is True
    selection = action_record['feedback']['selections'][0]
    assert text[selection['start']:selection['end']] == exact
    assert execute_tool_task(Journal(tmp_path, limits, None, replay=True), 'seat', packet, ReviewerResponse) == result


@pytest.mark.parametrize(('selection', 'reason'), [
    ({'source_id': 'deed', 'start': 2, 'end': 50}, 'outside an authorized Source'),
    ({'source_id': 'other', 'start': 0, 'end': 3}, 'cannot change a known Source ID'),
    ({'source_id': 'deed', 'start': 0, 'end': 2}, 'must contain documentary text'),
    ({'passage_id': 'deed:2:5:0000000000000000'}, 'does not match the frozen Source'),
])
def test_invalid_selection_keeps_draft_unchanged(selection, reason):
    tools = ArtifactTools('review', ReviewerResponse, {'deed': '  ABC', 'other': 'ABC'}, False)
    draft = quotation_review('deed', 'inexact quote')
    issue, _ = tools.assess(ProviderResponse(output=draft))
    action = CorrectQuotations.model_validate({
        'tool': 'correct_quotations',
        'edits': [{'path': issue.paths[0], 'selection': selection}],
    })
    with pytest.raises(RejectedAction, match=reason):
        tools.apply(action, draft, issue)
    assert draft == quotation_review('deed', 'inexact quote')


def test_partial_patch_cannot_complete_before_the_remaining_quote_is_valid(tmp_path):
    text = 'First signed record. Second signed record.'
    packet = stage_packet('review', {'sources': [{'id': 'deed', 'title': 'Records', 'text': text}]},
                          ModelRoute(), ReviewerResponse)
    response = quotation_review('deed', 'wrong first')
    response['relationships'][0]['routes'][0]['members'].append({'source_id': 'deed', 'quote': 'wrong second'})
    limits = Limits.model_validate({'tool_execution': {'stages': ['review'], 'model_turns': 2, 'tool_actions': 2}})
    calls = []

    def provider(request):
        calls.append(request)
        if len(calls) == 1:
            return ProviderResponse(output=response)
        task = request.payload['task']
        paths = task['diagnostic']['paths']
        assert len(paths) == (2 if len(calls) == 2 else 1)
        quote = 'First signed record.' if len(calls) == 2 else 'Second signed record.'
        start = text.index(quote)
        return ProviderResponse(output={'reflection': 'Patch one diagnosed citation.', 'action': {
            'tool': 'correct_quotations',
            'edits': [{'path': paths[0], 'selection': {'source_id': 'deed', 'start': start, 'end': start+len(quote)}}],
        }})

    result = execute_tool_task(Journal(tmp_path, limits, provider), 'seat', packet, ReviewerResponse)
    assert len(calls) == 3
    assert [member.quote for member in result.relationships[0].routes[0].members] == [
        'First signed record.', 'Second signed record.',
    ]
    first = json.loads((tmp_path/'attempts/agent-seat-1.tool.json').read_text())
    assert first['diagnostic']['kind'] == 'quotation' and 'automatic_completion' not in first['feedback']
    assert execute_tool_task(Journal(tmp_path, limits, None, replay=True), 'seat', packet, ReviewerResponse) == result
