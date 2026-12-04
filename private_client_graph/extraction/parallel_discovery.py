"""Independent documentary discovery prompts and their structured output."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from private_client_graph.models import RelationshipType, SourcedRelationshipCandidate
from private_client_graph.models.source import Source

from .semantic import ExtractorVersion, sourced_extraction_messages, sourced_extraction_prompt

WorkerRole = Literal['graph_worker', 'evidence_worker']
WORKER_ROLES: tuple[WorkerRole, WorkerRole] = ('graph_worker', 'evidence_worker')
WorkerPromptVersion = Literal['research-v1', 'live-dense-v1']


class FindingQuotation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source_id: str = Field(min_length=1)
    supporting_text: str = Field(min_length=1)


class DocumentaryFinding(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source_name: str = Field(min_length=1)
    relationship_type: RelationshipType
    target_name: str = Field(min_length=1)
    kind: Literal['complementary_support', 'condition', 'contradiction', 'supersession', 'identity', 'direction']
    quotations: list[FindingQuotation] = Field(min_length=1)
    explanation: str = Field(min_length=1)


class WorkerOutput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    relationships: list[SourcedRelationshipCandidate]
    findings: list[DocumentaryFinding]


_GRAPH_TASK = """GRAPH WORKER

Find the complete operative relationship set across the Sources. Prioritise
correct identity, type, direction and current status. Attach direct Source support
and record material qualifications as Documentary Findings.
"""

_EVIDENCE_TASK = """EVIDENCE WORKER

Examine the entire Source set for distinct material passages establishing identity,
direction, authority, timing, conditions, fulfilment, contradiction or supersession.
Follow explicit references and unambiguous documentary chains. Propose every operative
relationship you can confidently support, even when an individual quotation establishes
only part of the proof. Attach each confidently attributable exact passage to the
relationship as a candidate row. Use Documentary Findings for conditions, contradictions,
supersession and uncertain links that cannot safely become operative candidates.
"""

_WORKER_VERSION: dict[WorkerRole, ExtractorVersion] = {'graph_worker': 'v1', 'evidence_worker': 'v2'}
_WORKER_TASK = {'graph_worker': _GRAPH_TASK, 'evidence_worker': _EVIDENCE_TASK}

_OUTPUT = """OUTPUT CONTRACT

Return only WorkerOutput, an object with two lists.

- relationships contains operative Relationship Candidates. Each row has source_name,
  relationship_type, target_name, source_id and supporting_text. Use separate rows
  with matching endpoints and relationship type for complementary exact quotations.
  A quotation may support one part of the claim when read with the others.
- findings contains Documentary Findings about any relationship, including one absent
  from relationships. Each finding has source_name, relationship_type, target_name,
  kind (complementary_support, condition, contradiction, supersession, identity or
  direction), quotations and a concise explanation. Every entry in quotations has
  source_id and supporting_text, copied verbatim from the attributed Source. For an
  unconfirmed condition, quote the passage imposing it and explain what remains unconfirmed.

Use an empty list as needed. Keep explanations in findings. Do not add entity IDs,
entity types, graph references, confidence scores or temporal fields.
"""


_LIVE_DENSE_QUOTATIONS_V1 = """SOURCE ATTRIBUTION

Copy each supporting_text as one contiguous span from a single Source's text.
For each quotation, copy source_id from the id of that same Source object.
Use separate entries for separated passages. Before returning, check that each
quotation occurs exactly in the Source named by its source_id. Omit quotations
you cannot verify and omit a finding if it has no verified quotation.
"""


def worker_prompt(role: WorkerRole, *, version: WorkerPromptVersion = 'research-v1') -> str:
    instructions = sourced_extraction_prompt(_WORKER_VERSION[role]).split('OUTPUT CONTRACT\n', 1)[0]
    prompt = f'{_WORKER_TASK[role]}\n{instructions}{_OUTPUT}'
    if version == 'live-dense-v1':
        return f'{prompt}\n{_LIVE_DENSE_QUOTATIONS_V1}'
    return prompt


def worker_messages(role: WorkerRole, sources: list[Source], *,
                    version: WorkerPromptVersion = 'research-v1') -> list[tuple[str, str]]:
    _, source_message = sourced_extraction_messages(sources)
    return [('system', worker_prompt(role, version=version)), source_message]
