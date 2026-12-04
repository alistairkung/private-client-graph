"""Freeze and independently rederive dense context with the trusted local encoder."""
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
import resource
import sys
from time import perf_counter
from typing import TYPE_CHECKING

from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket
from private_client_graph.extraction.retrieved_reconciliation import RETRIEVED_REQUEST_VERSION, RetrievedDocumentaryContext

from .dense_contracts import DenseRetrievalBinding, DenseRetrievalCondition, DenseRetrievalReceipt, FrozenDenseRetrievalPlan
from .dense_encoder import (
    BATCH_SIZE, MODEL_ID, MODEL_REVISION, MODEL_SHA256, TOKENIZER_SHA256, TOKEN_LIMIT, DenseEncoder, trusted_encoder,
)
from .dense_retrieval import DIMENSIONS, ENCODING_VERSION, DenseQuery, dense_queries, rank_passages
from .digests import value_digest
from .provider import ModelSettings, json_request_envelope
from .reconciliation_context import ASSEMBLY_VERSION, BUDGET_VERSION, FUSION_VERSION, RankedQuery, assemble_context
from .retained_inputs import RetainedDiscoveryCondition
from .retrieval_run import _CODE as _BM25_CONTEXT_CODE, _ReceiptIdentity, _build_receipt
from .retrieved_context_strategy import INPUT_CAPACITY, ContextTimings, DocumentaryBudget, RetrievedContext, retrieved_request
from .source_passages import SourceChunker, SourceInterval

if TYPE_CHECKING:
    from .benchmark_v4_discovery_origin import DiscoveryOrigin
    from .reasoned_reconciliation import PreparedReconciliation

_CODE = (*_BM25_CONTEXT_CODE, 'research/dense_contracts.py', 'research/dense_encoder.py', 'research/dense_retrieval.py',
         'research/dense_run.py', 'research/dense_execution.py', 'research/retrieval_execution.py',
         'research/benchmark_v4_run.py', 'research/live_accounting.py', 'research/dense_verification.py')


@dataclass(frozen=True)
class DenseInputs:
    intervals: tuple[SourceInterval, ...]
    passages: tuple[str, ...]
    queries: tuple[DenseQuery, ...]
    passage_preparation_seconds: float
    query_preparation_seconds: float


@dataclass(frozen=True)
class DenseTiming:
    passage_preparation_seconds: float
    query_preparation_seconds: float
    passage_encoding_seconds: float
    query_encoding_seconds: float
    ranking_seconds: float
    assembly_seconds: float
    request_seconds: float
    peak_process_mib: float
    matrix_builds: int
    matrix_reuses: int


@dataclass(frozen=True)
class DenseDerivation:
    receipt: DenseRetrievalReceipt
    prepared: 'PreparedReconciliation | None' = None
    trace: RetrievedContext | None = None
    timing: DenseTiming | None = None


_VERIFICATION_TIMINGS: ContextVar[dict[str, DenseTiming] | None] = ContextVar('dense_verification_timings', default=None)


@contextmanager
def capture_verification_timings() -> Iterator[dict[str, DenseTiming]]:
    timings: dict[str, DenseTiming] = {}
    token = _VERIFICATION_TIMINGS.set(timings)
    try:
        yield timings
    finally:
        _VERIFICATION_TIMINGS.reset(token)


def trusted_dense_binding() -> DenseRetrievalBinding:
    return _binding(trusted_encoder())


def freeze_dense_retrieval(run_id: str, origin: 'DiscoveryOrigin', settings: ModelSettings,
                           timings: dict[str, DenseTiming] | None = None) -> FrozenDenseRetrievalPlan:
    encoder = trusted_encoder()
    binding = _binding(encoder)
    packets = {sample.removesuffix('_fresh_01'): packet for sample, packet in origin.packets.items()}
    inputs = {key: dense_inputs(packet) for key, packet in packets.items()}
    require_input_lengths(encoder, inputs)
    conditions = {}
    for key, lineage in origin.lineage.conditions.items():
        derived = _derive(_identity(run_id, key, lineage, binding), packets.get(key), settings, encoder, inputs.get(key))
        conditions[key] = DenseRetrievalCondition(receipt=derived.receipt, receipt_sha256=derived.receipt.digest)
        if timings is not None and derived.timing is not None:
            timings[key] = derived.timing
    return FrozenDenseRetrievalPlan(binding=binding, conditions=conditions)


