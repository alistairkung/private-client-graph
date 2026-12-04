from private_client_graph.research.benchmark_v5.contracts import Limits, ModelRoute
from private_client_graph.research.benchmark_v5.providers import ProviderResponse
from private_client_graph.research.benchmark_v5.remediation import execute_task
from private_client_graph.research.benchmark_v5.reviewer import ReviewerResponse, canonicalize_review
from private_client_graph.research.benchmark_v5.storage import Journal
from private_client_graph.research.benchmark_v5.workflow import stage_packet


def test_one_authorized_action_can_address_multiple_invalid_endpoints_and_replay(tmp_path):
    sources = [
        {'id': 'letter-A', 'title': 'Signed letter', 'text': 'Alex Bell is the trustee of Alder Trust.'},
        {'id': 'letter-B', 'title': 'Diary', 'text': 'I attended a family meeting.'},
    ]
    limits = Limits.model_validate({'attempts': 2, 'remediation': {
        'stages': ['review'], 'reviewer_reconsideration': True,
    }})
    packet = stage_packet('review', {'sources': sources, 'cutoff': '2025-01-01'}, ModelRoute(), ReviewerResponse)
    opinions = []
    for actor, trust in (('letter-A', 'Alder Trust'), ('letter-B', 'Birch Trust')):
        opinions.append({'source': actor, 'predicate': 'trustee_of', 'target': trust, 'position': 'support',
                         'confidence': 'low', 'timing': 'at cutoff', 'reason': 'Draft assessment',
                         'routes': [{'complete': True, 'members': [
                             {'source_id': actor, 'quote': 'A mismatched original quotation'}]}]})
    calls = []

    def provider(request):
        calls.append(request)
        if len(calls) == 1:
            return ProviderResponse(output={'relationships': opinions, 'unresolved': [], 'contradictions': []})
        diagnostic = request.payload['remediation']['diagnostic']
        assert diagnostic['kind'] == 'endpoint_representation' and len(diagnostic['edges']) == 2
        assert request.payload['original_input'] == packet.payload
        return ProviderResponse(output={
            'action': 'reconsider_own_review', 'reflection': 'The first letter names a trustee. The diary does not.',
            'artifact': {
                'relationships': [{**opinions[0], 'source': 'Alex Bell', 'reason': 'The first letter names Alex Bell.', 'routes': [{
                    'complete': True, 'members': [{'source_id': 'letter-A',
                                                   'quote': 'Alex Bell is the trustee of Alder Trust.'}],
                }]}],
                'unresolved': ['letter-B identifies neither the trustee nor a role in Birch Trust.'],
                'contradictions': [],
            },
        })

    def validate(response):
        canonicalize_review(response, source_ids=('letter-A', 'letter-B'))

    result = execute_task(Journal(tmp_path, limits, provider), 'seat1', packet, ReviewerResponse, validate=validate)
    assert len(calls) == 2
    assert result.relationships[0].source == 'Alex Bell'
    assert result.unresolved == ['letter-B identifies neither the trustee nor a role in Birch Trust.']
    replay = execute_task(Journal(tmp_path, limits, None, replay=True), 'seat1', packet, ReviewerResponse, validate=validate)
    assert replay == result
