"""Freeze and rederive the lexical–dense documentary request from verified Discovery."""
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from importlib.metadata import distribution
from pathlib import Path
import sys
from time import perf_counter
from typing import TYPE_CHECKING

from private_client_graph.extraction.final_supported_relationships import RelationshipTriple
from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket
from private_client_graph.extraction.retrieved_reconciliation import RetrievedDocumentaryContext

from .agent_designs import LEXICAL_DENSE_HYBRID_RECONCILIATION, get_agent_design
from .bm25_retrieval import BM25_TOOL
from .dense_encoder import DenseEncoder, _verify_distribution, trusted_encoder
from .dense_retrieval import rank_passages
from .dense_run import _binding as _dense_binding
from .dense_run import (
    DenseInputs,
    _embeddings_digest,
    _peak_mib,
    dense_inputs,
    require_input_lengths,
)
from .digests import value_digest
from .lexical_dense_contracts import (
    LEXICAL_DENSE_OPERATION,
    FrozenLexicalDenseRetrievalPlan,
    LexicalDenseRetrievalBinding,
    LexicalDenseRetrievalCondition,
    LexicalDenseRetrievalReceipt,
)
from .lexical_dense_retrieval import ALIGNMENT_VERSION, RRF_CONSTANT, RRF_VERSION, FusedQuery, align_queries, fuse_rankings
from .provider import ModelSettings, json_request_envelope
from .reasoned_reconciliation import PreparedReconciliation, RETRIEVED_HYBRID, ReconciliationContextStrategy
from .reconciliation_context import RankedQuery, assemble_context, best_rank_fusion
from .reconciliation_queries import DocumentaryQuery, reconciliation_queries
from .retained_inputs import RetainedDiscoveryCondition
from .retrieval import RankedPassage, lexical_tokens
from .retrieval_run import _ReceiptIdentity, _build_receipt, trusted_retrieval_binding
from .retrieved_context_strategy import INPUT_CAPACITY, ContextTimings, DocumentaryBudget, RetrievedContext, retrieved_request
from .source_passages import SourceInterval

if TYPE_CHECKING:
    from .benchmark_v4_discovery_origin import DiscoveryOrigin

_CODE = (
    'extraction/parallel_discovery.py', 'models/source.py', 'research/agent_designs.py',
    'research/benchmark_v4_discovery_origin.py', 'research/digests.py', 'research/evidence_stage.py',
    'research/execution.py', 'research/lexical_dense_contracts.py', 'research/lexical_dense_retrieval.py',
    'research/lexical_dense_run.py', 'research/lexical_dense_execution.py', 'research/lexical_dense_verification.py',
    'research/retained_inputs.py', 'research/retained_review.py', 'research/run_plan.py',
)
# Inventory of the platform-independent 0.3.17 wheel pinned in uv.lock.
_BM25_WHEEL_FILES = '38492362d903ba01dd13d0212898738e778a2b21dc2c8af955cf59b24717e436'
_DENSE_DISTRIBUTIONS = ('numpy', 'onnxruntime', 'tokenizers')


@dataclass(frozen=True)
class LexicalDenseTiming:
    passage_preparation_seconds: float
    query_preparation_seconds: float
    lexical_index_seconds: float
    lexical_ranking_seconds: float
    passage_encoding_seconds: float
    query_encoding_seconds: float
    dense_ranking_seconds: float
    fusion_seconds: float
    assembly_seconds: float
    request_seconds: float
    peak_process_mib: float
    matrix_builds: int
    matrix_reuses: int
    verification_seconds: float = 0.0


@dataclass(frozen=True)
class LexicalDenseDerivation:
    receipt: LexicalDenseRetrievalReceipt
    prepared: PreparedReconciliation | None = None
    trace: RetrievedContext | None = None
    timing: LexicalDenseTiming | None = None
    fused: tuple[FusedQuery, ...] = ()


_VERIFICATION_TIMINGS: ContextVar[dict[str, LexicalDenseTiming] | None] = ContextVar(
    'lexical_dense_verification_timings', default=None,
)


@contextmanager
def capture_verification_timings() -> Iterator[dict[str, LexicalDenseTiming]]:
    timings: dict[str, LexicalDenseTiming] = {}
    token = _VERIFICATION_TIMINGS.set(timings)
    try:
        yield timings
    finally:
        _VERIFICATION_TIMINGS.reset(token)


