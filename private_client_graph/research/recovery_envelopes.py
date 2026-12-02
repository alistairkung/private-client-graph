"""Provider-free preflight of exact planning and bounded reassessment inputs."""

import json
from collections.abc import Callable

from private_client_graph.extraction.evidence_recovery import RecoveryHint, RecoveryReassessmentPacket, RecoverySearchPlan
from private_client_graph.extraction.recovery_search import RecoveryPassage, RecoverySearchRecord, RecoverySourceCoverage

from .provider import RECOVERY_INPUT_LIMIT, ModelSettings, json_request_envelope
from .recovery_inputs import RecoveryCondition, RecoveryOrigin, planning_request, reassessment_request


def require_recovery_envelopes(origin: RecoveryOrigin, settings: ModelSettings) -> None:
    for sample_id, condition in origin.conditions.items():
        for index, flag in enumerate(condition.flags):
            planning_bound = json_request_envelope(planning_request(flag, settings, version=condition.planning_version))
            if max(planning_bound, reassessment_envelope(condition, index, settings)) > RECOVERY_INPUT_LIMIT:
                raise ValueError(f'Recovery request envelope exceeds the frozen limit for {sample_id}')


def reassessment_envelope(condition: RecoveryCondition, flag_index: int, settings: ModelSettings) -> int:
    """Bound rendered input across every legal plan and scan for these frozen Sources."""
    flag = condition.flags[flag_index]
    # JSON encodes a control character as six bytes. This also bounds any UTF-8 code point.
    expanded = '\x01'
    hint_ids = [expanded * 11 + str(index) for index in range(8)]
    plan = RecoverySearchPlan(flag_id=flag.flag_id, status='search', missing_fact=expanded * 1000,
        hints=[RecoveryHint(id=identity, kind='document_reference', text=expanded * 160) for identity in hint_ids])
    passages = _passage_bounds(condition)
    # Match counters can include both literal and partial matches at each position for each of eight hints.
    coverage = [RecoverySourceCoverage(source_id=source.id, eligible_hits=16 * len(source.text),
                covered_hits=16 * len(source.text), omitted_source_cap=16 * len(source.text),
                omitted_flag_cap=16 * len(source.text)) for source in condition.sources]
    search = RecoverySearchRecord(flag_id=flag.flag_id, source_ids=[source.id for source in condition.sources],
        source_hashes=condition.commitment.source_hashes, passages=passages, coverage=coverage,
        hints_with_passages=hint_ids)
    packet = RecoveryReassessmentPacket(flag=flag, plan=plan, search=search)
    request = reassessment_request(packet, settings, version=condition.reassessment_version)
    # The synthetic unique hint IDs used one single-byte digit where six bytes may be possible. Count twice.
    bound = json_request_envelope(request) + 2 * len(hint_ids) * 5
    if condition.reassessment_version == 1:
        return bound

    # Returned passages require at least one matching hint. Its serialized text is bounded
    # by a 160-character Source span, including possible case variants and obscured references.
    matched_hint_bytes = max(sum(map(_matching_hint_character_bytes, _widest_window(
        source.text, 160, _matching_hint_character_bytes))) for source in condition.sources)
    with_passages = bound - (160 * 6 - matched_hint_bytes)
    empty = packet.model_copy(update={'search': search.model_copy(update={'passages': [], 'hints_with_passages': []})})
    without_passages = json_request_envelope(
        reassessment_request(empty, settings, version=condition.reassessment_version)) + len(hint_ids) * 5
    return max(with_passages, without_passages)


def _passage_bounds(condition: RecoveryCondition) -> list[RecoveryPassage]:
    if condition.reassessment_version == 1:
        # Reproduce the original pilot envelope byte for byte.
        widest_id = max((source.id for source in condition.sources), key=_json_bytes)
        widest_offset = max(len(source.text) for source in condition.sources)
        widest_text = max((_widest_window(source.text, 960) for source in condition.sources), key=_json_bytes)
        return [RecoveryPassage(id=f'p{index:03d}', source_id=widest_id, start=widest_offset,
                end=widest_offset, text=widest_text, hits=[]) for index in range(1, 13)]
    # Each Source contributes at most three passages to the largest possible twelve.
    bounds = [RecoveryPassage(id='p001', source_id=source.id, start=len(source.text), end=len(source.text),
                              text=_widest_window(source.text, 960), hits=[])
              for source in condition.sources]
    def rendered_bytes(passage: RecoveryPassage) -> int:
        return len(json.dumps(passage.model_dump(exclude={'hits'}), ensure_ascii=False, separators=(',', ':')).encode())

    ranked = sorted(bounds, key=rendered_bytes, reverse=True)
    return [bound for bound in ranked for _ in range(3)][:12]


def _matching_hint_character_bytes(character: str) -> int:
    # A question mark may match one alphanumeric character in an obscured reference.
    if character == '?' or not character.isascii():
        return 4
    # Unicode re.IGNORECASE can match İ, ı, ſ or K against these ASCII letters.
    if character in 'iIkKsS':
        return 3
    return _json_bytes(character)


def _json_bytes(text: str) -> int:
    return len(json.dumps(text, ensure_ascii=False).encode()) - 2


def _widest_window(text: str, maximum: int, weight: Callable[[str], int] = _json_bytes) -> str:
    if len(text) <= maximum:
        return text
    sizes = [weight(character) for character in text]
    current = best = sum(sizes[:maximum])
    start = 0
    for position in range(maximum, len(text)):
        current += sizes[position] - sizes[position - maximum]
        if current > best:
            start, best = position - maximum + 1, current
    return text[start:start + maximum]
