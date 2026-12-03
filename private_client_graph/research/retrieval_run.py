"""Trusted Workbench freeze and exact derivation for the BM25 Hybrid treatment."""
import json
import platform
import unicodedata
from dataclasses import asdict, dataclass, replace
from importlib.metadata import distribution
from pathlib import Path
from typing import Literal, TypedDict

from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket
from private_client_graph.extraction.retrieved_reconciliation import RETRIEVED_REQUEST_VERSION

from .artifacts import Bundle
from .benchmark_v4 import BenchmarkWorkload
from .benchmark_v4_discovery_origin import DiscoveryOrigin, verify_discovery_origin
from .bm25_retrieval import BM25_SETTINGS, BM25_TOOL
from .digests import value_digest
from .provider import ModelRequest, ModelSettings, model_request_digest
from .reasoned_reconciliation import PreparedReconciliation, RETRIEVED_HYBRID, ReconciliationContextStrategy
from .reconciliation_context import ASSEMBLY_VERSION, BUDGET_VERSION, FUSION_VERSION
from .reconciliation_queries import QUERY_STRATEGY_VERSION
from .retained_inputs import RetainedDiscoveryCondition
from .retrieval import LEXICAL_TOKENIZER_VERSION
from .retrieval_contracts import FrozenRetrievalPlan, RetrievalBinding, RetrievalCondition, RetrievalReceipt, SelectedInterval
from .retrieved_context_strategy import RetrievedContext, RetrievedContextStrategy

_STRATEGY = RetrievedContextStrategy()
_CODE = ('extraction/final_supported_relationships.py', 'extraction/reasoned_reconciliation.py',
         'extraction/retrieved_reconciliation.py', 'research/bm25_retrieval.py', 'research/reconciliation_context.py',
         'research/reconciliation_queries.py', 'research/source_passages.py', 'research/retrieved_context_strategy.py',
         'research/retrieval.py', 'research/retrieval_run.py', 'research/retrieval_contracts.py', 'research/provider.py',
         'research/reasoned_reconciliation.py')



class _ReceiptIdentity(TypedDict):
    run_id: str
    condition_id: str
    binding_sha256: str
    source_digest: str
    packet_digest: str | None


@dataclass(frozen=True)
class DerivedTreatment:
    receipt: RetrievalReceipt
    prepared: PreparedReconciliation | None = None
    trace: RetrievedContext | None = None


def trusted_retrieval_binding() -> RetrievalBinding:
    package = Path(__file__).resolve().parents[1]
    code = {name: value_digest((package / name).read_text()) for name in _CODE}
    environment = {'python': platform.python_version(), 'implementation': platform.python_implementation(),
                   'unicode': unicodedata.unidata_version, 'system': platform.system(), 'machine': platform.machine(),
                   'libc': ' '.join(platform.libc_ver())}
    lock = package.parent / 'uv.lock'
    if lock.is_file():
        environment['dependency_lock'] = value_digest(lock.read_text())
    for name in ('bm25s', 'numpy', 'pydantic', 'pydantic-core'):
        installed = distribution(name)
        environment[name] = installed.version
        environment[f'{name}_distribution'] = value_digest(installed.read_text('RECORD'))
    return RetrievalBinding(code_sha256=value_digest(code), environment=environment, policy={
        'retriever': BM25_TOOL.version, **BM25_SETTINGS, 'chunker': _STRATEGY.chunker.version,
        'chunk_capacity': _STRATEGY.chunker.capacity, 'chunk_overlap': _STRATEGY.chunker.overlap,
        'tokenizer': LEXICAL_TOKENIZER_VERSION, 'queries': QUERY_STRATEGY_VERSION, 'fusion': FUSION_VERSION,
        'assembly': ASSEMBLY_VERSION, 'budget': BUDGET_VERSION, 'budget_numerator': _STRATEGY.budget.numerator,
        'budget_denominator': _STRATEGY.budget.denominator, 'request': RETRIEVED_REQUEST_VERSION,
    })


