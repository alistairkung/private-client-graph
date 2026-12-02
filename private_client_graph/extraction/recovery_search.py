"""Frozen literal scanning with exact Unicode offsets and replayable coverage limits."""
import hashlib
import re
from collections.abc import Mapping, Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from private_client_graph.models.source import Source

class SearchHint(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def text(self) -> str: ...


class SearchPlan(Protocol):
    @property
    def flag_id(self) -> str: ...
    @property
    def hints(self) -> Sequence[SearchHint]: ...


class SearchModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class RecoveryHit(SearchModel):
    hint_id: str
    match_type: Literal['literal', 'partial_reference']
    start: int
    end: int


class RecoveryPassage(SearchModel):
    id: str
    source_id: str
    start: int
    end: int
    text: str
    hits: list[RecoveryHit]


class RecoverySourceCoverage(SearchModel):
    source_id: str
    eligible_hits: int
    covered_hits: int
    omitted_source_cap: int
    omitted_flag_cap: int


class RecoverySearchRecord(SearchModel):
    version: Literal[1] = 1
    flag_id: str
    source_ids: list[str]
    source_hashes: dict[str, str]
    context_characters: Literal[400] = 400
    window_characters: Literal[960] = 960
    passages_per_source: Literal[3] = 3
    passages_per_flag: Literal[12] = 12
    passages: list[RecoveryPassage]
    coverage: list[RecoverySourceCoverage]
    hints_with_passages: list[str]


def recovery_source_hashes(sources: Sequence[Source]) -> dict[str, str]:
    if not sources or any(not source.id.strip() for source in sources) or len({s.id for s in sources}) != len(sources):
        raise ValueError('Recovery requires nonempty unique Source IDs')
    return {source.id: hashlib.sha256(source.text.encode('utf-8')).hexdigest() for source in sources}


def scan_recovery_sources(plan: SearchPlan, sources: Sequence[Source], *,
                          expected_source_hashes: Mapping[str, str] | None = None) -> RecoverySearchRecord:
    hashes = recovery_source_hashes(sources)
    if expected_source_hashes is not None and hashes != dict(expected_source_hashes):
        raise ValueError('Frozen Source hash mismatch')
    ranked = _ranked_hits(plan, sources)
    windows: list[tuple[int, int, int]] = []
    for _, source_index, start, end, _, _ in ranked:
        if any(index == source_index and left <= start and end <= right for index, left, right in windows):
            continue
        if len(windows) >= 12 or sum(index == source_index for index, _, _ in windows) >= 3:
            continue
        text = sources[source_index].text
        left, right = max(0, start - 400), min(len(text), end + 400)
        right = min(right, left + 960)
        windows.append((source_index, left, right))
    passages = []
    for index, (source_index, left, right) in enumerate(sorted(windows), 1):
        hits = [hit for _, si, start, end, _, hit in ranked
                if si == source_index and left <= start and end <= right]
        passages.append(RecoveryPassage(id=f'p{index:03d}', source_id=sources[source_index].id,
            start=left, end=right, text=sources[source_index].text[left:right], hits=hits))
    coverage = []
    for source_index, source in enumerate(sources):
        hits = [hit for _, si, _, _, _, hit in ranked if si == source_index]
        covered = [hit for hit in hits if any(p.source_id == source.id and p.start <= hit.start
                                             and hit.end <= p.end for p in passages)]
        omitted = len(hits) - len(covered)
        source_capped = sum(index == source_index for index, _, _ in windows) >= 3
        coverage.append(RecoverySourceCoverage(source_id=source.id, eligible_hits=len(hits),
            covered_hits=len(covered), omitted_source_cap=omitted if source_capped else 0,
            omitted_flag_cap=0 if source_capped else omitted))
    covered_hints = {hit.hint_id for passage in passages for hit in passage.hits}
    return RecoverySearchRecord(flag_id=plan.flag_id, source_ids=[s.id for s in sources], source_hashes=hashes,
        passages=passages, coverage=coverage, hints_with_passages=[h.id for h in plan.hints if h.id in covered_hints])


def verify_recovery_spans(record: RecoverySearchRecord, sources: Sequence[Source]) -> None:
    """Verify attributed returned spans without executing the scanner a second time."""
    if record.source_ids != [source.id for source in sources] or record.source_hashes != recovery_source_hashes(sources):
        raise ValueError('Frozen Source hash or order mismatch')
    texts = {source.id: source.text for source in sources}
    if len(record.passages) > 12 or len({p.id for p in record.passages}) != len(record.passages):
        raise ValueError('Invalid recovery passage inventory')
    for passage in record.passages:
        if passage.source_id not in texts or not 0 <= passage.start < passage.end <= len(texts[passage.source_id]):
            raise ValueError('Invalid recovery passage Source or offsets')
        if passage.end - passage.start > 960 or texts[passage.source_id][passage.start:passage.end] != passage.text:
            raise ValueError('Recovery passage is not an exact bounded Source span')
        if sum(p.source_id == passage.source_id for p in record.passages) > 3:
            raise ValueError('Recovery passage Source cap exceeded')


def verify_recovery_search(record: RecoverySearchRecord, plan: SearchPlan, sources: Sequence[Source]) -> None:
    expected = scan_recovery_sources(plan, sources, expected_source_hashes=record.source_hashes)
    if record != expected:
        raise ValueError('Recovery search does not replay against frozen Sources')


def _ranked_hits(plan: SearchPlan, sources: Sequence[Source]
                 ) -> list[tuple[int, int, int, int, int, RecoveryHit]]:
    ranked = []
    for hint_index, hint in enumerate(plan.hints):
        identifier = hint.kind in ('document_reference', 'clause_identifier')
        boundary = r'(?<![\w-])' if identifier else ''
        ending = r'(?![\w-])' if identifier else ''
        patterns: list[tuple[int, Literal['literal', 'partial_reference'], str]] = [
            (0 if identifier else 2, 'literal', re.escape(hint.text))]
        if (hint.kind == 'document_reference' and '?' not in hint.text
                and sum(character.isalnum() for character in hint.text) >= 5):
            for position, character in enumerate(hint.text):
                if character.isalnum():
                    obscured = re.escape(hint.text[:position]) + r'\?' + re.escape(hint.text[position + 1:])
                    patterns.append((1, 'partial_reference', obscured))
        for rank, match_type, pattern in patterns:
            for source_index, source in enumerate(sources):
                for match in re.finditer(boundary + pattern + ending, source.text, re.IGNORECASE):
                    hit = RecoveryHit(hint_id=hint.id, match_type=match_type, start=match.start(), end=match.end())
                    ranked.append((rank, source_index, hit.start, hit.end, hint_index, hit))
    return sorted(ranked, key=lambda row: row[:5])
