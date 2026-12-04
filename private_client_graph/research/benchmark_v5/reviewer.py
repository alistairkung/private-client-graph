"""Benchmark v5 reviewer observations and their deterministic vote projection."""
from collections.abc import Iterable
from typing import Literal

from benchmark_v3.exploratory_consensus import Contract, Opinion, Review, Route, Text

from private_client_graph.graph import ENDPOINT_TYPES
from private_client_graph.models.evaluation_result import SemanticEdge


ReviewerContractVersion = Literal['pcg-v5-reviewer-v1']
REVIEWER_CONTRACT: ReviewerContractVersion = 'pcg-v5-reviewer-v1'
Rejection = Literal['source_id_endpoint', 'inconsistent_entity_type', 'conflicting_position', 'conflicting_timing']


class ReviewerResponse(Contract):
    relationships: list[Opinion]
    unresolved: list[Text]
    contradictions: list[Text]


class ReviewerContractError(ValueError):
    def __init__(self, code: Rejection, reason: str, *, edge: SemanticEdge | None = None):
        super().__init__(reason)
        self.code = code
        self.edge = edge


def canonicalize_review(response: ReviewerResponse, *, source_ids: Iterable[str]) -> Review:
    """Project compatible observations to one vote per exact canonical proposition."""
    source_labels = {identity.casefold() for identity in source_ids}
    entity_types: dict[str, str] = {}
    grouped: dict[SemanticEdge, list[Opinion]] = {}
    for opinion in response.relationships:
        edge = opinion.edge
        for label, kind in zip((edge[0], edge[2]), ENDPOINT_TYPES[edge[1]], strict=True):
            if label.casefold() in source_labels:
                raise ReviewerContractError('source_id_endpoint', f'Relationship endpoint {label!r} is a frozen Source ID', edge=edge)
            if entity_types.setdefault(label, kind) != kind:
                raise ReviewerContractError('inconsistent_entity_type',
                                            f'Reviewer assigned incompatible entity types to {label!r}')
        grouped.setdefault(edge, []).append(opinion)
    return Review(relationships=[_one_opinion(edge, items) for edge, items in grouped.items()],
                  unresolved=response.unresolved, contradictions=response.contradictions)


def _one_opinion(edge: SemanticEdge, observations: list[Opinion]) -> Opinion:
    first = observations[0]
    if any(item.position != first.position for item in observations):
        raise ReviewerContractError('conflicting_position', f'Reviewer gave conflicting positions on {edge}', edge=edge)
    if any(item.timing != first.timing for item in observations):
        raise ReviewerContractError('conflicting_timing', f'Reviewer gave different timing assertions on {edge}', edge=edge)
    confidence_order = ('low', 'medium', 'high')
    return first.model_copy(update={
        'source': edge[0], 'target': edge[2],
        'confidence': min((item.confidence for item in observations), key=confidence_order.index),
        'reason': '\n'.join(dict.fromkeys(item.reason for item in observations)),
        'routes': _distinct_routes(observations),
    })


def _distinct_routes(observations: list[Opinion]) -> list[Route]:
    routes: dict[tuple[bool, tuple[tuple[str, str], ...]], Route] = {}
    for opinion in observations:
        for route in opinion.routes:
            citations = tuple(sorted((member.source_id, member.quote) for member in route.members))
            routes.setdefault((route.complete, citations), route)
    return list(routes.values())
