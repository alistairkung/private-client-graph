"""Verify a retained Parallel Discovery parent for reconciliation or reflection."""
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Generic, TypeVar

from benchmark_v3.evaluation_protocol import UnavailablePrediction
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput, WorkerRole
from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket, build_reconciliation_packet
from private_client_graph.extraction.reflector import ReflectionPacket, build_reflection_packet
from private_client_graph.models.source import Source

from .artifacts import Bundle
from .benchmark_v4 import BenchmarkWorkload
from .live_accounting import plan_digest, retained_run_attempts
from .parallel_discovery_replay import read_worker_receipt
from .plan import Pricing
from .retained_inputs import RetainedDiscoveryCondition, RetainedDiscoveryLineage, input_digests, value_digest
from .results import ResearchResult
from .run_plan import RunPlan

if TYPE_CHECKING:
    from .benchmark_v4_run import VerifiedV4Run

Packet = TypeVar('Packet', ReconciliationPacket, ReflectionPacket)


@dataclass(frozen=True)
class WorkerOrigin(Generic[Packet]):
    lineage: RetainedDiscoveryLineage
    packets: dict[str, Packet]
    unavailable: dict[str, UnavailablePrediction]
    worker_attempt_ids: dict[str, dict[WorkerRole, str]]
    attempts: list[dict]
    pricing: Pricing | None


class DiscoveryOrigin(WorkerOrigin[ReconciliationPacket]):
    pass


@dataclass(frozen=True)
class ReflectionOrigin(WorkerOrigin[ReflectionPacket]):
    parent_results: dict[str, ResearchResult]


def load_discovery_origin(root: Path, experiment_id: str, run_id: str,
                          workload: BenchmarkWorkload, task_id: str) -> DiscoveryOrigin:
    """Replay one completed live parent without consuming old spending authority."""
    parent, plan, attempts, verified = _verified_parent(root, experiment_id, run_id, workload, task_id)
    failures = {slot.sample_id: prediction for item, slot in zip(workload.roster.inputs, plan.planned_slots, strict=True)
                if isinstance(prediction := verified.predictions.get(item.id), UnavailablePrediction)}
    return replay_discovery_origin(parent, plan, experiment_id, attempts, failures)


def replay_discovery_origin(parent: Bundle, plan: RunPlan, experiment_id: str, attempts: list[dict],
                            failures: dict[str, UnavailablePrediction]) -> DiscoveryOrigin:
    """Build reconciliation packets once the benchmark adapter has verified custody."""
    receipts = {attempt['attempt_id']: attempt for attempt in attempts}
    packets, unavailable, conditions, worker_ids = {}, {}, {}, {}
    for template, slot in zip(plan.inputs, plan.planned_slots, strict=True):
        assert slot.worker_attempt_ids is not None and template.sources is not None
        worker_ids[slot.sample_id] = slot.worker_attempt_ids
        pair = {role: receipts.get(attempt_id) for role, attempt_id in slot.worker_attempt_ids.items()}
        validated = _admitted_workers(template.sources, slot.worker_attempt_ids, pair)
        packet_digest = None
        if len(validated) == len(WORKER_ROLES):
            packet = build_reconciliation_packet(template.sources, validated)
            packets[slot.sample_id] = packet
            packet_digest = value_digest(packet.model_dump(mode='json'))
        else:
            if slot.sample_id not in failures:
                raise ValueError('Worker admission differs from the retained Parallel Discovery outcome')
            unavailable[slot.sample_id] = failures[slot.sample_id]
        conditions[template.sample_id] = RetainedDiscoveryCondition(
            source_digest=input_digests(template)['source_digest'], packet_digest=packet_digest,
            receipt_digests=_receipt_digests(pair))
    lineage = RetainedDiscoveryLineage(run_id=parent.path.name, plan_digest=plan_digest(parent),
        experiment_id=experiment_id, conditions=conditions)
    return DiscoveryOrigin(lineage, packets, unavailable, worker_ids, attempts, plan.pricing)


def load_reflection_origin(root: Path, experiment_id: str, run_id: str,
                           workload: BenchmarkWorkload, task_id: str, *, version: int = 1) -> ReflectionOrigin:
    """Bind review packets to successfully published parent graphs and sealed workers."""
    parent, plan, attempts, verified = _verified_parent(root, experiment_id, run_id, workload, task_id)
    results = {}
    failures = {}
    for item, slot in zip(workload.roster.inputs, plan.planned_slots, strict=True):
        result = verified.results[item.id]
        results[slot.sample_id] = result
        outcome = verified.evaluation.qualified.conditions.get(item.id, verified.evaluation.consensus).outcome
        if outcome != 'scored':
            failures[slot.sample_id] = UnavailablePrediction(outcome, result.error_type)
    return replay_reflection_origin(parent, plan, experiment_id, attempts, results, failures, version=version)