def trusted_lexical_dense_binding() -> LexicalDenseRetrievalBinding:
    return _binding(trusted_encoder())


def freeze_lexical_dense_retrieval(
    run_id: str, origin: 'DiscoveryOrigin', settings: ModelSettings,
    timings: dict[str, LexicalDenseTiming] | None = None,
) -> FrozenLexicalDenseRetrievalPlan:
    encoder = trusted_encoder()
    binding = _binding(encoder)
    if not origin.packets.keys() <= {f'{key}_fresh_01' for key in origin.lineage.conditions}:
        raise ValueError('Verified worker packet inventory contains an unexpected Condition')
    conditions = {}
    for condition_id, lineage in origin.lineage.conditions.items():
        packet = origin.packets.get(f'{condition_id}_fresh_01')
        derived = _derive(_identity(run_id, condition_id, lineage, binding), packet, settings, encoder)
        conditions[condition_id] = LexicalDenseRetrievalCondition(
            receipt=derived.receipt, receipt_sha256=derived.receipt.digest,
        )
        if timings is not None and derived.timing is not None:
            timings[condition_id] = derived.timing
    return FrozenLexicalDenseRetrievalPlan(binding=binding, conditions=conditions)


def verify_lexical_dense_condition(
    frozen: FrozenLexicalDenseRetrievalPlan, run_id: str, condition_id: str, lineage: RetainedDiscoveryCondition,
    packet: ReconciliationPacket | None, settings: ModelSettings,
) -> LexicalDenseDerivation:
    started = perf_counter()
    encoder = trusted_encoder()
    if frozen.binding != _binding(encoder):
        raise ValueError('Trusted lexical–dense implementation or runtime differs from the frozen binding')
    row = frozen.conditions[condition_id]
    derived = _derive(_identity(run_id, condition_id, lineage, frozen.binding), packet, settings, encoder)
    if row.receipt != derived.receipt or row.receipt_sha256 != derived.receipt.digest:
        raise ValueError('Frozen lexical–dense receipt differs from independent derivation')
    timings = _VERIFICATION_TIMINGS.get()
    if derived.timing is not None:
        timing = replace(derived.timing, verification_seconds=perf_counter() - started)
        if timings is not None:
            timings[condition_id] = timing
        derived = replace(derived, timing=timing)
    return derived


def _identity(
    run_id: str, condition_id: str, lineage: RetainedDiscoveryCondition, binding: LexicalDenseRetrievalBinding,
) -> _ReceiptIdentity:
    return dict(run_id=run_id, condition_id=condition_id, binding_sha256=binding.digest,
                source_digest=lineage.source_digest, packet_digest=lineage.packet_digest)


def _derive(
    base: _ReceiptIdentity, packet: ReconciliationPacket | None, settings: ModelSettings, encoder: DenseEncoder,
) -> LexicalDenseDerivation:
    if packet is None:
        if base['packet_digest'] is not None:
            raise ValueError('A frozen verified packet is missing')
        return LexicalDenseDerivation(LexicalDenseRetrievalReceipt(**base, disposition='upstream_unavailable'))
    if value_digest(packet.model_dump(mode='json')) != base['packet_digest']:
        raise ValueError('Worker packet differs from its verified commitment')
    ordered_sources = [source.model_dump(mode='json') for source in packet.sources]
    first_body = packet.sources[0].text if packet.sources else ''
    if value_digest({'source': first_body, 'sources': ordered_sources}) != base['source_digest']:
        raise ValueError('Lexical–dense retrieval Sources differ from their frozen commitment')

    started = perf_counter()
    baseline = json_request_envelope(retrieved_request(packet, RetrievedDocumentaryContext(), settings))
    if baseline > INPUT_CAPACITY:
        return LexicalDenseDerivation(LexicalDenseRetrievalReceipt(**base, disposition='request_envelope_overflow'))
    budget = DocumentaryBudget().allowance(packet.sources, baseline)
    request_overhead = perf_counter() - started

    ranked = _rank_packet(base['condition_id'], packet, encoder)
    rankings = tuple(row.as_ranked_query() for row in ranked.fused)
    started = perf_counter()
    assembly = assemble_context(
        packet.sources, rankings,
        lambda context: json_request_envelope(retrieved_request(packet, context, settings)) - baseline <= budget,
    )
    assembled = perf_counter()
    prepared = RETRIEVED_HYBRID.prepare(
        packet, settings, context=ReconciliationContextStrategy(LEXICAL_DENSE_OPERATION, lambda _: assembly.context),
    )
    envelope = json_request_envelope(prepared.request)
    if envelope > INPUT_CAPACITY or envelope - baseline > budget:
        raise ValueError('Assembled lexical–dense excerpts exceed the frozen request budget')
    timing = replace(ranked.timing, assembly_seconds=assembled - started,
                     request_seconds=perf_counter() - assembled + request_overhead)
    trace = RetrievedContext(
        tuple(row.query for row in ranked.fused), rankings, assembly, envelope - baseline, budget, envelope,
        ContextTimings(
            timing.passage_preparation_seconds + timing.lexical_index_seconds + timing.passage_encoding_seconds,
            timing.query_preparation_seconds + timing.lexical_ranking_seconds + timing.query_encoding_seconds
            + timing.dense_ranking_seconds + timing.fusion_seconds,
            timing.assembly_seconds + timing.request_seconds,
        ),
    )
    receipt = _receipt(base, ranked, trace, prepared, tuple(source.id for source in packet.sources))
    return LexicalDenseDerivation(receipt, replace(prepared, retrieval_timings=trace.timings), trace, timing, ranked.fused)


