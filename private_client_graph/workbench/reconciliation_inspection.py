"""Project the sealed adjudication and its worker provenance for one Condition."""
from typing import Any, Literal

from pydantic import BaseModel, Field

from private_client_graph.extraction.final_supported_relationships import (
    AnchoredCorrection, RelationshipTriple, project_final_supported_relationships,
)
from private_client_graph.extraction.parallel_discovery import WorkerRole
from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket
from private_client_graph.research.benchmark_v4_discovery_origin import DiscoveryOrigin
from private_client_graph.research.provider import ModelRequest
from private_client_graph.research.reconciliation_replay import build_reconciliation_result
from private_client_graph.research.results import ReconciliationAudit, ResearchResult
from private_client_graph.research.run_plan import ObservationSlot, RunPlan


class ReconciliationInputInspection(BaseModel):
    reference: str
    role: WorkerRole
    kind: Literal['candidate', 'finding']
    index: int


class ReconciliationEvidenceOrigin(BaseModel):
    role: WorkerRole
    item_reference: str
    attempt_id: str
    quotation_index: int | None = None


class ReconciliationEvidenceInspection(BaseModel):
    reference: str
    source_id: str
    supporting_text: str
    occurrences: list[ReconciliationEvidenceOrigin]


class DeterministicProcessingInspection(BaseModel):
    status: Literal['not_run', 'validation_failed', 'construction_failed', 'awaiting_publication', 'constructed']
    failure_detail: str | None = None
    retained: list[RelationshipTriple] = Field(default_factory=list)
    corrections: list[AnchoredCorrection] = Field(default_factory=list)
    added: list[RelationshipTriple] = Field(default_factory=list)
    omitted: list[RelationshipTriple] = Field(default_factory=list)


class ReconciliationInspection(ReconciliationAudit):
    inputs: list[ReconciliationInputInspection]
    evidence: list[ReconciliationEvidenceInspection]
    raw_response: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    deterministic_processing: DeterministicProcessingInspection | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


def project_reconciliation_inspection(plan: RunPlan, origin: DiscoveryOrigin, slot: ObservationSlot,
                                      result: ResearchResult | None, attempt: dict | None, *,
                                      verified_request: ModelRequest | None = None) -> ReconciliationInspection:
    retained = result is not None
    result = result or build_reconciliation_result(plan, origin, slot, attempt, verified_request=verified_request)
    audit = result.reconciliation if result else None
    audit = audit or ReconciliationAudit(status='not_attempted', attempt_id=slot.reconciliation_attempt_id)
    packet = origin.packets.get(slot.sample_id)
    raw = (attempt.get('response', {}).get('raw_response')
           if attempt and audit.decisions is None and audit.final_supported is None else None)
    inputs: list[ReconciliationInputInspection] = []
    evidence: list[ReconciliationEvidenceInspection] = []
    if packet is not None:
        attempt_ids = origin.worker_attempt_ids[slot.sample_id]
        for role, worker in packet.workers.items():
            inputs.extend(ReconciliationInputInspection(reference=item.reference, role=role,
                kind='candidate', index=index) for index, item in enumerate(worker.candidates))
            inputs.extend(ReconciliationInputInspection(reference=item.reference, role=role,
                kind='finding', index=index) for index, item in enumerate(worker.findings))
        evidence = [ReconciliationEvidenceInspection(reference=item.reference, source_id=item.source_id,
            supporting_text=item.supporting_text, occurrences=[ReconciliationEvidenceOrigin(
                role=ref.role, item_reference=ref.input_reference, attempt_id=attempt_ids[ref.role],
                quotation_index=ref.quotation_index) for ref in item.occurrences]) for item in packet.evidence]
    return ReconciliationInspection(**audit.model_dump(), inputs=inputs, evidence=evidence, raw_response=raw,
        deterministic_processing=_hybrid_processing(packet, audit, retained) if plan.uses_final_supported_response else None)


def _hybrid_processing(packet: ReconciliationPacket | None, audit: ReconciliationAudit,
                       retained: bool) -> DeterministicProcessingInspection:
    if audit.status == 'decision_error':
        return DeterministicProcessingInspection(status='validation_failed', failure_detail=audit.failure_detail)
    if packet is None or audit.final_supported is None:
        return DeterministicProcessingInspection(status='not_run')
    changes = project_final_supported_relationships(packet, audit.final_supported)
    status: Literal['construction_failed', 'awaiting_publication', 'constructed']
    if audit.status == 'graph_error':
        status = 'construction_failed'
    else:
        status = 'constructed' if retained else 'awaiting_publication'
    return DeterministicProcessingInspection(status=status, failure_detail=audit.failure_detail,
        retained=list(changes.retained), corrections=list(changes.corrections),
        added=list(changes.added), omitted=list(changes.omitted))
