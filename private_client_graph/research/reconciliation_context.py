"""Deterministic fusion and budget-aware assembly of attributed excerpts."""
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from private_client_graph.extraction.final_supported_relationships import RelationshipTriple
from private_client_graph.extraction.retrieved_reconciliation import (
    RetrievedDocumentaryContext, RetrievedPassage, RetrievedSource,
)
from private_client_graph.models.source import Source

from .reconciliation_queries import DocumentaryQuery
from .retrieval import RankedPassage
from .source_passages import SourceInterval

FUSION_VERSION = 'relationship-best-rank-v1'
ASSEMBLY_VERSION = 'relationship-source-round-robin-v1'
BUDGET_VERSION = 'half-documentary-bytes-v1'


@dataclass(frozen=True)
class RankedQuery:
    query: DocumentaryQuery
    passages: tuple[RankedPassage, ...]


@dataclass(frozen=True)
class AssemblyDecision:
    sweep: int
    relationship: RelationshipTriple
    interval: SourceInterval
    outcome: Literal['selected', 'covered', 'source_in_sweep', 'budget']


@dataclass(frozen=True)
class AssembledContext:
    context: RetrievedDocumentaryContext
    decisions: tuple[AssemblyDecision, ...]


FusedRankings = dict[RelationshipTriple, tuple[SourceInterval, ...]]
ContextFit = Callable[[RetrievedDocumentaryContext], bool]
FusionStrategy = Callable[[Sequence[RankedQuery], dict[str, int]], FusedRankings]


def best_rank_fusion(rankings: Sequence[RankedQuery], source_order: dict[str, int]) -> FusedRankings:
    grouped: dict[RelationshipTriple, dict[SourceInterval, int]] = defaultdict(dict)
    for ranked in rankings:
        for relationship in {origin.relationship for origin in ranked.query.origins}:
            best = grouped[relationship]
            for rank, hit in enumerate(ranked.passages, 1):
                best[hit.interval] = min(rank, best.get(hit.interval, rank))
    return {relationship: tuple(sorted(ranks, key=lambda span: (
                ranks[span], source_order[span.source_id], span.start, span.end)))
            for relationship, ranks in grouped.items()}


def assemble_context(sources: Sequence[Source], rankings: Sequence[RankedQuery], fits: ContextFit, *,
                     fuse: FusionStrategy = best_rank_fusion) -> AssembledContext:
    groups = fuse(rankings, {source.id: index for index, source in enumerate(sources)})
    selected: dict[str, tuple[SourceInterval, ...]] = {}
    decisions: list[AssemblyDecision] = []
    for sweep in range(1, 2 + len({span for spans in groups.values() for span in spans})):
        used_sources: set[str] = set()
        for relationship in sorted(groups):
            for span in groups[relationship]:
                current = selected.get(span.source_id, ())
                enlarged = _coalesce((*current, span))
                if enlarged == current:
                    decisions.append(AssemblyDecision(sweep, relationship, span, 'covered'))
                    continue
                if span.source_id in used_sources:
                    decisions.append(AssemblyDecision(sweep, relationship, span, 'source_in_sweep'))
                    continue
                candidate = {**selected, span.source_id: enlarged}
                if not fits(render_context(sources, candidate)):
                    decisions.append(AssemblyDecision(sweep, relationship, span, 'budget'))
                    continue
                selected = candidate
                used_sources.add(span.source_id)
                decisions.append(AssemblyDecision(sweep, relationship, span, 'selected'))
                break
        if not used_sources:
            break
    return AssembledContext(render_context(sources, selected), tuple(decisions))


def render_context(sources: Sequence[Source],
                   selected: dict[str, tuple[SourceInterval, ...]]) -> RetrievedDocumentaryContext:
    groups = []
    for source in sources:
        intervals = selected.get(source.id, ())
        if not intervals:
            continue
        previous = 0
        passages = []
        for interval in intervals:
            passages.append(RetrievedPassage(start=interval.start, end=interval.end,
                text=interval.text(source), gap_before=interval.start > previous))
            previous = interval.end
        groups.append(RetrievedSource(source_id=source.id, title=source.title, passages=tuple(passages),
                                      gap_after_last=previous < len(source.text)))
    if len(groups) != len(selected):
        raise ValueError('Retrieved context contains an unknown Source')
    return RetrievedDocumentaryContext(sources=tuple(groups))


def verify_selected_context(context: RetrievedDocumentaryContext, sources: Sequence[Source]) -> None:
    intervals = {source.source_id: tuple(SourceInterval(source.source_id, span.start, span.end)
                for span in source.passages) for source in context.sources}
    if context != render_context(sources, intervals):
        raise ValueError('Retrieved excerpts differ from their exact attributed Source intervals')


def _coalesce(intervals: Sequence[SourceInterval]) -> tuple[SourceInterval, ...]:
    merged: list[SourceInterval] = []
    for span in sorted(intervals):
        if merged and span.start <= merged[-1].end:
            previous = merged[-1]
            merged[-1] = SourceInterval(span.source_id, previous.start, max(previous.end, span.end))
        else:
            merged.append(span)
    return tuple(merged)
