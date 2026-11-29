"""Project verified Parallel Discovery receipts into one Condition inspection."""
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from private_client_graph.extraction.parallel_discovery import DocumentaryFinding, WorkerOutput, WorkerRole
from private_client_graph.models.sourced_extraction import SourcedRelationshipCandidate
from private_client_graph.research.results import DiscoveryWorkerStatus, ResearchResult

class ParallelWorkerInspection(BaseModel):
    role: WorkerRole
    attempt_id: str
    status: DiscoveryWorkerStatus
    payload: WorkerOutput | None
    failure_detail: str | None
    raw_response: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None,
                                               json_schema_extra={'x-typescript-optional': True})


class ParallelMergeInspection(BaseModel):
    retained_candidates: list[SourcedRelationshipCandidate]
    duplicates_removed: int
    unresolved_challenges: list[DocumentaryFinding]
    directed_conflicts: list[SourcedRelationshipCandidate]
    failure_detail: str | None
    attempt_ids: list[str]
    pair_seconds: float | None


class ParallelDiscoveryInspection(BaseModel):
    workers: list[ParallelWorkerInspection]
    merge: ParallelMergeInspection | None
    pair_seconds: float | None


def project_parallel_discovery(attempt_ids: dict[WorkerRole, str], attempts: Mapping[str, dict],
                               result: ResearchResult | None) -> ParallelDiscoveryInspection:
    workers = [_worker(role, identity, attempts.get(identity), result) for role, identity in attempt_ids.items()]
    audit = result.parallel_discovery if result is not None else None
    if result is None or audit is None or result.sourced_extraction is None:
        return ParallelDiscoveryInspection(workers=workers, merge=None, pair_seconds=audit.pair_seconds if audit else None)
    retained = result.sourced_extraction.relationships
    conflicting = {(row.source_name, row.relationship_type, row.target_name) for row in audit.directed_conflicts}
    conflicting.update((target, kind, source) for source, kind, target in list(conflicting))
    return ParallelDiscoveryInspection(workers=workers, pair_seconds=audit.pair_seconds, merge=ParallelMergeInspection(
        retained_candidates=retained, duplicates_removed=audit.duplicate_candidates,
        unresolved_challenges=[finding for worker in workers if worker.payload is not None
                               for finding in worker.payload.findings if finding.kind != 'complementary_support'],
        directed_conflicts=[row for row in retained
                            if (row.source_name, row.relationship_type, row.target_name) in conflicting],
        failure_detail=audit.graph_error_detail,
        attempt_ids=[worker.attempt_id for worker in workers if worker.status != 'not_attempted'],
        pair_seconds=audit.pair_seconds))


def _worker(role: WorkerRole, identity: str, attempt: dict | None,
            result: ResearchResult | None) -> ParallelWorkerInspection:
    if attempt is None:
        return ParallelWorkerInspection(role=role, attempt_id=identity, status='not_attempted',
                                        payload=None, failure_detail=None)
    response = attempt.get('response', {})
    raw = None
    try:
        payload = WorkerOutput.model_validate(response.get('payload'))
    except ValidationError:
        payload = None
        raw = response.get('raw_response')
    audit = result.parallel_discovery if result is not None else None
    worker = audit.workers.get(role) if audit is not None else None
    status: DiscoveryWorkerStatus = 'parse_error' if attempt['status'] == 'completed' and payload is None else attempt['status']
    return ParallelWorkerInspection(role=role, attempt_id=identity, payload=payload, raw_response=raw,
        status=worker.status if worker is not None else status,
        failure_detail=(worker.error_detail or worker.error_type) if worker is not None else
            attempt.get('error_type') or response.get('error_type'))
