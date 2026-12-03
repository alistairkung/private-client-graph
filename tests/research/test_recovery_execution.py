"""Exercise the recovery executor independently of benchmark and provider access."""

import hashlib
import json
from dataclasses import replace

import httpx
import pytest
from pydantic import ValidationError

from private_client_graph.extraction.evidence_recovery import (
    RecoveryFlag, RecoveryPlanningResponse, RecoveryReassessmentPacket, RecoveryReassessmentResponse, RecoverySearchPlan,
)
from private_client_graph.extraction.reflector import VerifiedReflectionDecision
from private_client_graph.extraction.recovery_search import recovery_source_hashes, scan_recovery_sources
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult, SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.research.agent_designs import EVIDENCE_RECOVERY, get_agent_design
from private_client_graph.research.digests import value_digest
from private_client_graph.research.provider import (
    ModelRequest, ModelSettings, RECOVERY_OUTPUT_LIMIT, invoke_deepseek, json_request_envelope, request_messages,
)
from private_client_graph.research.recovery import recover_observation
from private_client_graph.research.recovery_inputs import (
    RecoveryCondition, RecoveryConditionCommitment, ordered_source_digest, planning_request, reassessment_request,
    request_digest,
)
from private_client_graph.research.recovery_envelopes import reassessment_envelope
from private_client_graph.research.recovery_origin import _flags
from private_client_graph.research.retrieval import RetrievalTool


def _condition(rationale='The register does not establish the operative date.'):
    quote = 'Tess is appointed trustee of Dale Trust.'
    sources = [Source(id='terms', title='Deed', text=quote),
               Source(id='register', title='Register',
                      text='The appointment takes effect on delivery. Delivery occurred on 18 September.')]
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
    from private_client_graph.research import benchmark_v4

    monkeypatch.setattr(benchmark_v4, 'load_workload', lambda *_: pytest.fail('Executor accessed evaluation custody'))

    def capture_scan(plan, sources):
        scanner_inputs.append((plan, sources))
        return scan_recovery_sources(plan, sources)

    retrieval = RetrievalTool('fixture-captured-literal-v1', capture_scan)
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

        result = recover_observation(condition, ModelSettings(), observe, parent_run_id='parent', discovery_run_id='upstream',
                                     retrieval=retrieval)
    assert len(calls) == 2 and len(scanner_inputs) == 1
    assert list(scanner_inputs[0][1]) == condition.sources
    assert result.audit.flags[0].decision.decision.reason == 'no_passages'
    assert result.state == condition.state


