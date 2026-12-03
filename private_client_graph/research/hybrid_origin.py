"""Project review inputs from verified retained graph origins."""
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, TypeVar

from pydantic import BaseModel

from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput, WorkerRole
from private_client_graph.extraction.reflector import VerifiedReflectionDecision
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.models.source import Source
from .agent_designs import HYBRID_RECONCILIATION, PARALLEL_DISCOVERY, PARALLEL_DISCOVERY_REFLECTOR
from .artifacts import Bundle, checksum
from .benchmark_v4 import BenchmarkWorkload
from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .benchmark_v4_run import evaluate_retained_run, graph_stage_complete
from .digests import value_digest
from .live_accounting import retained_run_attempts
from .parallel_discovery_replay import read_worker_receipt
from .results import ResearchResult
from .run_plan import RunPlan


T = TypeVar('T', bound=BaseModel)


@dataclass(frozen=True)
class DomainValue(Generic[T]):
    """A deeply immutable model value. Materialization returns a detached model."""

    model: type[T]
    data: bytes

    @classmethod
    def freeze(cls, value: T) -> 'DomainValue[T]':
        return cls(type(value), value.model_dump_json().encode())

    def read(self) -> T:
        return self.model.model_validate_json(self.data)


VerifiedWorkers = tuple[tuple[WorkerRole, DomainValue[WorkerOutput], str], ...]


@dataclass(frozen=True)
class HybridCondition:
    id: str
    parent_run_id: str
    case_id: str
    sources: tuple[DomainValue[Source], ...]
    state: DomainValue[CanonicalState] | None
    candidates: DomainValue[SourcedExtractionResult] | None
    parent_status: str
    parent_stage: str | None
    parent_error: str | None
    parent_result_digest: str
    parent_receipt_digest: str | None
    workers: VerifiedWorkers
    reflection_decisions: tuple[DomainValue[VerifiedReflectionDecision], ...] = ()

    @property
    def commitment(self) -> str:
        return value_digest({
            'condition': self.id, 'case': self.case_id, 'parent': self.parent_run_id,
            'result': self.parent_result_digest, 'receipt': self.parent_receipt_digest,
            'parent_outcome': [self.parent_status, self.parent_stage, self.parent_error],
            'sources': [checksum(source.data) for source in self.sources],
            'state': checksum(self.state.data) if self.state else None,
            'candidates': checksum(self.candidates.data) if self.candidates else None,
            'workers': [(role, checksum(value.data), digest) for role, value, digest in self.workers],
            **({'reflection': [checksum(row.data) for row in self.reflection_decisions]} if self.reflection_decisions else {}),
        })


@dataclass(frozen=True)
class HybridOrigin:
    run_id: str
    manifest_digest: str
    conditions: tuple[HybridCondition, ...]
    design_id: str = HYBRID_RECONCILIATION


def load_hybrid_origin(parent_path: Path, workload: BenchmarkWorkload, *, workers: bool) -> HybridOrigin:
    if parent_path.is_symlink() or any(path.is_symlink() for path in parent_path.rglob('*')):
        raise ValueError('Hybrid origin cannot contain symlinked artifacts')
    bundle = Bundle.open(parent_path)
    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or not plan.is_hybrid_reconciliation or plan.run_id != parent_path.name
            or not graph_stage_complete(bundle)):
        raise ValueError('Expected a completed Hybrid Reconciliation parent Run')
    attempts, reasons = retained_run_attempts(bundle)
    if reasons:
        raise ValueError('Hybrid origin is missing authoritative receipts')
    verified = evaluate_retained_run(bundle, workload, attempts=attempts)
    if not isinstance(verified.origin, DiscoveryOrigin) or verified.evaluation.summary.state != 'complete':
        raise ValueError('Expected verified Hybrid outcomes and Discovery lineage')

    receipts = {receipt['attempt_id']: receipt for receipt in attempts}
    origin = verified.origin
    worker_receipts = {receipt['attempt_id']: receipt for receipt in origin.attempts}
    conditions = []
    for item, sample, slot in zip(workload.roster.inputs, plan.inputs, plan.planned_slots, strict=True):
        result = verified.results[item.id]
        assert sample.sources is not None
        sealed: VerifiedWorkers = ()
        if workers and result.state is not None:
            sealed = _worker_inputs(sample.sources, origin.worker_attempt_ids[slot.sample_id], worker_receipts)
        receipt = receipts.get(slot.reconciliation_attempt_id or '')
        conditions.append(_project(item.id, parent_path.name, sample.sources, result, receipt, sealed))
    return HybridOrigin(parent_path.name, checksum((parent_path / 'manifest.json').read_bytes()), tuple(conditions))


