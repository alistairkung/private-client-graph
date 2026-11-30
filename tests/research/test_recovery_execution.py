"""Exercise the recovery executor independently of benchmark and provider access."""

import json

import httpx
import pytest
from pydantic import ValidationError

from private_client_graph.extraction.evidence_recovery import RecoveryFlag
from private_client_graph.extraction.reflector import VerifiedReflectionDecision
from private_client_graph.extraction.recovery_search import recovery_source_hashes
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult, SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.research.digests import value_digest
from private_client_graph.research.provider import ModelSettings, RECOVERY_OUTPUT_LIMIT, invoke_deepseek
from private_client_graph.research.recovery import recover_observation
from private_client_graph.research.recovery_inputs import (
    RecoveryCondition, RecoveryConditionCommitment, ordered_source_digest,
)
from private_client_graph.research.recovery_origin import _flags


def _condition(rationale='The register does not establish the operative date.'):
    quote = 'Tess is appointed trustee of Dale Trust.'
    sources = [Source(id='terms', title='Deed', text=quote),
               Source(id='register', title='Register', text='The appointment takes effect on delivery.')]
    relationship = dict(source_name='Tess', relationship_type='trustee_of', target_name='Dale Trust')
    candidates = SourcedExtractionResult(relationships=[SourcedRelationshipCandidate.model_validate({
        **relationship, 'source_id': 'terms', 'supporting_text': quote})])
    state = build_canonical_state(candidates.relationships, sources=sources)
    decisions = [VerifiedReflectionDecision.model_validate(dict(relationship_id='r001', status='unresolved',
        rationale=rationale, relationship=relationship))]
    flags, commitments = _flags('parent', 'case', state, decisions, ModelSettings())
    commitment = RecoveryConditionCommitment(source_digest=ordered_source_digest(sources),
        source_hashes=recovery_source_hashes(sources), state_digest=value_digest(state.model_dump(mode='json')),
        candidates_digest=value_digest(candidates.model_dump(mode='json')), reflection_request_digest=None,
        reflection_receipt_digest=None, reflection_decisions_digest=None, inherited_status=None, flags=commitments)
    return RecoveryCondition(commitment, sources, state, candidates, flags)


def _receipt(identity, request, status, **fields):
    return {'attempt_id': identity, 'request': request.model_dump(mode='json'), 'status': status, **fields}


@pytest.mark.parametrize(('scenario', 'expected_status', 'expected_calls'), [
    ('skip', 'completed', 1), ('wrong_flag_skip', 'invalid', 1), ('uncertain', 'uncertain', 1),
    ('oversized', 'envelope_exceeded', 0),
])
def test_planning_outcomes_end_the_flag_without_search_or_reassessment(scenario, expected_status, expected_calls):
    condition = _condition('x' * 33_000) if scenario == 'oversized' else _condition()
    calls = []

    def observe(identity, request):
        calls.append(request.stage)
        if scenario == 'uncertain':
            return _receipt(identity, request, 'uncertain')
        flag_id = 'different-flag' if scenario == 'wrong_flag_skip' else condition.flags[0].flag_id
        return _receipt(identity, request, 'completed', response={'payload': {'decision': {
            'flag_id': flag_id, 'status': 'skip', 'reason': 'no_specific_fact', 'explanation': 'The rationale is vague.'}}})

    result = recover_observation(condition, ModelSettings(), observe, parent_run_id='parent', discovery_run_id='upstream',
                                  record_search=lambda *_: pytest.fail('Ineligible flag ran a search'))
    flag = result.audit.flags[0]
    assert calls == ['recovery_planning'] * expected_calls
    assert flag.planning.status == expected_status
    assert flag.reassessment is None and flag.search is None and not flag.applied
    assert result.audit.remaining_flag_ids == [flag.flag.flag_id]
    assert result.state == condition.state


def test_empty_search_uses_one_conditional_reassessment_and_no_retry(monkeypatch):
    condition = _condition()
    calls = []
    scanner_inputs = []
    from private_client_graph.research import recovery, benchmark_v4

    monkeypatch.setattr(benchmark_v4, 'load_workload', lambda *_: pytest.fail('Executor accessed evaluation custody'))
    scan = recovery.scan_recovery_sources

    def capture_scan(plan, sources, **kwargs):
        scanner_inputs.append((plan, sources))
        return scan(plan, sources, **kwargs)

    monkeypatch.setattr(recovery, 'scan_recovery_sources', capture_scan)
    flag_id = condition.flags[0].flag_id
    for key in ('expected_relationships', 'approved_routes', 'reviewer_decisions', 'evaluation_labels'):
        with pytest.raises(ValidationError, match='Extra inputs'):
            RecoveryFlag.model_validate({**condition.flags[0].model_dump(), key: f'private-{key}-sentinel'})

    def respond(http_request):
        body = json.loads(http_request.content)
        calls.append(body)
        assert body['max_tokens'] == RECOVERY_OUTPUT_LIMIT
        assert 'tools' not in body
        packet = json.loads(body['messages'][1]['content'])
        if 'search' not in packet:
            decision = {'flag_id': flag_id, 'status': 'search', 'missing_fact': 'Is there a dated delivery receipt?',
                        'hints': [{'id': 'h1', 'kind': 'phrase', 'text': 'missing receipt'}]}
        else:
            assert packet['search']['passages'] == []
            decision = {'flag_id': flag_id, 'status': 'unresolved', 'reason': 'no_passages',
                        'rationale': 'No returned passage establishes the date.', 'passage_ids': []}
        assert 'private-' not in body['messages'][1]['content']
        return httpx.Response(200, json={'id': 'provider-free', 'model': 'deepseek-flash', 'choices': [
            {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant',
                'content': json.dumps({'decision': decision})}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http_client:
        def observe(identity, request):
            response = invoke_deepseek(request, api_key='offline-only', http_client=http_client)
            return _receipt(identity, request, 'completed', response=response.model_dump(mode='json'))

        result = recover_observation(condition, ModelSettings(), observe, parent_run_id='parent', discovery_run_id='upstream')
    assert len(calls) == 2 and len(scanner_inputs) == 1
    assert scanner_inputs[0][1] == condition.sources
    assert result.audit.flags[0].decision.decision.reason == 'no_passages'
    assert result.state == condition.state
