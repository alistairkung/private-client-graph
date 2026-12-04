"""Deterministic, attributed passage boundaries over unchanged Source text."""
import re
from collections.abc import Sequence
from dataclasses import dataclass

from private_client_graph.models.source import Source

_UNITS = re.compile(r'\S+')
_LINE_BREAK = re.compile(r'\r\n|[\r\n\u2028\u2029]')


@dataclass(frozen=True, order=True)
class SourceInterval:
    source_id: str
    start: int
    end: int

    def text(self, source: Source) -> str:
        if source.id != self.source_id or not 0 <= self.start < self.end <= len(source.text):
            raise ValueError('Passage interval is outside its attributed Source')
        return source.text[self.start:self.end]


@dataclass(frozen=True)
class SourceChunker:
    capacity: int = 256
    overlap: int = 32
    version: str = 'source-chunker-v1'

    def __post_init__(self) -> None:
        if not 0 <= self.overlap < self.capacity:
            raise ValueError('Chunk overlap must be smaller than the positive capacity')

    def chunk(self, sources: Sequence[Source]) -> tuple[SourceInterval, ...]:
        ids = [source.id for source in sources]
        if len(set(ids)) != len(ids) or any(not value.strip() for value in ids):
            raise ValueError('Chunking requires unique nonblank Source IDs')
        return tuple(interval for source in sources for interval in self._chunk_source(source))

    def _chunk_source(self, source: Source) -> list[SourceInterval]:
        if not source.text:
            return []
        units = list(_UNITS.finditer(source.text))
        minimum = max((self.capacity + 1) // 2, self.overlap + 1)
        passages = []
        first, start = 0, 0
        while len(units) - first > self.capacity:
            last = max(range(first + minimum, first + self.capacity + 1), key=lambda gap: (
                _boundary_priority(source.text[units[gap - 1].end():units[gap].start()]), gap))
            passages.append(SourceInterval(source.id, start, units[last].start()))
            first = last - self.overlap
            start = units[first].start()
        passages.append(SourceInterval(source.id, start, len(source.text)))
        return passages


def _boundary_priority(gap: str) -> int:
    breaks = _LINE_BREAK.findall(gap)
    if '\u2029' in breaks or len(breaks) >= 2:
        return 2
    return int(bool(breaks))
