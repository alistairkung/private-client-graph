"""Verify the frozen worker lineage for a retained reconciliation Run."""
import re
from dataclasses import dataclass
from pathlib import Path

from benchmark_v3.evaluation_protocol import UnavailablePrediction
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput, WorkerRole
from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket, build_reconciliation_packet

from .artifacts import Bundle
from .benchmark_v4 import BenchmarkWorkload
from .live_accounting import plan_digest, retained_run_attempts
from .parallel_discovery_replay import read_worker_receipt
from .plan import Pricing
from .retained_inputs import RetainedDiscoveryCondition, RetainedDiscoveryLineage, input_digests, value_digest
from .run_plan import RunPlan


@dataclass(frozen=True)
class DiscoveryOrigin:
    lineage: RetainedDiscoveryLineage
    packets: dict[str, ReconciliationPacket]
    unavailable: dict[str, UnavailablePrediction]
    worker_attempt_ids: dict[str, dict[WorkerRole, str]]
    attempts: list[dict]
    pricing: Pricing | None


def load_discovery_origin(root: Path, experiment_id: str, run_id: str,
                          workload: BenchmarkWorkload, task_id: str) -> DiscoveryOrigin:
    """Replay one completed live parent without consuming old spending authority."""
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
        raise ValueError('Reconciliation requires a compatible Parallel Discovery Run in this Experiment')

    attempts, reasons = retained_run_attempts(parent)
    if reasons:
        raise ValueError('Parallel Discovery origin is missing authoritative receipts')
    verified = evaluate_retained_run(parent, workload, attempts=attempts)
    if verified.evaluation.summary.state != 'complete' or len(verified.results) != len(workload.inputs):
        raise ValueError('Parallel Discovery origin must be a completed graph stage')
    receipts = {attempt['attempt_id']: attempt for attempt in attempts}
    packets, unavailable, conditions, worker_ids = {}, {}, {}, {}
    for item, template, slot in zip(workload.roster.inputs, plan.inputs, plan.planned_slots, strict=True):
        assert slot.worker_attempt_ids is not None and template.sources is not None
        worker_ids[slot.sample_id] = slot.worker_attempt_ids
        pair = {role: receipts.get(attempt_id) for role, attempt_id in slot.worker_attempt_ids.items()}
        validated: dict[WorkerRole, WorkerOutput] = {}
        for role in WORKER_ROLES:
            audit, output = read_worker_receipt(slot.worker_attempt_ids[role], pair[role], template.sources)
            if audit.status == 'completed' and output is not None:
                validated[role] = output
        packet_digest = None
        if len(validated) == len(WORKER_ROLES):
            packet = build_reconciliation_packet(template.sources, validated)
            packets[slot.sample_id] = packet
            packet_digest = value_digest(packet.model_dump(mode='json'))
        else:
            prediction = verified.predictions[item.id]
            if not isinstance(prediction, UnavailablePrediction):
                raise ValueError('Worker admission differs from the retained Parallel Discovery outcome')
            unavailable[slot.sample_id] = prediction
        conditions[template.sample_id] = RetainedDiscoveryCondition(
            source_digest=input_digests(template)['source_digest'], packet_digest=packet_digest,
            receipt_digests={role: value_digest(receipt) if receipt is not None else None
                             for role, receipt in pair.items()})
    lineage = RetainedDiscoveryLineage(run_id=run_id, plan_digest=plan_digest(parent),
        experiment_id=experiment_id, conditions=conditions)
    return DiscoveryOrigin(lineage, packets, unavailable, worker_ids, attempts, plan.pricing)


def verify_discovery_origin(bundle: Bundle, workload: BenchmarkWorkload) -> DiscoveryOrigin | None:
    assert isinstance(bundle.plan, RunPlan)
    frozen = bundle.plan.retained_discovery_lineage
    if frozen is None:
        return None
    if bundle.plan.experiment_id != frozen.experiment_id:
        raise ValueError('Parallel Discovery origin must belong to this Experiment')
    origin = load_discovery_origin(bundle.path.parent, frozen.experiment_id, frozen.run_id,
                                   workload, bundle.plan.task_id)
    if origin.lineage != frozen:
        raise ValueError('Parallel Discovery origin differs from its frozen worker lineage')
    return origin
