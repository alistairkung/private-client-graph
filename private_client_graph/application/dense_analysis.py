"""Prepare the same attributed Dense context for the provider-free practitioner path."""
from collections.abc import Sequence
from dataclasses import dataclass
import json
from time import monotonic
from typing import Protocol

from private_client_graph.extraction.parallel_discovery import WorkerOutput
from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket
from private_client_graph.extraction.retrieved_reconciliation import RetrievedDocumentaryContext
from private_client_graph.models.source import Source
from private_client_graph.research.dense_encoder import EncodedRows, TOKEN_LIMIT
from private_client_graph.research.dense_retrieval import dense_queries, rank_passages
from private_client_graph.research.provider import ModelRequest, ModelSettings, json_request_envelope
from private_client_graph.research.reconciliation_context import RankedQuery, assemble_context, verify_selected_context
from private_client_graph.research.retrieved_context_strategy import (
    DocumentaryBudget, INPUT_CAPACITY, retrieved_request,
)
from private_client_graph.research.source_passages import SourceChunker, SourceInterval

_WORKER_SCHEMA_BYTES = len(json.dumps(WorkerOutput.model_json_schema()).encode())


class PassageEncoder(Protocol):
    def token_lengths(self, texts: Sequence[str]) -> tuple[int, ...]: ...
    def encode(self, texts: Sequence[str]) -> EncodedRows: ...


class DenseRunFailure(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SourcePassages:
    intervals: tuple[SourceInterval, ...]
    texts: tuple[str, ...]


def preflight_workers(requests: Sequence[ModelRequest], sources: list[Source],
                      encoder: PassageEncoder) -> SourcePassages:
    if any(json_request_envelope(request) + _WORKER_SCHEMA_BYTES > INPUT_CAPACITY for request in requests):
        raise DenseRunFailure('context_limit')
    intervals = SourceChunker().chunk(sources)
    by_id = {source.id: source for source in sources}
    passages = tuple(interval.text(by_id[interval.source_id]) for interval in intervals)
    _require_token_limit(encoder, passages)
    return SourcePassages(intervals, passages)


def prepare_reconciliation(packet: ReconciliationPacket, settings: ModelSettings, encoder: PassageEncoder,
                           passages: SourcePassages, deadline: float) -> ModelRequest:
    baseline = json_request_envelope(retrieved_request(packet, RetrievedDocumentaryContext(), settings))
    if baseline > INPUT_CAPACITY:
        raise DenseRunFailure('context_limit')
    budget = DocumentaryBudget().allowance(packet.sources, baseline)
    queries = dense_queries(packet)
    query_text = tuple(query.text for query in queries)
    _require_token_limit(encoder, query_text)
    _require_time(deadline)
    passage_rows = encoder.encode(passages.texts)
    _require_time(deadline)
    query_rows = encoder.encode(query_text)
    _require_time(deadline)
    ordered_hits = rank_passages(passages.intervals, query_rows.vectors, passage_rows.vectors)
    rankings = tuple(RankedQuery(query, hits) for query, hits in zip(queries, ordered_hits, strict=True))

    def fits(context: RetrievedDocumentaryContext) -> bool:
        _require_time(deadline)
        return json_request_envelope(retrieved_request(packet, context, settings)) - baseline <= budget

    assembled = assemble_context(packet.sources, rankings, fits)
    verify_selected_context(assembled.context, packet.sources)
    request = retrieved_request(packet, assembled.context, settings)
    if not fits(assembled.context):
        raise DenseRunFailure('context_limit')
    return request


def _require_token_limit(encoder: PassageEncoder, texts: tuple[str, ...]) -> None:
    if any(count > TOKEN_LIMIT for count in encoder.token_lengths(texts)):
        raise DenseRunFailure('encoder_input_limit')


def _require_time(deadline: float) -> None:
    if monotonic() >= deadline:
        raise DenseRunFailure('retrieval_deadline')
