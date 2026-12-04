"""Align native documentary searches and compose their ranked passage lists."""
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import isfinite

from .dense_retrieval import DenseQuery
from .digests import value_digest
from .reconciliation_context import RankedQuery
from .reconciliation_queries import DocumentaryQuery, QueryOrigin
from .retrieval import RankedPassage
from .source_passages import SourceInterval

ALIGNMENT_VERSION = 'full-query-origin-alignment-v1'
RRF_VERSION = 'equal-ordinal-reciprocal-rank-v1'
RRF_CONSTANT = 60


@dataclass(frozen=True)
class AlignedQuery(DocumentaryQuery):
    lexical_id: str
    dense_id: str

    @property
    def id(self) -> str:
        return value_digest((ALIGNMENT_VERSION, self.lexical_id, self.dense_id))


def align_queries(
    lexical: Sequence[DocumentaryQuery], dense: Sequence[DenseQuery],
) -> tuple[AlignedQuery, ...]:
    lexical_origins = _origin_query_ids(lexical)
    dense_origins = _origin_query_ids(dense)
    if lexical_origins.keys() != dense_origins.keys():
        raise ValueError('Lexical and dense query origin inventories differ')
    terms = {query.id: query.terms for query in lexical}
    groups: dict[tuple[str, str], list[QueryOrigin]] = defaultdict(list)
    for origin, lexical_id in lexical_origins.items():
        groups[lexical_id, dense_origins[origin]].append(origin)
    return tuple(AlignedQuery(terms[lexical_id], tuple(groups[lexical_id, dense_id]), lexical_id, dense_id)
                 for lexical_id, dense_id in sorted(groups))


def _origin_query_ids(queries: Sequence[DocumentaryQuery]) -> dict[QueryOrigin, str]:
    origins = {}
    ids = set()
    for query in queries:
        identity = query.id
        if not query.origins or identity in ids:
            raise ValueError('Native query origin plan has an empty or duplicate query')
        ids.add(identity)
        for origin in query.origins:
            if origin in origins:
                raise ValueError('Native query origin occurs more than once')
            origins[origin] = identity
    return origins


@dataclass(frozen=True)
class FusedPassage:
    interval: SourceInterval
    score: Fraction


@dataclass(frozen=True)
class FusedQuery:
    query: AlignedQuery
    passages: tuple[FusedPassage, ...]

    def as_ranked_query(self) -> RankedQuery:
        return RankedQuery(self.query, tuple(RankedPassage(hit.interval, float(hit.score)) for hit in self.passages))


def fuse_rankings(
    queries: Sequence[AlignedQuery], intervals: tuple[SourceInterval, ...],
    lexical: Mapping[str, tuple[RankedPassage, ...]], dense: Mapping[str, tuple[RankedPassage, ...]],
) -> tuple[FusedQuery, ...]:
    """Fuse the two native ordinal rankings over the frozen, Source-ordered inventory."""
    if lexical.keys() != {row.lexical_id for row in queries} or dense.keys() != {row.dense_id for row in queries}:
        raise ValueError('Native ranking roster does not match the aligned queries')
    inventory = set(intervals)
    if len(inventory) != len(intervals):
        raise ValueError('Native rankings require a unique passage inventory')
    sources = dict.fromkeys(span.source_id for span in intervals)
    source_order = {source_id: index for index, source_id in enumerate(sources)}
    lexical_ranks = _native_ranks(lexical, inventory, exhaustive=False)
    dense_ranks = _native_ranks(dense, inventory, exhaustive=True)
    return tuple(FusedQuery(query, _fuse_pair(lexical_ranks[query.lexical_id], dense_ranks[query.dense_id], source_order))
                 for query in queries)


def _native_ranks(
    rankings: Mapping[str, tuple[RankedPassage, ...]], inventory: set[SourceInterval], *, exhaustive: bool,
) -> dict[str, dict[SourceInterval, int]]:
    ranks_by_query = {}
    for identity, hits in rankings.items():
        if any(not isfinite(hit.score) for hit in hits):
            raise ValueError('Native ranking score must be finite')
        ranks = {hit.interval: rank for rank, hit in enumerate(hits, 1)}
        if len(ranks) != len(hits) or not ranks.keys() <= inventory:
            raise ValueError('Native ranking contains duplicate or unexpected intervals')
        if exhaustive and ranks.keys() != inventory:
            raise ValueError('Dense ranking must cover the entire frozen passage inventory')
        ranks_by_query[identity] = ranks
    return ranks_by_query


def _fuse_pair(
    lexical: dict[SourceInterval, int], dense: dict[SourceInterval, int], source_order: dict[str, int],
) -> tuple[FusedPassage, ...]:
    scores = {span: Fraction(1, RRF_CONSTANT + rank) for span, rank in dense.items()}
    for span, rank in lexical.items():
        scores[span] += Fraction(1, RRF_CONSTANT + rank)
    ordered = sorted(scores, key=lambda span: (-scores[span], source_order[span.source_id], span.start, span.end))
    return tuple(FusedPassage(span, scores[span]) for span in ordered)
