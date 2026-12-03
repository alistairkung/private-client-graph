import json
from pathlib import Path

from private_client_graph.research.benchmark_v5.agent_execution import execute_tool_task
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
    limits = Limits.model_validate({'tool_execution': {'stages': ['review'], 'model_turns': 4, 'tool_actions': 4}})
    action = {'tool': 'correct_quotations', 'edits': []}
    for path in fixture['paths']:
        item = prior_proposal
        for segment in path:
            item = item[segment]
        action['edits'].append({'path': path, **item})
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
        assert context['feedback']['status'] == 'applied'
        return ProviderResponse(output={'reflection': 'Validate and submit the corrected citations.',
                                        'action': {'tool': 'submit'}})

    def validate(value):
        canonicalize_review(value, source_ids=[source['id'] for source in payload['sources']])

    result = execute_tool_task(Journal(tmp_path, limits, provider), 'seat', packet, ReviewerResponse, validate=validate)
    assert len(requests) == 5
    assert [opinion.edge for opinion in result.relationships] == [row.edge for row in ReviewerResponse.model_validate(initial).relationships]
    replay = execute_tool_task(Journal(tmp_path, limits, None, replay=True), 'seat', packet, ReviewerResponse,
                               validate=validate)
    assert replay == result


def test_reconsideration_requires_preapproval_and_uses_original_sources(tmp_path):
    import pytest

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
            if enabled:
                assert context['feedback']['status'] == 'applied'
                return ProviderResponse(output={'reflection': 'Submit the now-valid assessment.',
                                                'action': {'tool': 'submit'}})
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
        assert len(calls) == 3


def test_tool_policy_accepts_valid_uncertainty_without_a_recovery_turn(tmp_path):
    limits = Limits.model_validate({'tool_execution': {'stages': ['review']}})
    packet = stage_packet('review', {'sources': []}, ModelRoute(), ReviewerResponse)
    valid = {'relationships': [], 'unresolved': ['The documentary appointment date is unclear.'], 'contradictions': []}
    result = execute_tool_task(Journal(tmp_path, limits, lambda p: ProviderResponse(output=valid)),
                               'seat', packet, ReviewerResponse)
    assert result.unresolved == valid['unresolved']
    assert len(list((tmp_path/'attempts').glob('*.start.json'))) == 1


def test_tool_task_resumes_without_redispatching_an_uncertain_turn(tmp_path):
    import pytest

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
