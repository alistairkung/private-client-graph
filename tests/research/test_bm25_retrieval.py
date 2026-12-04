import math
from collections import Counter
from random import Random

import pytest

from private_client_graph.models.source import Source
from private_client_graph.research.retrieval import lexical_tokens
from private_client_graph.research.source_passages import SourceChunker


def test_bm25_scores_all_matches_and_resolves_ties_before_callers_truncate():
    from private_client_graph.research.bm25_retrieval import BM25_TOOL

    sources = [Source(id=key, title='Notice', text=text) for key, text in (
        ('second-letter', 'Anne-Marie 12/03/2024'), ('first-letter', 'ANNE-MARIE 12/03/2024'),
        ('other', 'An unrelated notice'))]
    index = BM25_TOOL.index(sources, SourceChunker().chunk(sources), lexical_tokens)
    results = index.rank(('marie', 'anne', 'anne', '2024', 'absent'))

    assert [hit.interval.source_id for hit in results] == ['second-letter', 'first-letter']
    assert results == index.rank(('2024', 'anne', 'marie'))
    assert results[0].score.hex() == results[1].score.hex()
    assert index.rank(()) == index.rank(('unmatched',)) == ()
    assert lexical_tokens('Éloïse – ＴＲ‑42; no change') == ('éloïse', 'tr', '42', 'no', 'change')


@pytest.mark.parametrize('size', [1, 3, 25, 77])
def test_pinned_lucene_backend_matches_reference_scores_and_rebuilds_exactly(size):
    from private_client_graph.research.bm25_retrieval import BM25_TOOL

    rng = Random(5061)
    terms = ['anne', 'marie', '12', '03', '2024', 'tr', '42', 'éloïse', 'trust', 'the', 'no', 'trustee', 'deed']
    chunker = SourceChunker()
    for _ in range(12):
        bodies = [rng.choices(terms, k=rng.randint(1, 256)) for _ in range(size)]
        sources = [Source(id=str(i), title='Fixture', text=' '.join(body)) for i, body in enumerate(bodies)]
        chunks = chunker.chunk(sources)
        index = BM25_TOOL.index(sources, chunks, lexical_tokens)
        rebuilt = BM25_TOOL.index(sources, chunks, lexical_tokens)
        for _ in range(10):
            query = sorted(set(rng.choices(terms + ['absent'], k=rng.randint(1, len(terms)))))
            observed = index.rank(query)
            assert observed == rebuilt.rank(query)
            scores = {int(hit.interval.source_id): hit.score for hit in observed}
            average = sum(map(len, bodies)) / size
            idf = {term: math.log1p((size - freq + 0.5) / (freq + 0.5))
                   for term in query if (freq := sum(term in body for body in bodies))}
            for row, words in enumerate(bodies):
                counts = Counter(words)
                norm = 1.2 * (0.25 + 0.75 * len(words) / average)
                expected = math.fsum(idf[term] * counts[term] * 2.2 / (counts[term] + norm) for term in idf)
                assert scores.get(row, 0) * 2.2 == pytest.approx(expected, abs=1e-12, rel=1e-12)