@pytest.mark.parametrize(('example_index', 'status'), [(0, 'search'), (1, 'skip')])
def test_planning_wire_prompt_demonstrates_both_strict_response_variants(example_index, status):
    request = planning_request(_condition().flags[0], ModelSettings())
    assert request.recovery_planning is not None

    def respond(http_request):
        body = json.loads(http_request.content)
        assert body['response_format'] == {'type': 'json_object'}
        system, user = body['messages']
        assert 'only top-level key is "decision"' in system['content']
        assert '"type": "json_object"' in system['content']
        assert all(limit in system['content'] for limit in ('1,000', '12 characters', '160 characters', '500 characters'))
        frozen_hash = dict(get_agent_design(EVIDENCE_RECOVERY).prompt_hashes)['recovery_planning']
        assert hashlib.sha256(system['content'].encode()).hexdigest() == frozen_hash
        assert set(json.loads(user['content'])) == {'version', 'flag'}
        examples = [json.loads(line) for line in system['content'].splitlines() if line.startswith('{')]
        assert len(examples) == 2
        assert [RecoveryPlanningResponse.model_validate(example).decision.status for example in examples] == [
            'search', 'skip']
        answer = examples[example_index]
        answer['decision']['flag_id'] = request.recovery_planning.flag.flag_id
        return httpx.Response(200, json={'id': 'planning-example', 'model': 'deepseek-flash', 'choices': [
            {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': json.dumps(answer)}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        response = invoke_deepseek(request, api_key='offline-only', http_client=client)
    assert response.error_type is None
    assert response.payload['decision']['status'] == status


@pytest.mark.parametrize('defect', [
    'transport_metadata', 'missing_wrapper', 'missing_flag', 'wrong_flag', 'missing_hints',
    'malformed_hint', 'blank_fact', 'invalid_skip_reason', 'ambiguous_action', 'duplicate_key',
])
def test_malformed_planning_wire_responses_never_unlock_search(defect):
    condition = _condition()
    flag = condition.flags[0]
    decision = {'flag_id': flag.flag_id, 'status': 'search',
                'missing_fact': 'Did Tess take office at Dale Trust before the checkpoint?',
                'hints': [{'id': 'h1', 'kind': 'phrase', 'text': 'appointment'}]}
    payload = {'decision': decision}
    if defect == 'transport_metadata':
        payload['type'] = 'json_object'
    elif defect == 'missing_wrapper':
        payload = decision
    elif defect == 'missing_flag':
        del decision['flag_id']
    elif defect == 'wrong_flag':
        decision['flag_id'] = 'flag-for-another-relationship'
    elif defect == 'missing_hints':
        del decision['hints']
    elif defect == 'malformed_hint':
        decision['hints'] = [{'id': 'h1', 'kind': 'sentence', 'text': 'appointment'}]
    elif defect == 'blank_fact':
        decision['missing_fact'] = ' \t'
    elif defect == 'invalid_skip_reason':
        payload['decision'] = dict(flag_id=flag.flag_id, status='skip', reason='unsupported',
                                   explanation='Only a vague concern was recorded.')
    elif defect == 'ambiguous_action':
        decision['reason'] = 'no_specific_fact'
    content = json.dumps(payload)
    if defect == 'duplicate_key':
        content = content.replace('"status": "search"', '"status": "search", "status": "skip"')

    def respond(_):
        return httpx.Response(200, json={'id': 'invalid-plan', 'model': 'deepseek-flash', 'choices': [
            {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': content}}]})

    calls = []
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        def observe(identity, request):
            calls.append(request.stage)
            response = invoke_deepseek(request, api_key='offline-only', http_client=client)
            return _receipt(identity, request, 'completed', response=response.model_dump(mode='json'))

        result = recover_observation(condition, ModelSettings(), observe, parent_run_id='parent',
            discovery_run_id='upstream', record_search=lambda *_: pytest.fail('Invalid planning dispatched search'))
    assert calls == ['recovery_planning']
    assert result.audit.flags[0].planning.status == 'invalid'
    assert result.audit.remaining_flag_ids == [flag.flag_id]
    assert result.state == condition.state


def test_retained_v1_request_uses_its_original_message_and_serialization():
    flag = _condition().flags[0]
    current = planning_request(flag, ModelSettings())
    old = planning_request(flag, ModelSettings(), version=1)
    retained = old.model_dump(mode='json')
    assert 'recovery_planning_version' not in retained
    replayed = ModelRequest.model_validate(retained)
    assert request_digest(replayed) == request_digest(old)
    assert request_digest(replayed) != request_digest(current)
    assert request_messages(replayed)[1:] == request_messages(current)[1:]
    assert 'Illustrative search answer' not in request_messages(replayed)[0][1]


def _reassess_through_wire(condition, reassess):
    flag_id = condition.flags[0].flag_id

    def respond(http_request):
        body = json.loads(http_request.content)
        system, user = body['messages']
        packet = json.loads(user['content'])
        assert body['response_format'] == {'type': 'json_object'} and 'tools' not in body
        if 'search' not in packet:
            answer = {'decision': {'flag_id': flag_id, 'status': 'search',
                'missing_fact': 'When did delivery occur?', 'hints': [
                    {'id': 'h1', 'kind': 'phrase', 'text': 'delivery'}]}}
        else:
            answer = reassess(system['content'], packet)

        return httpx.Response(200, json={'id': 'reassessment-example', 'model': 'deepseek-flash', 'choices': [
            {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': json.dumps(answer)}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        def observe(identity, request):
            response = invoke_deepseek(request, api_key='offline-only', http_client=client)
            return _receipt(identity, request, 'completed', response=response.model_dump(mode='json'))

        return recover_observation(condition, ModelSettings(), observe, parent_run_id='parent', discovery_run_id='upstream')


@pytest.mark.parametrize(('index', 'status'), [(0, 'confirm'), (1, 'remove'), (2, 'unresolved')])
def test_frozen_reassessment_wire_prompt_demonstrates_all_production_variants(index, status):
    condition = _condition()
    quoted = 'Delivery occurred on 18 September.'

    def reassess(system, packet):
        assert 'sole top-level key' in system and '"type": "json_object"' in system
        assert hashlib.sha256(system.encode()).hexdigest() == dict(
            get_agent_design(EVIDENCE_RECOVERY).prompt_hashes)['recovery_reassessment']
        examples = [line for line in system.splitlines() if line.startswith('{')]
        assert [RecoveryReassessmentResponse.model_validate_json(example).decision.status
                for example in examples] == ['confirm', 'remove', 'unresolved']
        assert all(RecoveryReassessmentResponse.model_validate_json(line).model_dump_json() == line for line in examples)
        assert quoted in packet['search']['passages'][0]['text']
        answer = json.loads(examples[index])
        decision = answer['decision']
        decision['flag_id'] = packet['flag']['flag_id']
        passage = packet['search']['passages'][0]['id']
        decision['passage_ids'] = [passage]
        if status == 'confirm':
            decision['attachments'] = [{'passage_id': passage, 'quotation': quoted,
                                        'explanation': 'The register records when delivery occurred.'}]
        return answer

    result = _reassess_through_wire(condition, reassess)
    audit = result.audit.flags[0]
    assert audit.reassessment.status == 'completed'
    assert audit.decision.decision.status == status
    if status == 'confirm':
        attachment, = audit.added_attachments
        assert result.audit.status == 'fully_recovered'
        assert result.audit.remaining_flag_ids == []
        assert result.candidates.relationships[0] == condition.candidates.relationships[0]
        assert (attachment.source_id, attachment.quotation) == ('register', quoted)
        assert condition.sources[1].text[attachment.start:attachment.end] == quoted
        assert any(e.source_id == 'register' and e.supporting_text == quoted for e in result.state.evidence)
    elif status == 'remove':
        assert result.state.relationships == []
    else:
        assert result.state == condition.state


@pytest.mark.parametrize('defect', [
    'missing_wrapper', 'string_decision', 'unexpected_type', 'missing_reason', 'missing_attachments',
    'invalid_status', 'unknown_passage', 'invented_quotation',
])
def test_invalid_reassessment_preserves_the_original_flag_relationship_and_evidence(defect):
    condition = _condition()

    def reassess(_, packet):
        passage = packet['search']['passages'][0]['id']
        decision = {'flag_id': packet['flag']['flag_id'], 'status': 'confirm',
            'rationale': 'Delivery was recorded.', 'passage_ids': [passage], 'attachments': []}
        if defect == 'missing_wrapper':
            return decision
        if defect == 'string_decision':
            return {'decision': 'confirm', **decision}
        if defect == 'unexpected_type':
            return {'decision': decision, 'type': 'json_object'}
        if defect == 'missing_reason':
            decision['status'] = 'unresolved'
            del decision['attachments']
        if defect == 'missing_attachments':
            del decision['attachments']
        if defect == 'invalid_status':
            decision['status'] = 'confirmed'
        if defect == 'unknown_passage':
            decision['passage_ids'] = ['unreturned']
        if defect == 'invented_quotation':
            decision['attachments'] = [{'passage_id': passage, 'quotation': 'Text absent from the Source',
                                        'explanation': 'This looks relevant.'}]
        return {'decision': decision}

    result = _reassess_through_wire(condition, reassess)
    assert result.audit.flags[0].reassessment.status == 'invalid'
    assert result.audit.status == 'unchanged'
    assert result.audit.remaining_flag_ids == [condition.flags[0].flag_id]
    assert result.state == condition.state
    assert result.candidates == condition.candidates


@pytest.mark.parametrize(('kind', 'hit'), [
    ('phrase', 'Kİſ'), ('document_reference', 'REF-AB123'), ('phrase', '\x01'), ('phrase', 'no such hit'),
])
def test_reassessment_preflight_bounds_serialized_requests_with_matches_or_none(kind, hit):
    texts = ['x' * 400 + ' KiS REF-A?123 \x01 ' + 'é' * 200 for _ in range(5)]
    sources = [Source(id=f'id-{n}', title='Source', text=text) for n, text in enumerate(texts)]
    condition = _condition()
    condition = replace(condition, sources=sources, commitment=condition.commitment.model_copy(
        update={'source_hashes': recovery_source_hashes(sources)}))
    flag = condition.flags[0]
    hints = [{'id': 'h' + chr(n) + '\x01' * 10, 'kind': 'phrase', 'text': '\x02' * 159 + 'Q'} for n in range(1, 8)]
    plan = RecoverySearchPlan.model_validate({'flag_id': flag.flag_id, 'status': 'search',
        'missing_fact': '\x03' * 999 + 'Q', 'hints': [{'id': 'hit', 'kind': kind, 'text': hit}, *hints]})
    search = scan_recovery_sources(plan, sources)
    assert bool(search.passages) == (hit != 'no such hit')
    packet = RecoveryReassessmentPacket(flag=flag, plan=plan, search=search)
    assert json_request_envelope(reassessment_request(packet, ModelSettings(), version=2)) <= reassessment_envelope(
        condition, 0, ModelSettings())
    legacy = reassessment_request(packet, ModelSettings(), version=1)
    assert 'recovery_reassessment_version' not in legacy.model_dump(mode='json')
    assert request_digest(ModelRequest.model_validate(legacy.model_dump(mode='json'))) == request_digest(legacy)
