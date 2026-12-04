"""The pinned, CPU-only Lucene variant behind PCG's ranked retrieval interface."""
import math
from collections.abc import Sequence
from dataclasses import dataclass

import bm25s  # type: ignore[import-untyped]

from private_client_graph.models.source import Source

from .retrieval import LexicalTokenizer, RankedPassage, RankedRetrievalTool
from .source_passages import SourceInterval

BM25_SETTINGS: dict[str, str | int | float | bool] = {
    'method': 'lucene', 'idf_method': 'lucene', 'k1': 1.2, 'b': 0.75,
    'dtype': 'float64', 'int_dtype': 'int32', 'backend': 'numpy',
    'csc_backend': 'numpy', 'auto_compile': False,
}


@dataclass(frozen=True)
class BM25Index:
    intervals: tuple[SourceInterval, ...]
    scorer: bm25s.BM25 | None

    def rank(self, query: Sequence[str]) -> tuple[RankedPassage, ...]:
        if self.scorer is None:
            return ()
        terms = sorted({term for term in query if term in self.scorer.vocab_dict})
        if not terms:
            return ()
        scores = tuple(map(float, self.scorer.get_scores(terms)))
        if any(not math.isfinite(score) or score < 0 for score in scores):
            raise ValueError('BM25 returned an invalid native score')
        matching = sorted((row for row, score in enumerate(scores) if score > 0),
                          key=lambda row: (-scores[row], row))
        return tuple(RankedPassage(self.intervals[row], scores[row]) for row in matching)


def _build(sources: Sequence[Source], chunks: Sequence[SourceInterval], tokenizer: LexicalTokenizer) -> BM25Index:
    originals = {source.id: source for source in sources}
    order = {source.id: index for index, source in enumerate(sources)}
    intervals = []
    corpus = []
    for interval in sorted(chunks, key=lambda span: (order[span.source_id], span.start, span.end)):
        terms = tokenizer(interval.text(originals[interval.source_id]))
        if terms:
            intervals.append(interval)
            corpus.append(terms)
    if not corpus:
        return BM25Index((), None)
    vocabulary = {term: index for index, term in enumerate(sorted({term for row in corpus for term in row}))}
    token_ids = [[vocabulary[term] for term in row] for row in corpus]
    scorer = bm25s.BM25(**BM25_SETTINGS)
    scorer.index((token_ids, vocabulary), create_empty_token=False, show_progress=False)
    return BM25Index(tuple(intervals), scorer)


BM25_TOOL = RankedRetrievalTool('bm25s-lucene-v1', _build)
