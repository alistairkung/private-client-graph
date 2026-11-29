"""Project the sealed adjudication and its worker provenance for one Condition."""
from typing import Any, Literal

from pydantic import BaseModel, Field

from private_client_graph.extraction.parallel_discovery import WorkerRole
from private_client_graph.research.benchmark_v4_discovery_origin import DiscoveryOrigin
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


class ReconciliationInspection(ReconciliationAudit):
    inputs: list[ReconciliationInputInspection]
    evidence: list[ReconciliationEvidenceInspection]
    raw_response: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


def project_reconciliation_inspection(plan: RunPlan, origin: DiscoveryOrigin, slot: ObservationSlot,
                                      result: ResearchResult | None, attempt: dict | None) -> ReconciliationInspection:
    result = result or build_reconciliation_result(plan, origin, slot, attempt)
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
    return ReconciliationInspection(**audit.model_dump(), inputs=inputs, evidence=evidence, raw_response=raw)
