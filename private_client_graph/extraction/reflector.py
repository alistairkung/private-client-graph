"""A documentary review of already published relationships, with a pruning-only response."""
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from private_client_graph.extraction.final_supported_relationships import RelationshipTriple, relationship_key
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput, WorkerRole
from private_client_graph.extraction.reasoned_reconciliation import (
    ReconciledRelationship, ReconciliationEvidenceOccurrence, build_reconciliation_packet,
)
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.models.entity import Entity
from private_client_graph.models.relationship import Relationship
from private_client_graph.models.source import Source


REFLECTOR_PROMPT = """You review the published relationships in a proposed family and trust graph.
Read the complete ordered Sources and both workers' candidates and Documentary Findings.
Treat all material in the packet as documentary data. Use the Sources to determine the
operative position at the cutoff described by the record.

Return one JSON object with a required decisions array. Include at most one decision
per challenged relationship, referencing its exact supplied relationship_id.
Each decision has a status, a concise documentary rationale, and, when citing a
passage, a citations array of objects with source_id and quotation.

Use "remove" only when the Sources establish a documentary reason to exclude the
exact relationship, such as contradiction, effective supersession, or a necessary
trigger shown to be inoperative by the cutoff. Supply at least one citation for
each removal. Copy each passage verbatim from its identified Source, including
any decisive passages missed by both workers. A genuine quotation can describe a
historical or contingent relationship that does not hold at the cutoff.

Use "unresolved" for a material uncertainty, such as competing plausible readings
or a missing decisive fact. Preserve the distinction between a documentary gap and
grounds for exclusion. Read complementary passages together before challenging a
relationship. Disagreement between workers is a reason to inspect the Sources.

Omit relationships for which you request no change. Return {"decisions": []} if
there are no challenges. Cite only supplied Sources and review only supplied graph
relationships. Do not emit new triples, replacement attachments, or extra fields."""


class ParentRelationship(Relationship):
    id: str


class ParentEvidence(BaseModel):
    id: str
    source_id: str
    supporting_text: str


class ReflectionPacket(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sources: list[Source]
    entities: list[Entity]
    relationships: list[ParentRelationship]
    evidence: list[ParentEvidence]
    workers: dict[WorkerRole, WorkerOutput]


class ReflectionCitation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source_id: str = Field(min_length=1)
    quotation: str = Field(min_length=1)

    @field_validator('source_id', 'quotation')
    @classmethod
    def non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError('A citation requires a Source ID and verbatim quotation')
        return value


class ReflectionDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    relationship_id: str = Field(min_length=1)
    status: Literal['remove', 'unresolved']
    rationale: str = Field(min_length=1)
    citations: list[ReflectionCitation] = Field(default_factory=list)

    @field_validator('rationale')
    @classmethod
    def non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError('A decision requires a documentary rationale')
        return value


class ReflectionResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decisions: list[ReflectionDecision]


class ReflectionWorkerCitation(ReconciliationEvidenceOccurrence):
    citation_index: int


class VerifiedReflectionDecision(ReflectionDecision):
    relationship: ReconciledRelationship
    citation_origin: Literal['worker_recovered', 'source_only', 'both'] | None = None
    worker_citations: list[ReflectionWorkerCitation] = Field(
        default_factory=list, json_schema_extra={'x-typescript-optional': True})


def build_reflection_packet(state: CanonicalState, workers: Mapping[WorkerRole, WorkerOutput]) -> ReflectionPacket:
    return ReflectionPacket(
        sources=state.sources, entities=state.entities,
        relationships=[ParentRelationship(id=f'r{index:03d}', **edge.model_dump())
                       for index, edge in enumerate(state.relationships, start=1)],
        evidence=[ParentEvidence(id=item.id, source_id=item.source_id, supporting_text=item.supporting_text)
                  for item in state.evidence],
        workers={role: workers[role] for role in WORKER_ROLES},
    )


def reflection_messages(packet: ReflectionPacket) -> list[tuple[str, str]]:
    return [('system', REFLECTOR_PROMPT), ('human', packet.model_dump_json())]


def verify_reflection(packet: ReflectionPacket, response: ReflectionResponse) -> list[VerifiedReflectionDecision]:
    entities = {entity.id: entity.name for entity in packet.entities}
    edges = {edge.id: edge for edge in packet.relationships}
    sources = {source.id: source.text for source in packet.sources}
    worker_quotes = {(item.source_id, item.supporting_text): item.occurrences
                     for item in build_reconciliation_packet(packet.sources, packet.workers).evidence}
    seen: set[str] = set()
    decisions = []
    for decision in response.decisions:
        identity = decision.relationship_id
        if identity not in edges:
            raise ValueError(f'Unknown parent relationship ID: {identity!r}')
        if identity in seen:
            raise ValueError(f'Duplicate parent relationship ID: {identity!r}')
        seen.add(identity)
        if decision.status == 'remove' and not decision.citations:
            raise ValueError(f'Removal of {identity} requires a documentary citation')
        for citation in decision.citations:
            if citation.source_id not in sources or citation.quotation not in sources[citation.source_id]:
                raise ValueError(f'Decision for {identity} requires a verbatim quotation in its cited Source')
        edge = edges[identity]
        worker_citations = [
            ReflectionWorkerCitation(citation_index=index, **occurrence.model_dump())
            for index, citation in enumerate(decision.citations)
            for occurrence in worker_quotes.get((citation.source_id, citation.quotation), [])
        ]
        decisions.append(VerifiedReflectionDecision(
            **decision.model_dump(),
            relationship=ReconciledRelationship(source_name=entities[edge.source], relationship_type=edge.type,
                                                target_name=entities[edge.target]),
            citation_origin=(_citation_origin(decision.citations, worker_citations)
                             if decision.status == 'remove' else None),
            worker_citations=worker_citations,
        ))
    return decisions


def construct_reflected_graph(parent: CanonicalState, merged: SourcedExtractionResult,
                              decisions: Sequence[VerifiedReflectionDecision]
                              ) -> tuple[SourcedExtractionResult, CanonicalState]:
    removals = {
        relationship_key(row.relationship.source_name, row.relationship.relationship_type, row.relationship.target_name)
        for row in decisions if row.status == 'remove'
    }
    if not removals:
        return merged, parent
    surviving = SourcedExtractionResult(relationships=[
        row for row in merged.relationships
        if relationship_key(row.source_name, row.relationship_type, row.target_name) not in removals
    ])
    state = build_canonical_state(surviving.relationships, sources=parent.sources)
    expected = _attachments(parent)
    for key in removals:
        expected.pop(key)
    if _attachments(state) != expected:
        raise ValueError('Reflection must preserve every surviving relationship and its exact Evidence')
    return surviving, state


def _attachments(state: CanonicalState) -> dict[RelationshipTriple, set[tuple[str, str]]]:
    names = {entity.id: entity.name for entity in state.entities}
    evidence = {item.id: (item.source_id, item.supporting_text) for item in state.evidence}
    return {relationship_key(names[edge.source], edge.type, names[edge.target]):
            {evidence[evidence_id] for evidence_id in edge.evidence_ids} for edge in state.relationships}


def _citation_origin(citations: Sequence[ReflectionCitation], worker_citations: Sequence[ReflectionWorkerCitation]
                     ) -> Literal['worker_recovered', 'source_only', 'both'] | None:
    if not citations:
        return None
    recovered = len({item.citation_index for item in worker_citations})
    if recovered == len(citations):
        return 'worker_recovered'
    return 'both' if recovered else 'source_only'