def replay_reflection_origin(parent: Bundle, plan: RunPlan, experiment_id: str, attempts: list[dict],
                             results: dict[str, ResearchResult], failures: dict[str, UnavailablePrediction],
                             *, version: int) -> ReflectionOrigin:
    """Build exact review packets from verified published graphs and worker receipts."""
    from .agent_designs import PARALLEL_DISCOVERY_REFLECTOR, get_agent_design
    from .reflection_replay import reflection_request

    receipts = {attempt['attempt_id']: attempt for attempt in attempts}
    settings = get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, version=version).default_settings()
    packets, unavailable, conditions, worker_ids = {}, {}, {}, {}
    for template, slot in zip(plan.inputs, plan.planned_slots, strict=True):
        assert slot.worker_attempt_ids is not None and template.sources is not None
        result = results[slot.sample_id]
        failure = failures.get(slot.sample_id)
        worker_ids[slot.sample_id] = slot.worker_attempt_ids
        pair = {role: receipts.get(attempt_id) for role, attempt_id in slot.worker_attempt_ids.items()}
        packet_digest = graph_digest = request_digest = None
        if failure is None:
            if result.state is None or result.graph is None or result.sourced_extraction is None:
                raise ValueError('Reflection requires a published parent graph')
            workers = _admitted_workers(template.sources, slot.worker_attempt_ids, pair)
            if len(workers) != len(WORKER_ROLES):
                raise ValueError('Published Parallel Discovery graph is missing admitted worker receipts')
            packet = build_reflection_packet(result.state, workers)
            packets[slot.sample_id] = packet
            packet_digest = value_digest(packet.model_dump(mode='json'))
            graph_digest = value_digest(result.state.model_dump(mode='json'))
            request_digest = value_digest(reflection_request(packet, settings, version=version).model_dump(mode='json'))
        else:
            unavailable[slot.sample_id] = failure
        conditions[template.sample_id] = RetainedDiscoveryCondition(
            source_digest=input_digests(template)['source_digest'], packet_digest=packet_digest,
            receipt_digests=_receipt_digests(pair), parent_graph_digest=graph_digest,
            parent_outcome=failure.outcome if failure else 'scored', request_digest=request_digest)
    lineage = RetainedDiscoveryLineage(run_id=parent.path.name, plan_digest=plan_digest(parent),
        experiment_id=experiment_id, conditions=conditions)
    return ReflectionOrigin(lineage, packets, unavailable, worker_ids, attempts, plan.pricing, results)


def _verified_parent(root: Path, experiment_id: str, run_id: str, workload: BenchmarkWorkload,
                     task_id: str) -> tuple[Bundle, RunPlan, list[dict], 'VerifiedV4Run']:
    from .benchmark_v4_run import evaluate_retained_run, require_frozen_plan
    if not re.fullmatch(r'[a-f0-9]{32}', run_id):
        raise ValueError('Invalid Parallel Discovery origin identity')
    path = root / run_id
    if path.is_symlink() or any(item.is_symlink() for item in path.rglob('*')):
        raise ValueError('Parallel Discovery origin cannot contain symlinks')
    parent = Bundle.open(path)
    plan = require_frozen_plan(parent, workload)
    if (not plan.is_parallel_discovery or plan.execution_mode != 'live' or plan.task_id != task_id
            or plan.experiment_id != experiment_id or plan.run_id != run_id):
        raise ValueError('Retained review requires a compatible Parallel Discovery Run in this Experiment')

    attempts, reasons = retained_run_attempts(parent)
    if reasons:
        raise ValueError('Parallel Discovery origin is missing authoritative receipts')
    verified = evaluate_retained_run(parent, workload, attempts=attempts)
    if verified.evaluation.summary.state != 'complete' or len(verified.results) != len(workload.inputs):
        raise ValueError('Parallel Discovery origin must be a completed graph stage')
    return parent, plan, attempts, verified


def _admitted_workers(sources: list[Source], ids: dict[WorkerRole, str],
                      pair: dict[WorkerRole, dict | None]) -> dict[WorkerRole, WorkerOutput]:
    outputs = {}
    for role in WORKER_ROLES:
        audit, output = read_worker_receipt(ids[role], pair[role], sources)
        if audit.status == 'completed' and output is not None:
            outputs[role] = output
    return outputs


def _receipt_digests(pair: dict[WorkerRole, dict | None]) -> dict[str, str | None]:
    return {role: value_digest(receipt) if receipt is not None else None for role, receipt in pair.items()}


def verify_discovery_origin(bundle: Bundle, workload: BenchmarkWorkload) -> DiscoveryOrigin | ReflectionOrigin | None:
    assert isinstance(bundle.plan, RunPlan)
    frozen = bundle.plan.retained_discovery_lineage
    if frozen is None:
        return None
    if bundle.plan.experiment_id != frozen.experiment_id:
        raise ValueError('Parallel Discovery origin must belong to this Experiment')
    args = (bundle.path.parent, frozen.experiment_id, frozen.run_id, workload, bundle.plan.task_id)
    origin = (load_reflection_origin(*args, version=bundle.plan.benchmark_design().label.version)
              if bundle.plan.is_reflection else load_discovery_origin(*args))
    if origin.lineage != frozen:
        raise ValueError('Parallel Discovery origin differs from its frozen worker lineage')
    return origin