@dataclass(frozen=True)
class _RankedPacket:
    inputs: DenseInputs
    lexical_queries: tuple[DocumentaryQuery, ...]
    lexical_rankings: dict[str, tuple[RankedPassage, ...]]
    dense_rankings: dict[str, tuple[RankedPassage, ...]]
    fused: tuple[FusedQuery, ...]
    embeddings_sha256: str
    timing: LexicalDenseTiming


def _rank_packet(condition_id: str, packet: ReconciliationPacket, encoder: DenseEncoder) -> _RankedPacket:
    inputs = dense_inputs(packet)
    started = perf_counter()
    require_input_lengths(encoder, {condition_id: inputs})
    lexical_queries = reconciliation_queries(packet.workers, packet.evidence, lexical_tokens)
    aligned = align_queries(lexical_queries, inputs.queries)
    planned = perf_counter()

    index = BM25_TOOL.index(packet.sources, inputs.intervals, lexical_tokens)
    indexed = perf_counter()
    lexical = {query.id: index.rank(query.terms) for query in lexical_queries}
    lexical_ranked = perf_counter()

    passage_rows = encoder.encode(inputs.passages)
    query_rows = encoder.encode(tuple(query.text for query in inputs.queries))
    embeddings = _embeddings_digest(inputs, passage_rows.vectors.tobytes(), query_rows.vectors.tobytes())
    encoded = perf_counter()
    hits = rank_passages(inputs.intervals, query_rows.vectors, passage_rows.vectors)
    dense = {query.id: ranking for query, ranking in zip(inputs.queries, hits, strict=True)}
    dense_ranked = perf_counter()
    fused = fuse_rankings(aligned, inputs.intervals, lexical, dense)
    timing = LexicalDenseTiming(
        passage_preparation_seconds=inputs.passage_preparation_seconds + passage_rows.tokenize_seconds,
        query_preparation_seconds=inputs.query_preparation_seconds + planned - started + query_rows.tokenize_seconds,
        lexical_index_seconds=indexed - planned, lexical_ranking_seconds=lexical_ranked - indexed,
        passage_encoding_seconds=passage_rows.inference_seconds, query_encoding_seconds=query_rows.inference_seconds,
        dense_ranking_seconds=dense_ranked - encoded, fusion_seconds=perf_counter() - dense_ranked,
        assembly_seconds=0.0, request_seconds=0.0, verification_seconds=0.0, peak_process_mib=_peak_mib(),
        matrix_builds=int(bool(inputs.intervals)), matrix_reuses=max(0, len(inputs.queries) - 1) if inputs.intervals else 0,
    )
    return _RankedPacket(inputs, lexical_queries, lexical, dense, fused, embeddings, timing)


