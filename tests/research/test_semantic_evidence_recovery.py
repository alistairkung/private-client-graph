"""Provider-free tests for the two approved lossless response recoveries."""
import json

import httpx
import pytest

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.provider import ModelResponse
from private_client_graph.research.semantic_evidence.judging import (
    CandidatePair, JudgePacket, Quotation, make_packet,
)
from private_client_graph.research.semantic_evidence.recovery import recover_judgment
from private_client_graph.research.semantic_evidence.source_context import quotation_occurrences


REQUEST_HASH = 'a' * 64
RECEIPT_HASH = 'b' * 64
PLAN_HASH = 'c' * 64


def _response(payload):
    return ModelResponse(returned_model='deepseek-v4-pro', raw_response={
        'content': json.dumps(payload), 'response_metadata': {'finish_reason': 'stop'},
    })


def _packet(*, exact=False):
    member = Quotation(id='M1', source='S1', text='Nora Beck is a trustee of Wrenhollow Settlement.')
    quote = Quotation(id='Q1', source='S1', text=member.text if exact else 'Nora Beck accepted appointment.')
    edge = ('Nora Beck', 'trustee_of', 'Wrenhollow Settlement')
    occurrences = {quote.id: quotation_occurrences(quote.text, quote.id, quote.text)}
    if not exact:
        return make_packet(edge, (member,), (quote,), occurrences)
    return JudgePacket(relationship=edge, members=(member,), quotations=(quote,),
                       pairs=(), exact_context_pairs=(CandidatePair(member_id='M1', quotation_id='Q1'),),
                       occurrences=occurrences)


def _valid_partial(packet):
    occurrence, = packet.occurrences['Q1']
    return {'member_id': 'M1', 'quotation_id': 'Q1', 'verdict': 'Partially Equivalent',
            'reason': 'The quotation omits details.', 'material_differences': ['An omitted detail.'],
            'occurrences': [{'id': occurrence.id, 'basis': 'insufficient', 'citations': []}]}


def _valid_exact_review(packet):
    return {'member_id': 'M1', 'quotation_id': 'Q1', 'flags': []}


def test_exact_context_recovery_removes_only_the_surplus_semantic_decision():
    packet = _packet(exact=True)
    response = _response({'decisions': [_valid_partial(packet)],
                          'exact_context_reviews': [_valid_exact_review(packet)]})

    recovered = recover_judgment(packet, response, request_sha256=REQUEST_HASH,
        receipt_sha256=RECEIPT_HASH, source_plan_sha256=PLAN_HASH, source_run='retained-run')

    assert recovered.status == 'recovered'
    assert recovered.strict_validation_error == 'Every requested Source-matched pair must be assessed exactly once'
    assert recovered.rule == 'exact-context-surplus-decision-v1'
    assert recovered.judgment.decisions == ()
    assert len(recovered.judgment.exact_context_reviews) == 1
    assert recovered.original_response_content_sha256 == checksum(response.raw_response['content'].encode())
    assert recovered.receipt_sha256 == RECEIPT_HASH
    assert recovered.derived_validation_payload_sha256


@pytest.mark.parametrize('reviews', [[], [_valid_exact_review(_packet(exact=True))] * 2])
def test_exact_context_recovery_requires_exactly_one_review(reviews):
    packet = _packet(exact=True)
    response = _response({'decisions': [_valid_partial(packet)], 'exact_context_reviews': reviews})

    recovered = recover_judgment(packet, response, request_sha256=REQUEST_HASH,
        receipt_sha256=RECEIPT_HASH, source_plan_sha256=PLAN_HASH, source_run='retained-run')

    assert recovered.status == 'unresolved'
    assert recovered.judgment is None


@pytest.mark.parametrize('reviews', [[], [_valid_exact_review(_packet(exact=True))] * 2])
def test_missing_or_duplicate_exact_review_without_surplus_decision_is_unresolved(reviews):
    packet = _packet(exact=True)
    response = _response({'decisions': [], 'exact_context_reviews': reviews})

    recovered = recover_judgment(packet, response, request_sha256=REQUEST_HASH,
        receipt_sha256=RECEIPT_HASH, source_plan_sha256=PLAN_HASH, source_run='retained-run')

    assert recovered.status == 'unresolved'
    assert recovered.strict_validation_error == 'The requested exact context review is missing or invalid'
    assert recovered.judgment is None


def test_exact_context_recovery_rejects_an_unrelated_surplus_decision():
    packet = _packet(exact=True)
    decision = {**_valid_partial(packet), 'member_id': 'M2'}
    response = _response({'decisions': [decision], 'exact_context_reviews': [_valid_exact_review(packet)]})

    recovered = recover_judgment(packet, response, request_sha256=REQUEST_HASH,
        receipt_sha256=RECEIPT_HASH, source_plan_sha256=PLAN_HASH, source_run='retained-run')

    assert recovered.status == 'unresolved'
    assert recovered.judgment is None


