"""Construction-local pending findings and explicit disposition on a draft."""
from typing import Literal

from pydantic import Field

from private_client_graph.research.retained_inputs import value_digest

from .construction_tools import ConstructionFinding, FindingDisposition
from .contracts import Contract, Key
from .qualification import exact


class RepairAttempt(Contract):
    slot: str
    status: Literal['authorized', 'rejected']
    targets: tuple[Key, ...]
    brief_replacements: tuple[Key, ...]


class PendingFinding(Contract):
    id: str
    finding: ConstructionFinding
    first_seen: str
    original_source_digest: str
    attempts: list[RepairAttempt] = Field(default_factory=list)
    disposition: FindingDisposition | None = None


def record_findings(existing: list[PendingFinding], proposals: tuple[ConstructionFinding, ...],
                    documents: dict[str, str], slot: str) -> list[PendingFinding]:
    records = {row.id: row for row in existing}
    for finding in proposals:
        if (finding.source_id not in documents
                or not any(citation.source_id == finding.source_id for citation in finding.basis)
                or not all(exact(citation, documents) for citation in finding.basis)):
            raise ValueError('A suspected defect requires a known target and exact Source basis')
        identity = 'f-' + value_digest(finding.model_dump(mode='json'))[:12]
        records.setdefault(identity, PendingFinding(id=identity, finding=finding, first_seen=slot,
                           original_source_digest=value_digest(documents[finding.source_id])))
    if len(records) > 8:
        raise ValueError('At most eight findings may be tracked in this reflection')
    return list(records.values())


def record_repair(records: list[PendingFinding], attempt: RepairAttempt) -> list[PendingFinding]:
    return [row.model_copy(update={'attempts': [*row.attempts, attempt]})
            if row.finding.source_id in attempt.targets and row.disposition is None else row for row in records]


def disposition_findings(records: list[PendingFinding], dispositions: tuple[FindingDisposition, ...],
                         documents: dict[str, str], *, accept: bool) -> list[PendingFinding]:
    updates = {row.finding_id: row for row in dispositions}
    pending = {row.id for row in records if row.disposition is None}
    if len(updates) != len(dispositions) or not updates.keys() <= pending:
        raise ValueError('Dispositions must identify distinct outstanding findings')
    if accept and pending - updates.keys():
        raise ValueError('Record a disposition for every outstanding finding before accepting')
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