def verify_dense_condition(frozen: FrozenDenseRetrievalPlan, run_id: str, condition_id: str,
                           lineage: RetainedDiscoveryCondition, packet: ReconciliationPacket | None,
                           settings: ModelSettings) -> DenseDerivation:
    encoder = trusted_encoder()
    if frozen.binding != _binding(encoder):
        raise ValueError('Trusted dense implementation or runtime differs from the frozen binding')
    row = frozen.conditions[condition_id]
    inputs = dense_inputs(packet) if packet is not None else None
    derived = _derive(_identity(run_id, condition_id, lineage, frozen.binding), packet, settings, encoder, inputs)
    if row.receipt != derived.receipt or row.receipt_sha256 != derived.receipt.digest:
        raise ValueError('Frozen dense receipt differs from independent derivation')
    timings = _VERIFICATION_TIMINGS.get()
    if timings is not None and derived.timing is not None:
        timings[condition_id] = derived.timing
    return derived


def dense_inputs(packet: ReconciliationPacket) -> DenseInputs:
    started = perf_counter()
    intervals = SourceChunker().chunk(packet.sources)
    sources = {source.id: source for source in packet.sources}
    passages = tuple(interval.text(sources[interval.source_id]) for interval in intervals)
    indexed = perf_counter()
    queries = dense_queries(packet)
    return DenseInputs(intervals, passages, queries, indexed - started, perf_counter() - indexed)


def require_input_lengths(encoder: DenseEncoder, inputs: dict[str, DenseInputs]) -> None:
    failures: list[str] = []
    for condition, row in inputs.items():
        counts = encoder.token_lengths(row.passages + tuple(query.text for query in row.queries))
        identities = [f'{span.source_id}[{span.start}:{span.end}]' for span in row.intervals]
        identities.extend(f'query {query.id}' for query in row.queries)
        failures.extend(f'{condition} {identity}: {count} tokens' for identity, count in zip(identities, counts, strict=True)
                        if count > TOKEN_LIMIT)
    if failures:
        raise ValueError(f'Dense input exceeds the {TOKEN_LIMIT}-token limit: ' + '; '.join(failures))


def _derive(base: _ReceiptIdentity, packet: ReconciliationPacket | None, settings: ModelSettings,
            encoder: DenseEncoder, inputs: DenseInputs | None) -> DenseDerivation:
    from .reasoned_reconciliation import RETRIEVED_HYBRID, ReconciliationContextStrategy

    if packet is None:
        if base['packet_digest'] is not None:
            raise ValueError('A frozen verified packet is missing')
        return DenseDerivation(DenseRetrievalReceipt(**base, disposition='upstream_unavailable'))
    if value_digest(packet.model_dump(mode='json')) != base['packet_digest']:
        raise ValueError('Worker packet differs from its verified commitment')
    ordered_sources = [source.model_dump(mode='json') for source in packet.sources]
    first_body = packet.sources[0].text if packet.sources else ''
    if value_digest({'source': first_body, 'sources': ordered_sources}) != base['source_digest']:
        raise ValueError('Dense retrieval Sources differ from their frozen commitment')
    started = perf_counter()
    baseline = json_request_envelope(retrieved_request(packet, RetrievedDocumentaryContext(), settings))
    if baseline > INPUT_CAPACITY:
        return DenseDerivation(DenseRetrievalReceipt(**base, disposition='request_envelope_overflow'))
    budget = DocumentaryBudget().allowance(packet.sources, baseline)
    request_overhead = perf_counter() - started
    assert inputs is not None
    passage_rows = encoder.encode(inputs.passages)
    query_rows = encoder.encode(tuple(query.text for query in inputs.queries))
    embeddings = _embeddings_digest(inputs, passage_rows.vectors.tobytes(), query_rows.vectors.tobytes())
    started = perf_counter()
    hits = rank_passages(inputs.intervals, query_rows.vectors, passage_rows.vectors)
    rankings = tuple(RankedQuery(query, ranking) for query, ranking in zip(inputs.queries, hits, strict=True))
    ranked = perf_counter()
    assembly = assemble_context(packet.sources, rankings, lambda context: (
        json_request_envelope(retrieved_request(packet, context, settings)) - baseline <= budget))
    assembled = perf_counter()
    prepared = RETRIEVED_HYBRID.prepare(packet, settings,
        context=ReconciliationContextStrategy(ENCODING_VERSION, lambda _: assembly.context))
    envelope = json_request_envelope(prepared.request)
    if envelope > INPUT_CAPACITY or envelope - baseline > budget:
        raise ValueError('Assembled dense excerpts exceed the frozen request budget')
    timing = DenseTiming(inputs.passage_preparation_seconds + passage_rows.tokenize_seconds,
        inputs.query_preparation_seconds + query_rows.tokenize_seconds, passage_rows.inference_seconds,
        query_rows.inference_seconds, ranked - started, assembled - ranked,
        perf_counter() - assembled + request_overhead, _peak_mib(), int(bool(inputs.intervals)),
        max(0, len(inputs.queries) - 1) if inputs.intervals else 0)
    trace = RetrievedContext(inputs.queries, rankings, assembly, envelope - baseline, budget, envelope,
        ContextTimings(timing.passage_preparation_seconds + timing.passage_encoding_seconds,
            timing.query_preparation_seconds + timing.query_encoding_seconds + timing.ranking_seconds,
            timing.assembly_seconds + timing.request_seconds))
    shared = _build_receipt(base, trace, prepared)
    return DenseDerivation(DenseRetrievalReceipt(**shared.model_dump(), embeddings_sha256=embeddings), prepared,
                           trace, timing)