def _receipt(
    base: _ReceiptIdentity, ranked: _RankedPacket, trace: RetrievedContext,
    prepared: PreparedReconciliation, source_ids: tuple[str, ...],
) -> LexicalDenseRetrievalReceipt:
    shared = _build_receipt(base, trace, prepared).model_dump()
    shared['rankings_sha256'] = value_digest([
        (row.query.id, [(asdict(hit.interval), [hit.score.numerator, hit.score.denominator]) for hit in row.passages])
        for row in ranked.fused
    ])
    return LexicalDenseRetrievalReceipt(
        **shared, passage_inventory_sha256=value_digest([asdict(span) for span in ranked.inputs.intervals]),
        lexical_queries_sha256=value_digest([asdict(query) for query in ranked.lexical_queries]),
        dense_queries_sha256=value_digest([asdict(query) for query in ranked.inputs.queries]),
        embeddings_sha256=ranked.embeddings_sha256,
        lexical_rankings_sha256=_native_ranking_digest(ranked.lexical_rankings),
        dense_rankings_sha256=_native_ranking_digest(ranked.dense_rankings),
        relationship_ranks_sha256=_relationship_rank_digest(trace.rankings, source_ids),
    )


def _native_ranking_digest(rankings: dict[str, tuple[RankedPassage, ...]]) -> str:
    return value_digest([(identity, [(asdict(hit.interval), hit.score.hex()) for hit in ranking])
                         for identity, ranking in rankings.items()])


def _relationship_rank_digest(rankings: tuple[RankedQuery, ...], source_ids: tuple[str, ...]) -> str:
    # The shared fusion supplies assembly order. Commit the numeric best ranks as well without changing its contract.
    ordered = best_rank_fusion(rankings, {source_id: index for index, source_id in enumerate(source_ids)})
    best: dict[RelationshipTriple, dict[SourceInterval, int]] = {relationship: {} for relationship in ordered}
    for row in rankings:
        for relationship in {origin.relationship for origin in row.query.origins}:
            ranks = best[relationship]
            for rank, passage in enumerate(row.passages, 1):
                ranks[passage.interval] = min(rank, ranks.get(passage.interval, rank))
    return value_digest([
        (relationship, [(asdict(span), best[relationship][span]) for span in ordered[relationship]])
        for relationship in sorted(ordered)
    ])


def _binding(encoder: DenseEncoder) -> LexicalDenseRetrievalBinding:
    lexical = trusted_retrieval_binding()
    dense = _dense_binding(encoder)
    package = Path(__file__).resolve().parents[1]
    code = {name: value_digest((package / name).read_text()) for name in _CODE}
    code.update(lexical=lexical.code_sha256, dense=dense.code_sha256)
    environment = {f'lexical:{key}': value for key, value in lexical.environment.items()}
    environment.update({f'dense:{key}': value for key, value in dense.environment.items()})
    environment.update(_verified_runtime_files(encoder))
    policy = {f'lexical:{key}': value for key, value in lexical.policy.items()}
    policy.update({f'dense:{key}': value for key, value in dense.policy.items()})
    design = get_agent_design(LEXICAL_DENSE_HYBRID_RECONCILIATION).commit()
    policy.update({
        'agent_design': design.id, 'agent_design_sha256': value_digest(design.model_dump(mode='json')),
        'alignment': ALIGNMENT_VERSION,
        'rrf': RRF_VERSION, 'rrf_constant': RRF_CONSTANT, 'input_capacity': INPUT_CAPACITY,
        'ties': 'source-start-end', 'dense_normalization': 'binary64-fixed-einsum-l2',
    })
    return LexicalDenseRetrievalBinding(code_sha256=value_digest(code), policy=policy, environment=environment)


def _verified_runtime_files(encoder: DenseEncoder) -> dict[str, str]:
    files = {
        name: _runtime_distribution(name, name.replace('-', '_'))
        for name in ('bm25s', 'pydantic', 'pydantic-core')
    }
    if files['bm25s'] != f'0.3.17:{_BM25_WHEEL_FILES}':
        raise ValueError('Installed BM25 dependency differs from the pinned wheel files')
    # Recheck the binaries and code recorded when the singleton encoder was loaded.
    for name in _DENSE_DISTRIBUTIONS:
        if name in encoder.environment:
            current = _runtime_distribution(name, name)
            if current != encoder.environment[name]:
                raise ValueError(f'Loaded dense runtime dependency changed: {name}')
            files[name] = current
    return {f'wheel_files:{name}': digest for name, digest in files.items()}


def _runtime_distribution(name: str, module: str) -> str:
    installed = distribution(name)
    expected = Path(str(installed.locate_file(f'{module}/__init__.py'))).resolve()
    loaded = getattr(sys.modules.get(module), '__file__', None)
    if not loaded or Path(loaded).resolve() != expected:
        raise ValueError(f'Loaded dependency is outside the verified wheel: {name}')
    return f'{installed.version}:{_verify_distribution(name, installed.version)}'