def load_graph_origin(parent_path: Path, workload: BenchmarkWorkload, *, workers: bool) -> HybridOrigin:
    if parent_path.is_symlink() or any(path.is_symlink() for path in parent_path.rglob('*')):
        raise ValueError('Graph origin cannot contain symlinked artifacts')
    bundle = Bundle.open(parent_path)
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or plan.run_id != parent_path.name:
        raise ValueError('Expected a verified graph origin Run')
    if plan.is_hybrid_reconciliation:
        return load_hybrid_origin(parent_path, workload, workers=workers)
    if not (plan.is_parallel_discovery or plan.is_reflection) or plan.execution_mode != 'live':
        raise ValueError('Origin must be a recorded Discovery, Hybrid, or Exact-Edge Reflector Run')
    if plan.is_reflection and (plan.benchmark_design().label.version != 2 or not graph_stage_complete(bundle)):
        raise ValueError('Reflector origin requires an Exact-Edge completed graph stage')
    if workers and not plan.is_parallel_discovery:
        raise ValueError('Origin cannot supply the required Discovery worker inputs')
    attempts, reasons = retained_run_attempts(bundle)
    if reasons:
        raise ValueError('Graph origin is missing authoritative receipts')
    verified = evaluate_retained_run(bundle, workload, attempts=attempts)
    if verified.evaluation.summary.state != 'complete' or len(verified.results) != len(workload.inputs):
        raise ValueError('Graph origin must have complete verified outcomes')
    receipts = {attempt['attempt_id']: attempt for attempt in attempts}
    conditions = []
    for item, sample, slot in zip(workload.roster.inputs, plan.inputs, plan.planned_slots, strict=True):
        result = verified.results[item.id]
        assert sample.sources is not None
        sealed: VerifiedWorkers = ()
        if workers and result.state is not None:
            assert slot.worker_attempt_ids is not None
            sealed = _worker_inputs(sample.sources, slot.worker_attempt_ids, receipts)
        receipt = receipts.get(slot.reflection_attempt_id or '')
        conditions.append(_project(item.id, parent_path.name, sample.sources, result, receipt, sealed))
    return HybridOrigin(parent_path.name, checksum((parent_path / 'manifest.json').read_bytes()), tuple(conditions),
                        PARALLEL_DISCOVERY if plan.is_parallel_discovery else PARALLEL_DISCOVERY_REFLECTOR)


def _project(identity: str, run_id: str, sources: list[Source], result: ResearchResult,
             receipt: dict | None,
             workers: VerifiedWorkers) -> HybridCondition:
    if result.state is not None and (result.state.sources != sources or result.sourced_extraction is None):
        raise ValueError('Published graph differs from its verified Sources or candidates')
    return HybridCondition(
        id=identity, parent_run_id=run_id, case_id=result.case_id,
        sources=tuple(DomainValue.freeze(source) for source in sources),
        state=DomainValue.freeze(result.state) if result.state is not None else None,
        candidates=DomainValue.freeze(result.sourced_extraction) if result.sourced_extraction is not None else None,
        parent_status=result.status, parent_stage=result.stage, parent_error=result.error_type,
        parent_result_digest=value_digest(result.model_dump(mode='json')),
        parent_receipt_digest=value_digest(receipt) if receipt is not None else None, workers=workers,
        reflection_decisions=tuple(DomainValue.freeze(decision) for decision in (
            result.reflection.decisions or () if result.reflection is not None else ())),
    )


def _worker_inputs(sources: list[Source], ids: dict[WorkerRole, str], receipts: dict[str, dict]) -> VerifiedWorkers:
    workers = []
    for role in WORKER_ROLES:
        receipt = receipts[ids[role]]
        audit, output = read_worker_receipt(ids[role], receipt, sources)
        if audit.status != 'completed' or output is None:
            raise ValueError('A published Hybrid graph requires both verified Discovery worker outputs')
        workers.append((role, DomainValue.freeze(output), value_digest(receipt)))
    return tuple(workers)
