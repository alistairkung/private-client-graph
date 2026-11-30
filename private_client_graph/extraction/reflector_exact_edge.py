"""The piloted Exact-Edge Reflector contract and its frozen v1 predecessor."""
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .reasoned_reconciliation import ReconciledRelationship
from .reflector import (
    REFLECTOR_PROMPT, ReflectionDecision, ReflectionPacket, ReflectionResponse, VerifiedReflectionDecision,
    verify_reflection,
)


class ExactEdgeRemoval(ReflectionDecision):
    status: Literal['remove']
    edge: ReconciledRelationship


class ExactEdgeUnresolved(ReflectionDecision):
    status: Literal['unresolved']


class ExactEdgeResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decisions: list[Annotated[ExactEdgeRemoval | ExactEdgeUnresolved, Field(discriminator='status')]]


def _exact_edge_prompt() -> str:
    example = {'decisions': [
        {'relationship_id': 'r001', 'status': 'remove',
         'rationale': 'The register records the office ended before the cutoff.',
         'citations': [{'source_id': 'EXAMPLE', 'quotation': 'Ada Example retired before the cutoff.'}],
         'edge': {'source_name': 'Ada Example', 'relationship_type': 'trustee_of', 'target_name': 'Example Trust'}},
        {'relationship_id': 'r002', 'status': 'unresolved',
         'rationale': 'The two records give conflicting cutoff dates.', 'citations': []},
    ]}
    return (REFLECTOR_PROMPT
            + '\n\nFor a removal, echo the exact canonical source and target names in their given direction, '
              'and the exact relationship type, in the edge field. Resolve the relationship_id against '
              'the packet before answering. State the decisive reason to exclude that exact relationship '
              'at the cutoff. Omit a supported relationship, including when a nearby edge should be '
              'removed. For an unresolved flag, omit the edge field.'
            + '\n\nExample JSON shape only. Use the exact field names, and use only IDs and passages '
              'from the actual packet. Return the JSON object without Markdown fences.\n```json\n'
            + json.dumps(example, indent=2) + '\n```')


EXACT_EDGE_REFLECTOR_PROMPT = _exact_edge_prompt()


def reflection_prompt_for_version(version: int) -> str:
    if version == 1:
        return REFLECTOR_PROMPT
    if version == 2:
        return EXACT_EDGE_REFLECTOR_PROMPT
    raise ValueError(f'Unsupported Reflector version: {version}')


def reflection_schema_for_version(version: int) -> type[ReflectionResponse] | type[ExactEdgeResponse]:
    if version == 1:
        return ReflectionResponse
    if version == 2:
        return ExactEdgeResponse
    raise ValueError(f'Unsupported Reflector version: {version}')


def verify_reflection_decisions(packet: ReflectionPacket, response: ReflectionResponse | ExactEdgeResponse
                                ) -> list[VerifiedReflectionDecision]:
    if isinstance(response, ReflectionResponse):
        return verify_reflection(packet, response)
    decisions = verify_reflection(packet, ReflectionResponse(decisions=[
        ReflectionDecision.model_validate(decision.model_dump(exclude={'edge'})) for decision in response.decisions
    ]))
    for submitted, verified in zip(response.decisions, decisions, strict=True):
        if isinstance(submitted, ExactEdgeRemoval) and submitted.edge != verified.relationship:
            raise ValueError(f'Removal of {submitted.relationship_id} must echo the exact parent relationship')
    return decisions
