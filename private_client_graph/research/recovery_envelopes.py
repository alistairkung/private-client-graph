"""Provider-free preflight of exact planning and bounded reassessment inputs."""

import json

from private_client_graph.extraction.evidence_recovery import RecoveryHint, RecoveryReassessmentPacket, RecoverySearchPlan
from private_client_graph.extraction.recovery_search import RecoveryPassage, RecoverySearchRecord, RecoverySourceCoverage

from .provider import RECOVERY_INPUT_LIMIT, ModelRequest, ModelSettings, json_request_envelope
from .recovery_inputs import RecoveryCondition, RecoveryOrigin, planning_request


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
    # Allow the longest Source ID and offset widths on all 12 passages, even if the scan could not select them.
    widest_id = max((source.id for source in condition.sources), key=_json_bytes)
    widest_offset = max(len(source.text) for source in condition.sources)
    widest_passage = max((_widest_window(source.text, 960) for source in condition.sources), key=_json_bytes)
    passages = [RecoveryPassage(id=f'p{index:03d}', source_id=widest_id,
                start=widest_offset, end=widest_offset, text=widest_passage, hits=[]) for index in range(1, 13)]
    # Match counters can include both literal and partial matches at each position for each of eight hints.
    coverage = [RecoverySourceCoverage(source_id=source.id, eligible_hits=16 * len(source.text),
                covered_hits=16 * len(source.text), omitted_source_cap=16 * len(source.text),
                omitted_flag_cap=16 * len(source.text)) for source in condition.sources]
    search = RecoverySearchRecord(flag_id=flag.flag_id, source_ids=[source.id for source in condition.sources],
        source_hashes=condition.commitment.source_hashes, passages=passages, coverage=coverage,
        hints_with_passages=hint_ids)
    packet = RecoveryReassessmentPacket(flag=flag, plan=plan, search=search)
    request = ModelRequest(stage='recovery_reassessment', source='', settings=settings, recovery_reassessment=packet)
    # The synthetic unique hint IDs used one single-byte digit where six bytes may be possible. Count twice.
    return json_request_envelope(request) + 2 * len(hint_ids) * 5


def _json_bytes(text: str) -> int:
    return len(json.dumps(text, ensure_ascii=False).encode()) - 2


def _widest_window(text: str, maximum: int) -> str:
    if len(text) <= maximum:
        return text
    sizes = [_json_bytes(character) for character in text]
    current = best = sum(sizes[:maximum])
    start = 0
    for position in range(maximum, len(text)):
        current += sizes[position] - sizes[position - maximum]
        if current > best:
            start, best = position - maximum + 1, current
    return text[start:start + maximum]
