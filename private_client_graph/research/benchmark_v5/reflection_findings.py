"""Construction-local pending findings and explicit disposition on a draft."""
from typing import Literal

from pydantic import Field

from private_client_graph.research.retained_inputs import value_digest

from .construction_tools import ConstructionFinding, DocumentarySeverity, FindingDisposition, MaterialityFinding
from .contracts import Contract, Key
from .qualification import exact


class RepairAttempt(Contract):
    slot: str
    status: Literal['authorized', 'rejected']
    targets: tuple[Key, ...]
    brief_replacements: tuple[Key, ...]
    before_digests: dict[Key, str] | None = Field(default=None, exclude_if=lambda value: value is None)


class PendingFinding(Contract):
    id: str
    finding: ConstructionFinding
    first_seen: str
    original_source_digest: str
    attempts: list[RepairAttempt] = Field(default_factory=list)
    disposition: FindingDisposition | None = None
    severity: DocumentarySeverity | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def blocks_freeze(self) -> bool:
        # Legacy reflection allowed an explicit deferral. Post-freeze completion still checks those findings.
        return self.severity != 'advisory' and (self.disposition is None or (
            self.severity is not None and self.disposition.status == 'deferred'))


def record_findings(existing: list[PendingFinding], proposals: tuple[ConstructionFinding, ...],
                    documents: dict[str, str], slot: str) -> list[PendingFinding]:
    records = {row.id: row for row in existing}
    for finding in proposals:
        if (finding.source_id not in documents
                or not any(citation.source_id == finding.source_id for citation in finding.basis)
                or not all(exact(citation, documents) for citation in finding.basis)):
            raise ValueError('A suspected defect requires a known target and exact Source basis')
        payload = finding.model_dump(mode='json', exclude={'severity'})
        identity = 'f-' + value_digest(payload)[:12]
        severity = finding.severity if isinstance(finding, MaterialityFinding) else None
        if identity in records and severity != records[identity].severity:
            raise ValueError('Use a disposition to resolve a recorded concern instead of changing its severity')
        records.setdefault(identity, PendingFinding(id=identity, finding=ConstructionFinding.model_validate(payload),
                           first_seen=slot, severity=severity,
                           original_source_digest=value_digest(documents[finding.source_id])))
    substantive = sum(row.severity != 'advisory' for row in records.values())
    if substantive > 8:
        raise ValueError('At most eight findings may be tracked in this reflection')
    if len(records) - substantive > 4:
        raise ValueError('At most four advisory findings may be tracked in this reflection')
    return list(records.values())


def record_repair(records: list[PendingFinding], attempt: RepairAttempt) -> list[PendingFinding]:
    return [row.model_copy(update={'attempts': [*row.attempts, attempt]})
            if row.finding.source_id in attempt.targets and row.blocks_freeze else row for row in records]


def disposition_findings(records: list[PendingFinding], dispositions: tuple[FindingDisposition, ...],
                         documents: dict[str, str], *, accept: bool) -> list[PendingFinding]:
    updates = {row.finding_id: row for row in dispositions}
    pending = {row.id for row in records if row.blocks_freeze}
    if len(updates) != len(dispositions) or not updates.keys() <= pending:
        raise ValueError('Dispositions must identify distinct outstanding findings')
    if accept and pending - updates.keys():
        raise ValueError('Record a disposition for every outstanding finding before accepting')
    if accept and any(row.severity and row.blocks_freeze and updates[row.id].status == 'deferred' for row in records):
        raise ValueError('Material defects and uncertainties must be resolved or refuted before freezing')
    outcomes = []
    for record in records:
        decision = updates.get(record.id)
        if decision is None:
            outcomes.append(record)
            continue
        if (decision.status != 'deferred' and not decision.basis
                or any(not exact(citation, documents) for citation in decision.basis)):
            raise ValueError('Resolution or refutation requires exact current Source basis')
        if decision.status == 'resolved':
            source_id = record.finding.source_id
            if (not any(attempt.status == 'authorized' for attempt in record.attempts)
                    or value_digest(documents[source_id]) == record.original_source_digest
                    or not any(citation.source_id == source_id for citation in decision.basis)):
                raise ValueError('Resolution requires an observed change and exact Evidence from the repaired Source')
        outcomes.append(record.model_copy(update={'disposition': decision}))
    return outcomes