def freeze_retrieval_plan(run_id: str, origin: DiscoveryOrigin, settings: ModelSettings) -> FrozenRetrievalPlan:
    binding = trusted_retrieval_binding()
    conditions = {}
    packets = {sample.removesuffix('_fresh_01'): packet for sample, packet in origin.packets.items()}
    for condition_id, lineage in origin.lineage.conditions.items():
        receipt = derive_treatment_condition(run_id, condition_id, lineage, packets.get(condition_id),
                                             settings, binding).receipt
        conditions[condition_id] = RetrievalCondition(receipt=receipt, receipt_sha256=receipt.digest)
    return FrozenRetrievalPlan(binding=binding, conditions=conditions)


def derive_treatment_condition(run_id: str, condition_id: str, lineage: RetainedDiscoveryCondition,
                               packet: ReconciliationPacket | None, settings: ModelSettings,
                               binding: RetrievalBinding) -> DerivedTreatment:
    base: _ReceiptIdentity = dict(run_id=run_id, condition_id=condition_id, binding_sha256=binding.digest,
                                  source_digest=lineage.source_digest, packet_digest=lineage.packet_digest)
    if packet is None:
        if lineage.packet_digest is not None:
            raise ValueError('A frozen verified packet is missing')
        return DerivedTreatment(RetrievalReceipt(**base, disposition='upstream_unavailable'))
    if value_digest(packet.model_dump(mode='json')) != lineage.packet_digest:
        raise ValueError('Worker packet differs from its verified commitment')
    retrieved = _STRATEGY.prepare(packet.model_copy(deep=True), settings)
    if retrieved is None:
        return DerivedTreatment(RetrievalReceipt(**base, disposition='request_envelope_overflow'))
    context = retrieved.assembly.context
    prepared = RETRIEVED_HYBRID.prepare(packet, settings,
        context=ReconciliationContextStrategy(binding.operation, lambda _: context))
    return DerivedTreatment(_build_receipt(base, retrieved, prepared),
        replace(prepared, retrieval_timings=retrieved.timings), retrieved)


def verify_treatment_condition(frozen: FrozenRetrievalPlan, run_id: str, condition_id: str,
                               lineage: RetainedDiscoveryCondition, packet: ReconciliationPacket | None,
                               settings: ModelSettings) -> PreparedReconciliation | None:
    return _verified_derivation(frozen, run_id, condition_id, lineage, packet, settings).prepared


def inspect_retrieval(bundle: Bundle, workload: BenchmarkWorkload, condition_id: str) -> DerivedTreatment:
    """Reconstruct detailed retrieval provenance without contacting a provider."""
    from .benchmark_v4_run import require_frozen_plan

    with bundle.execution_lock(read_only=True):
        plan = require_frozen_plan(bundle, workload)
        if plan.retrieval is None or plan.run_id is None or condition_id not in plan.retrieval.conditions:
            raise ValueError('Unknown retrieved treatment Condition')
        origin = verify_discovery_origin(bundle, workload)
        if not isinstance(origin, DiscoveryOrigin):
            raise ValueError('Retrieved treatment requires verified Discovery workers')
        verify_retrieval_binding(plan.retrieval)
        return _verified_derivation(plan.retrieval, plan.run_id, condition_id,
            origin.lineage.conditions[condition_id], origin.packets.get(f'{condition_id}_fresh_01'), plan.settings)


def _verified_derivation(frozen: FrozenRetrievalPlan, run_id: str, condition_id: str,
                         lineage: RetainedDiscoveryCondition, packet: ReconciliationPacket | None,
                         settings: ModelSettings) -> DerivedTreatment:
    row = frozen.conditions[condition_id]
    derived = derive_treatment_condition(run_id, condition_id, lineage, packet, settings, frozen.binding)
    if row.receipt_sha256 != derived.receipt.digest or row.receipt != derived.receipt:
        raise ValueError('Frozen retrieval receipt differs from independent derivation')
    return derived


