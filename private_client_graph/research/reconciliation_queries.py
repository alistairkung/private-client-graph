"""Build the two documentary search families from the admitted worker projection."""
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from private_client_graph.extraction.final_supported_relationships import RelationshipTriple, relationship_key
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerRole
from private_client_graph.extraction.reasoned_reconciliation import ReconciliationEvidence, ReconciliationWorkerPacket

from .digests import value_digest
from .retrieval import LexicalTokenizer

QUERY_STRATEGY_VERSION = 'hybrid-worker-queries-v1'


@dataclass(frozen=True)
class QueryOrigin:
    family: Literal['endpoint', 'finding']
    relationship: RelationshipTriple
    worker: WorkerRole
    worker_reference: str
    finding_kind: str | None
    quotations: tuple[str, ...]
    source_ids: tuple[str, ...]


@dataclass(frozen=True)
class DocumentaryQuery:
    terms: tuple[str, ...]
    origins: tuple[QueryOrigin, ...]

    @property
    def id(self) -> str:
        return value_digest(self.terms)


def reconciliation_queries(workers: Mapping[WorkerRole, ReconciliationWorkerPacket],
                           evidence: Sequence[ReconciliationEvidence],
                           tokenize: LexicalTokenizer) -> tuple[DocumentaryQuery, ...]:
    registered = {quote.reference: quote for quote in evidence}
    queries: dict[tuple[str, ...], list[QueryOrigin]] = defaultdict(list)

    def add(origin: QueryOrigin, parts: Sequence[str]) -> None:
        terms = tuple(sorted({term for part in parts for term in tokenize(part)}))
        if terms:
            queries[terms].append(origin)

    for role in WORKER_ROLES:
        worker = workers[role]
        for item in worker.candidates:
            candidate = item.candidate
            key = relationship_key(candidate.source_name, candidate.relationship_type, candidate.target_name)
            references = (item.evidence_reference,) if item.evidence_reference else ()
            add(QueryOrigin('endpoint', key, role, item.reference, None, references, (candidate.source_id,)),
                (key[0], key[2]))
        for finding_input in worker.findings:
            finding = finding_input.finding
            key = relationship_key(finding.source_name, finding.relationship_type, finding.target_name)
            finding_references = tuple(sorted({ref for ref in finding_input.evidence_references if ref is not None}))
            quotes = tuple(registered[ref] for ref in finding_references)
            source_ids = tuple(sorted({quote.source_id for quote in quotes}))
            names = (key[0], key[2])
            add(QueryOrigin('endpoint', key, role, finding_input.reference, finding.kind, finding_references, source_ids), names)
            if quotes:
                add(QueryOrigin('finding', key, role, finding_input.reference, finding.kind, finding_references, source_ids),
                    (*names, *(quote.supporting_text for quote in quotes)))
    return tuple(DocumentaryQuery(terms, tuple(queries[terms])) for terms in sorted(queries))
