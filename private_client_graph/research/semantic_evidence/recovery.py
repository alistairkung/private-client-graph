"""Lossless, provenance-bound recovery for approved response-format defects."""
import json
import re
from typing import Any, Literal

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.provider import ModelResponse

from .judging import ExactContextReview, JudgePacket, Judgment, SYSTEM_PROMPT, _validate_exact_reviews, parse_judgment
from .source_context import Contract

RecoveryRule = Literal['exact-context-surplus-decision-v1', 'material-difference-presentation-length-v1']
_SHA256 = re.compile(r'^[0-9a-f]{64}$')


class JudgmentRecovery(Contract):
    """Retain the strict outcome alongside any provenance-bound derived finding."""

    version: Literal['semantic-judgment-recovery-v1'] = 'semantic-judgment-recovery-v1'
    status: Literal['strictly_valid', 'recovered', 'unresolved'] = 'unresolved'
    strict_validation_error: str | None = None
    rule: RecoveryRule | None = None
    warning: str | None = None
    source_run: str
    source_plan_sha256: str
    request_sha256: str
    receipt_sha256: str
    original_response_content_sha256: str
    derived_validation_payload_sha256: str | None = None
    judgment: Judgment | None = None
    original_material_differences: tuple[str, ...] = ()


def recover_judgment(packet: JudgePacket, response: ModelResponse, *, request_sha256: str,
                     receipt_sha256: str, source_plan_sha256: str, source_run: str,
                     system_prompt: str = SYSTEM_PROMPT) -> JudgmentRecovery:
    """Validate strictly first, then apply only a specifically approved recovery."""
    if (not source_run.strip()
            or not all(_SHA256.fullmatch(value) for value in (request_sha256, receipt_sha256, source_plan_sha256))):
        raise ValueError('Judgment recovery requires Source Run, request, and sealed receipt commitments')
    content = response.raw_response.get('content')
    original = JudgmentRecovery(source_run=source_run, source_plan_sha256=source_plan_sha256,
        request_sha256=request_sha256, receipt_sha256=receipt_sha256,
        original_response_content_sha256=checksum(content.encode() if isinstance(content, str) else b''))
    try:
        judgment = parse_judgment(packet, response, system_prompt=system_prompt)
        if packet.exact_context_pairs and not judgment.exact_context_reviews:
            raise ValueError('The requested exact context review is missing or invalid')
        return original.model_copy(update={'status': 'strictly_valid', 'judgment': judgment})
    except ValueError as error:
        original = original.model_copy(update={'strict_validation_error': str(error)})

    try:
        payload = _response_payload(response)
    except ValueError:
        return original
    if (original.strict_validation_error == 'Every requested Source-matched pair must be assessed exactly once'
            and _is_exact_context_surplus(packet, payload)):
        return _recover_exact_context(original, packet, response, payload, system_prompt)
    if original.strict_validation_error == 'Each material difference must be concise and nonblank':
        return _recover_explanation(original, packet, response, system_prompt)
    return original


def _response_payload(response: ModelResponse) -> dict:
    if response.raw_response.get('response_metadata', {}).get('finish_reason') != 'stop':
        raise ValueError('Provider did not finish the JSON response normally')
    content = response.raw_response.get('content')
    if not isinstance(content, str):
        raise ValueError('Provider response did not contain JSON text')
    payload = json.loads(content, object_pairs_hook=_unique_object)
    if not isinstance(payload, dict):
        raise ValueError('Provider response did not contain a JSON object')
    return payload


def _unique_object(entries: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(entries)
    if len(result) != len(entries):
        raise ValueError('A recovery response must have unique JSON object keys')
    return result


def _is_exact_context_surplus(packet: JudgePacket, payload: dict) -> bool:
    if len(packet.exact_context_pairs) != 1 or packet.pairs:
        return False
    reviews = payload.get('exact_context_reviews')
    decisions = payload.get('decisions')
    if not isinstance(reviews, list) or len(reviews) != 1 or not isinstance(decisions, list) or len(decisions) != 1:
        return False
    decision, review = decisions[0], reviews[0]
    if not isinstance(decision, dict) or not isinstance(review, dict):
        return False
    pair = packet.exact_context_pairs[0]
    required = {'verdict', 'reason', 'material_differences', 'occurrences'}
    return (decision.get('member_id') == pair.member_id
            and decision.get('quotation_id') == pair.quotation_id
            and required <= decision.keys()
            and review.get('member_id') == pair.member_id
            and review.get('quotation_id') == pair.quotation_id)


def _recover_exact_context(original: JudgmentRecovery, packet: JudgePacket, response: ModelResponse,
                           payload: dict, system_prompt: str) -> JudgmentRecovery:
    content = json.dumps({**payload, 'decisions': []}, ensure_ascii=False)
    derived_response = response.model_copy(update={'raw_response': {
        **response.raw_response, 'content': content,
    }})
    try:
        reviews = tuple(ExactContextReview.model_validate(row) for row in payload['exact_context_reviews'])
        _validate_exact_reviews(packet, reviews)
        derived = parse_judgment(packet, derived_response, system_prompt=system_prompt)
    except ValueError:
        return original
    return original.model_copy(update={
        'status': 'recovered', 'rule': 'exact-context-surplus-decision-v1',
        'warning': 'Removed one unrequested semantic decision from the derived exact-context validation representation.',
        'derived_validation_payload_sha256': checksum(content.encode()), 'judgment': derived,
    })


def _recover_explanation(original: JudgmentRecovery, packet: JudgePacket, response: ModelResponse,
                         system_prompt: str) -> JudgmentRecovery:
    try:
        derived = parse_judgment(packet, response, system_prompt=system_prompt,
                                 allow_long_material_differences=True)
    except ValueError:
        return original
    differences = tuple(text for decision in derived.decisions for text in decision.material_differences)
    if not any(len(text) > 300 for text in differences):
        return original
    return original.model_copy(update={
        'status': 'recovered', 'rule': 'material-difference-presentation-length-v1',
        'warning': 'A material-difference explanation exceeds 300 characters and is retained in full.',
        'derived_validation_payload_sha256': original.original_response_content_sha256,
        'original_material_differences': differences, 'judgment': derived,
    })