def _build_receipt(base: _ReceiptIdentity, retrieved: RetrievedContext,
                   prepared: PreparedReconciliation) -> RetrievalReceipt:
    context = retrieved.assembly.context
    intervals = tuple(SelectedInterval(source_id=source.source_id, start=span.start, end=span.end)
                      for source in context.sources for span in source.passages)
    rankings = [(row.query.id, [(asdict(hit.interval), hit.score.hex()) for hit in row.passages])
                for row in retrieved.rankings]
    budget_omissions = any(decision.outcome == 'budget' and not any(
        row.source_id == decision.interval.source_id and row.start <= decision.interval.start
        and row.end >= decision.interval.end for row in intervals) for decision in retrieved.assembly.decisions)
    disposition: Literal['selected', 'budget_limited', 'no_queries', 'no_matches', 'no_fit']
    if intervals:
        disposition = 'budget_limited' if budget_omissions else 'selected'
    elif not retrieved.queries:
        disposition = 'no_queries'
    else:
        disposition = 'no_fit' if any(row.passages for row in retrieved.rankings) else 'no_matches'
    return RetrievalReceipt(**base, disposition=disposition, intervals=intervals, documentary_bytes=retrieved.documentary_bytes,
        documentary_limit=retrieved.documentary_limit, rendered_request_bytes=retrieved.input_envelope - 512,
        input_envelope=retrieved.input_envelope, query_sha256=value_digest([asdict(query) for query in retrieved.queries]),
        rankings_sha256=value_digest(rankings), assembly_sha256=value_digest([asdict(row) for row in retrieved.assembly.decisions]),
        context_sha256=value_digest(context.model_dump(mode='json')), request_sha256=model_request_digest(prepared.request))



def verify_retrieval_binding(frozen: FrozenRetrievalPlan) -> None:
    if frozen.binding != trusted_retrieval_binding():
        raise ValueError('Trusted retrieval implementation or runtime differs from the frozen binding')


def attempt_commitment(condition: RetrievalCondition) -> dict[str, str]:
    if condition.receipt.request_sha256 is None:
        raise ValueError('An unavailable Condition cannot authorize a model attempt')
    return {'retrieval_receipt_digest': condition.receipt_sha256,
            'request_digest': condition.receipt.request_sha256}


def verify_treatment_attempt(bundle: Bundle, identity: str, attempt: dict, request: ModelRequest,
                             commitment: dict[str, str]) -> None:
    from .live_accounting import verify_retained_attempt

    verify_retained_attempt(bundle, identity, attempt, set())
    prefix = bundle.manifest['experiment_id']
    shared = bundle.task_ledger / 'reservations' / f'{prefix}-{identity}.json'
    start = json.loads(shared.read_text())
    request_json = request.model_dump(mode='json')
    if (start.get('commitment') != commitment or start.get('request') != request_json
            or attempt.get('commitment') != commitment or attempt.get('request') != request_json
            or start.get('status') != 'uncertain'):
        raise ValueError('Retrieved reconciliation reservation commitment differs from its frozen receipt')
    local_path = bundle.path / 'attempts' / f'{identity}.started.json'
    finish_path = bundle.path / 'attempts' / f'{identity}.finished.json'
    if local_path.exists() and json.loads(local_path.read_text()) != start:
        raise ValueError('Retrieved local reservation commitment differs from the task ledger')
    if not finish_path.exists():
        if attempt.get('status') != 'uncertain':
            raise ValueError('Retrieved reconciliation completion is missing its sealed commitment')
        return
    finish = json.loads(finish_path.read_text())
    status = finish.get('status')
    payload = {'response'} if status == 'completed' else {'error_type'}
    keys = {'attempt_id', 'finished_at', 'status', 'commitment', 'provider_seconds'} | payload
    if (not local_path.exists() or finish.keys() != keys or finish.get('attempt_id') != identity
            or status not in ('completed', 'provider_error') or finish.get('commitment') != commitment
            or {**start, **finish} != attempt):
        raise ValueError('Retrieved reconciliation sealed completion has an invalid commitment')
