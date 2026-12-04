"""Versioned retrieval dependencies for verified, attributed Source spans."""
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
import json
from typing import Protocol
import unicodedata

from private_client_graph.extraction.evidence_recovery import RecoverySearchPlan
from private_client_graph.extraction.recovery_search import RecoverySearchRecord, scan_recovery_sources, verify_recovery_spans
from private_client_graph.models.source import Source

from .digests import value_digest
from .source_passages import SourceInterval


@dataclass(frozen=True)
class RetrievalTool:
    version: str
    retrieve: Callable[[RecoverySearchPlan, Sequence[Source]], RecoverySearchRecord]

    def search(self, plan: RecoverySearchPlan, sources: Sequence[Source]) -> RecoverySearchRecord:
        record = self.retrieve(plan.model_copy(deep=True), tuple(source.model_copy(deep=True) for source in sources))
        return _verify(record, plan, sources)


LITERAL_SOURCE_TOOL = RetrievalTool('literal-source-search-v1', scan_recovery_sources)


@dataclass(frozen=True)
class RecordedRetrieval:
    """An alternate retrieval binding with no executable code or transport."""

    version: str
    responses: bytes

    @classmethod
    def freeze(cls, version: str,
               fixtures: Iterable[tuple[RecoverySearchPlan, Sequence[Source], RecoverySearchRecord]]) -> 'RecordedRetrieval':
        responses = {}
        for plan, sources, record in fixtures:
            key = _query_commitment(plan, sources)
            if key in responses:
                raise ValueError('Duplicate recorded retrieval input')
            responses[key] = _verify(record, plan, sources).model_dump(mode='json')
        return cls(version, json.dumps(responses, sort_keys=True).encode())

    @property
    def commitment(self) -> str:
        return f'{self.version}:{value_digest(json.loads(self.responses))}'

    def search(self, plan: RecoverySearchPlan, sources: Sequence[Source]) -> RecoverySearchRecord:
        expected = json.loads(self.responses).get(_query_commitment(plan, sources))
        if expected is None:
            raise ValueError('Missing recorded retrieval outcome for the verified query and Sources')
        return _verify(RecoverySearchRecord.model_validate(expected), plan, sources)


def _query_commitment(plan: RecoverySearchPlan, sources: Sequence[Source]) -> str:
    return value_digest([plan.model_dump(mode='json'), [source.model_dump(mode='json') for source in sources]])


def _verify(record: RecoverySearchRecord, plan: RecoverySearchPlan, sources: Sequence[Source]) -> RecoverySearchRecord:
    if record.flag_id != plan.flag_id:
        raise ValueError('Retrieved passages belong to a different relationship')
    verify_recovery_spans(record, sources)
    return record


LexicalTokenizer = Callable[[str], tuple[str, ...]]
LEXICAL_TOKENIZER_VERSION = 'documentary-lexical-v1'


@dataclass(frozen=True)
class RankedPassage:
    interval: SourceInterval
    score: float


class PassageIndex(Protocol):
    def rank(self, query: Sequence[str]) -> tuple[RankedPassage, ...]: ...


@dataclass(frozen=True)
class RankedRetrievalTool:
    version: str
    index: Callable[[Sequence[Source], Sequence[SourceInterval], LexicalTokenizer], PassageIndex]


def lexical_tokens(text: str) -> tuple[str, ...]:
    terms = []
    current: list[str] = []
    for character in unicodedata.normalize('NFKC', text).casefold():
        category = unicodedata.category(character)[0]
        if category in ('L', 'N') or (category == 'M' and current):
            current.append(character)
        elif current:
            terms.append(''.join(current))
            current.clear()
    if current:
        terms.append(''.join(current))
    return tuple(terms)