def test_exact_context_recovery_requires_the_approved_strict_failure():
    packet = _packet(exact=True)
    decision = {**_valid_partial(packet), 'verdict': 'Unrecognized'}
    response = _response({'decisions': [decision], 'exact_context_reviews': [_valid_exact_review(packet)]})
    recovered = recover_judgment(packet, response, request_sha256=REQUEST_HASH,
        receipt_sha256=RECEIPT_HASH, source_plan_sha256=PLAN_HASH, source_run='retained-run')
    assert recovered.status == 'unresolved'
    assert recovered.strict_validation_error == 'Invalid equivalence judgment schema'


def test_exact_context_recovery_preserves_invalid_citation_failure():
    packet = _packet(exact=True)
    review = _valid_exact_review(packet)
    review['flags'] = [{'occurrence_id': 'Q1.1', 'reason': 'Qualification.',
                        'citation': {'span_id': 'Q1.1.missing', 'text': 'not in source'}}]
    response = _response({'decisions': [_valid_partial(packet)], 'exact_context_reviews': [review]})

    recovered = recover_judgment(packet, response, request_sha256=REQUEST_HASH,
        receipt_sha256=RECEIPT_HASH, source_plan_sha256=PLAN_HASH, source_run='retained-run')

    assert recovered.status == 'unresolved'
    assert recovered.judgment is None


def test_presentation_length_recovery_retains_complete_explanation_and_verdict():
    packet = _packet()
    decision = _valid_partial(packet)
    explanation = 'The complete documentary explanation. ' * 9
    assert len(explanation) > 300
    decision['material_differences'] = [explanation]
    response = _response({'decisions': [decision], 'exact_context_reviews': []})

    recovered = recover_judgment(packet, response, request_sha256=REQUEST_HASH,
        receipt_sha256=RECEIPT_HASH, source_plan_sha256=PLAN_HASH, source_run='retained-run')

    assert recovered.status == 'recovered'
    assert recovered.strict_validation_error == 'Each material difference must be concise and nonblank'
    assert recovered.rule == 'material-difference-presentation-length-v1'
    assert recovered.judgment.decisions[0].verdict == 'Partially Equivalent'
    assert recovered.judgment.decisions[0].material_differences == (explanation,)
    assert recovered.original_material_differences == (explanation,)


def test_presentation_length_recovery_keeps_invalid_citations_unresolved():
    packet = _packet()
    decision = _valid_partial(packet)
    decision['material_differences'] = ['A' * 301]
    decision['occurrences'][0]['basis'] = 'context_assisted'
    decision['occurrences'][0]['citations'] = [{'span_id': 'Q1.1.missing', 'text': 'invented'}]
    response = _response({'decisions': [decision], 'exact_context_reviews': []})

    recovered = recover_judgment(packet, response, request_sha256=REQUEST_HASH,
        receipt_sha256=RECEIPT_HASH, source_plan_sha256=PLAN_HASH, source_run='retained-run')

    assert recovered.status == 'unresolved'
    assert recovered.judgment is None


def test_recovery_requires_receipt_request_and_run_provenance():
    packet = _packet()
    with pytest.raises(ValueError, match='commitments'):
        recover_judgment(packet, _response({'decisions': [], 'exact_context_reviews': []}),
                         request_sha256='wrong', receipt_sha256=RECEIPT_HASH, source_plan_sha256=PLAN_HASH, source_run='run')


def test_deepseek_json_retains_metered_length_finish():
    from private_client_graph.research.provider import ModelSettings, invoke_deepseek_json

    completion = {'id': 'length-fixture', 'object': 'chat.completion', 'created': 1,
                  'model': 'deepseek-v4-pro', 'usage': {'prompt_tokens': 100,
                  'completion_tokens': 20, 'total_tokens': 120},
                  'choices': [{'index': 0, 'finish_reason': 'length',
                               'message': {'role': 'assistant', 'content': '{"complete":'}}]}
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=completion))) as client:
        result = invoke_deepseek_json('Return JSON', 'Scoped evidence',
            settings=ModelSettings(model='deepseek-v4-pro'), max_output_tokens=20,
            api_key='provider-free-test', base_url='https://api.deepseek.com', http_client=client)
    assert result.returned_model == 'deepseek-v4-pro'
    assert result.error_type == 'LengthFinishReasonError'
    assert result.raw_response['response_metadata']['finish_reason'] == 'length'
    assert result.usage.input_tokens == 100 and result.usage.output_tokens == 20
