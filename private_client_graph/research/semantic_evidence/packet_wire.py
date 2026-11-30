"""Render an equivalent judge request with shared, Source-scoped context text."""
import json
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .source_context import SourceContextSpan

if TYPE_CHECKING:
    from .judging import JudgePacket


@dataclass
class _ContextBlock:
    source: str
    start: int
    text: str


def compact_packet_json(packet: 'JudgePacket') -> str:
    """Keep every approved span boundary while serializing overlapping text once."""
    sources = {quote.id: quote.source for quote in packet.quotations}
    by_source: dict[str, list[SourceContextSpan]] = defaultdict(list)
    for quote_id, occurrences in packet.occurrences.items():
        by_source[sources[quote_id]].extend(span for occurrence in occurrences for span in occurrence.spans)
    blocks, references = _shared_context(by_source)
    return json.dumps({
        'relationship': packet.relationship,
        'members': [(quote.id, quote.source, quote.text) for quote in packet.members],
        'quotations': [(quote.id, quote.source, quote.text) for quote in packet.quotations],
        'pairs': [(pair.member_id, pair.quotation_id) for pair in packet.pairs],
        'exact_context_pairs': [(pair.member_id, pair.quotation_id) for pair in packet.exact_context_pairs],
        'context': [(block.source, block.start, block.text) for block in blocks],
        'occurrences': {
            quote_id: [(occurrence.id, occurrence.start, [references[sources[quote_id], span.id]
                        for span in occurrence.spans]) for occurrence in occurrences]
            for quote_id, occurrences in packet.occurrences.items()
        },
    }, ensure_ascii=False, separators=(',', ':'))


def _shared_context(by_source: dict[str, list[SourceContextSpan]]) -> tuple[
        list[_ContextBlock], dict[tuple[str, str], list[str | int]]]:
    blocks: list[_ContextBlock] = []
    references: dict[tuple[str, str], list[str | int]] = {}
    for source, spans in by_source.items():
        for span in sorted(spans, key=lambda span: (span.start, span.id)):
            if not blocks or blocks[-1].source != source or span.start > blocks[-1].start + len(blocks[-1].text):
                blocks.append(_ContextBlock(source, span.start, span.text))
            block = blocks[-1]
            offset = span.start - block.start
            overlap = min(len(block.text) - offset, len(span.text))
            if block.text[offset:offset + overlap] != span.text[:overlap]:
                raise ValueError('Overlapping spans disagree about verified Source text')
            block.text += span.text[overlap:]
            reference: list[str | int] = [span.id, len(blocks) - 1, offset, len(span.text)]
            if span.clause is not None:
                reference.append(span.clause)
            references[source, span.id] = reference
    return blocks, references