def _embeddings_digest(inputs: DenseInputs, passages: bytes, queries: bytes) -> str:
    return value_digest({'format': 'little-endian-row-major-fp32', 'dimensions': DIMENSIONS,
        'passage_intervals': [asdict(interval) for interval in inputs.intervals], 'passages_sha256': sha256(passages).hexdigest(),
        'query_ids': [query.id for query in inputs.queries], 'queries_sha256': sha256(queries).hexdigest()})


def _identity(run_id: str, condition_id: str, lineage: RetainedDiscoveryCondition,
              binding: DenseRetrievalBinding) -> _ReceiptIdentity:
    return dict(run_id=run_id, condition_id=condition_id, binding_sha256=binding.digest,
                source_digest=lineage.source_digest, packet_digest=lineage.packet_digest)


def _peak_mib() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 ** 2 if sys.platform == 'darwin' else 1024)


def _binding(encoder: DenseEncoder) -> DenseRetrievalBinding:
    package = Path(__file__).resolve().parents[1]
    code = {name: value_digest((package / name).read_text()) for name in _CODE}
    return DenseRetrievalBinding(code_sha256=value_digest(code), environment=dict(encoder.environment), policy={
        'model': MODEL_ID, 'revision': MODEL_REVISION, 'weights_sha256': MODEL_SHA256, 'tokenizer_sha256': TOKENIZER_SHA256,
        'dimensions': DIMENSIONS, 'token_limit': TOKEN_LIMIT, 'encoding': ENCODING_VERSION,
        'batch_size': BATCH_SIZE, 'query_order': 'dense-id', 'passage_order': 'source-start-end',
        'padding': 'right-batch-longest', 'pooling': 'fp32-first-token', 'scoring': 'exhaustive-binary64-einsum-cosine-v1',
        'ties': 'source-start-end', 'candidates': 'all', 'onnx_provider': 'CPUExecutionProvider',
        'onnx_execution': 'sequential', 'onnx_optimization': 'all', 'onnx_deterministic_compute': True,
        'onnx_intra_threads': 1, 'onnx_inter_threads': 1, 'tokenizer_parallelism': False,
        'chunker': SourceChunker().version, 'chunk_capacity': SourceChunker().capacity,
        'chunk_overlap': SourceChunker().overlap, 'fusion': FUSION_VERSION, 'assembly': ASSEMBLY_VERSION,
        'budget': BUDGET_VERSION, 'request': RETRIEVED_REQUEST_VERSION,
    })
