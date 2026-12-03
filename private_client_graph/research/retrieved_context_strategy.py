"""Compose deterministic query planning, ranking and excerpt assembly for Hybrid."""
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Protocol

from pydantic import TypeAdapter

from private_client_graph.extraction.reasoned_reconciliation import (
    ReconciliationEvidence, ReconciliationPacket, ReconciliationWorkerPacket,
)
from private_client_graph.extraction.parallel_discovery import WorkerRole
from private_client_graph.extraction.retrieved_reconciliation import (
    RetrievedDocumentaryContext, RetrievedReconciliationPacket,
)
from private_client_graph.models.source import Source

from .bm25_retrieval import BM25_TOOL
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .provider import ModelRequest, ModelSettings, json_request_envelope
from .reconciliation_context import (
    AssembledContext, ContextFit, FusionStrategy, RankedQuery, assemble_context, best_rank_fusion,
    verify_selected_context,
)
from .reconciliation_queries import DocumentaryQuery, reconciliation_queries
from .retrieval import LexicalTokenizer, RankedRetrievalTool, lexical_tokens
from .source_passages import SourceChunker

INPUT_CAPACITY = min(1_000_000, AGENT_INPUT_LIMIT) - AGENT_OUTPUT_LIMIT
_SOURCE_ARRAY = TypeAdapter(list[Source])

QueryStrategy = Callable[[Mapping[WorkerRole, ReconciliationWorkerPacket], Sequence[ReconciliationEvidence],
                          LexicalTokenizer], tuple[DocumentaryQuery, ...]]


class ContextAssembly(Protocol):
    def __call__(self, sources: Sequence[Source], rankings: Sequence[RankedQuery], fits: ContextFit, *,
                 fuse: FusionStrategy) -> AssembledContext: ...


@dataclass(frozen=True)
class DocumentaryBudget:
    numerator: int = 1
    denominator: int = 2

    def allowance(self, sources: list[Source], worker_envelope: int) -> int:
        original = len(_SOURCE_ARRAY.dump_json(sources)) - len(_SOURCE_ARRAY.dump_json([]))
        return min(original * self.numerator // self.denominator, INPUT_CAPACITY - worker_envelope)


@dataclass(frozen=True)
class ContextTimings:
    index_seconds: float
    ranking_seconds: float
    assembly_seconds: float


@dataclass(frozen=True)
class RetrievedContext:
    queries: tuple[DocumentaryQuery, ...]
    rankings: tuple[RankedQuery, ...]
    assembly: AssembledContext
    documentary_bytes: int
    documentary_limit: int
    input_envelope: int
    timings: ContextTimings


@dataclass(frozen=True)
class RetrievedContextStrategy:
    retriever: RankedRetrievalTool = BM25_TOOL
    chunker: SourceChunker = SourceChunker()
    tokenize: LexicalTokenizer = lexical_tokens
    queries: QueryStrategy = reconciliation_queries
    fuse: FusionStrategy = best_rank_fusion
    assemble: ContextAssembly = assemble_context
    budget: DocumentaryBudget = DocumentaryBudget()

    def prepare(self, packet: ReconciliationPacket, settings: ModelSettings) -> RetrievedContext | None:
        baseline = json_request_envelope(retrieved_request(packet, RetrievedDocumentaryContext(), settings))
        if baseline > INPUT_CAPACITY:
            return None
        allowance = self.budget.allowance(packet.sources, baseline)
        started = perf_counter()
        chunks = self.chunker.chunk(packet.sources)
        index = self.retriever.index(packet.sources, chunks, self.tokenize)
        indexed = perf_counter()
        queries = self.queries(packet.workers, packet.evidence, self.tokenize)
        rankings = tuple(RankedQuery(query, index.rank(query.terms)) for query in queries)
        ranked = perf_counter()

        def envelope(context: RetrievedDocumentaryContext) -> int:
            return json_request_envelope(retrieved_request(packet, context, settings))

        fits: ContextFit = lambda context: envelope(context) - baseline <= allowance
        assembly = self.assemble(packet.sources, rankings, fits, fuse=self.fuse)
        verify_selected_context(assembly.context, packet.sources)
        size = envelope(assembly.context)
        if size > INPUT_CAPACITY or size - baseline > allowance:
            raise ValueError('Assembled excerpts exceed the frozen request budget')
        return RetrievedContext(queries, rankings, assembly, size - baseline, allowance, size,
                                ContextTimings(indexed - started, ranked - indexed, perf_counter() - ranked))


def retrieved_request(packet: ReconciliationPacket, context: RetrievedDocumentaryContext,
                      settings: ModelSettings) -> ModelRequest:
    projection = RetrievedReconciliationPacket(workers=packet.workers, evidence=packet.evidence,
                                               documentary_context=context)
    return ModelRequest(stage='reconciliation', source='', settings=settings, hybrid_reconciliation=True,
                        retrieved_reconciliation=projection)
