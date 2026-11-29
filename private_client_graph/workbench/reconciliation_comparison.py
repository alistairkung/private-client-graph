"""Compare recovered graphs, adjudicated relationships and attached Evidence."""
from collections.abc import Set

from private_client_graph.evaluation import _edge
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.research.agent_designs import PARALLEL_DISCOVERY, REASONED_RECONCILIATION

from .contracts import RelationshipOutcome
from .run_evaluation_contracts import (
    ReconciliationComparison, ReconciliationConditionComparison, ReconciliationQuotation,
    ReconciliationRelationshipCorrection, ReconciliationRelationshipEvidence,
)
from .run_inspection import RunDetail, RunObservation


def compare_reconciliation(left: RunDetail, right: RunDetail) -> ReconciliationComparison | None:
    """Project a verified parent–child comparison in parent-to-child order."""
    if _is_parent(left, right):
        parent, child = left, right
    elif _is_parent(right, left):
        parent, child = right, left
    else:
        return None

    child_observations = {row.sample_id: row for row in child.observations}
    conditions = [_compare_condition(row, child_observations[row.sample_id]) for row in parent.observations
                  if row.sample_id in child_observations]
    evidence = [item for row in conditions for item in row.correct_relationship_evidence]
    return ReconciliationComparison(parent_run_id=parent.id, child_run_id=child.id,
        recovered_graphs=sum(row.graph_recovered for row in conditions),
        corrected_incorrect_relationships=sum(len(row.corrected_incorrect_relationships) for row in conditions),
        removed_incorrect_relationships=sum(len(row.removed_incorrect_relationships) for row in conditions),
        preserved_correct_relationships=sum(len(row.preserved_correct_relationships) for row in conditions),
        lost_correct_relationships=sum(len(row.lost_correct_relationships) for row in conditions),
        preserved_evidence_attachments=sum(len(row.preserved) for row in evidence),
        lost_evidence_attachments=sum(len(row.lost) for row in evidence),
        conditions=conditions)


def _is_parent(parent: RunDetail, child: RunDetail) -> bool:
    return (parent.experiment_id == child.experiment_id
            and parent.agent_design is not None and parent.agent_design.id == PARALLEL_DISCOVERY
            and child.agent_design is not None and child.agent_design.id == REASONED_RECONCILIATION
            and child.pipeline_usage is not None and child.pipeline_usage.origin_run_id == parent.id)


def _compare_condition(parent: RunObservation, child: RunObservation) -> ReconciliationConditionComparison:
    benchmark = parent.benchmark
    adjudication = child.reconciliation
    row = ReconciliationConditionComparison(
        family=benchmark.family if benchmark else parent.case_id,
        condition=benchmark.condition if benchmark else parent.sample_id,
        reference_scope='consensus' if benchmark and benchmark.role == 'consensus' else 'qualified',
        parent_outcome=parent.status, parent_failure_detail=parent.reason,
        child_outcome=child.status,
        child_failure_detail=(adjudication.failure_detail if adjudication else None) or child.reason,
        reconciliation_status=adjudication.status if adjudication else None,
        graph_recovered=parent.status not in ('scored', 'not_attempted') and child.status == 'scored')
    if parent.status != 'scored' or child.status == 'not_attempted':
        return row

    parent_correct = _correct_relationships(parent)
    child_correct = _correct_relationships(child) if child.status == 'scored' else {}
    row.preserved_correct_relationships = sorted(parent_correct.keys() & child_correct.keys())
    row.lost_correct_relationships = sorted(parent_correct.keys() - child_correct.keys())
    row.correct_relationship_evidence = [_compare_evidence(edge, outcome, child_correct.get(edge))
                                         for edge, outcome in sorted(parent_correct.items())]

    if child.status == 'scored':
        parent_incorrect = {item.edge for item in parent.relationships if item.outcome == 'extra'}
        child_incorrect = {item.edge for item in child.relationships if item.outcome == 'extra'}
        eliminated = parent_incorrect - child_incorrect
        corrections = _corrected_relationships(child, eliminated, child_correct.keys())
        row.corrected_incorrect_relationships = [ReconciliationRelationshipCorrection(original=original, corrected=final)
                                                 for original, final in sorted(corrections.items())]
        row.removed_incorrect_relationships = sorted(eliminated - corrections.keys())
    return row


def _correct_relationships(observation: RunObservation) -> dict[SemanticEdge, RelationshipOutcome]:
    return {row.edge: row for row in observation.relationships if row.outcome in ('matched', 'provenance_failure')}


def _corrected_relationships(child: RunObservation, eliminated: set[SemanticEdge],
                             correct: Set[SemanticEdge]) -> dict[SemanticEdge, SemanticEdge]:
    reconciliation = child.reconciliation
    discovery = child.parallel_discovery
    if not reconciliation or not reconciliation.decisions or not discovery:
        return {}

    outputs = {worker.role: worker.payload for worker in discovery.workers if worker.payload is not None}
    candidates = {}
    for item in reconciliation.inputs:
        payload = outputs.get(item.role)
        if item.kind == 'candidate' and payload is not None and 0 <= item.index < len(payload.relationships):
            candidate = payload.relationships[item.index]
            candidates[item.reference] = _edge(candidate.source_name, candidate.relationship_type, candidate.target_name)

    corrections = {}
    for decision in reconciliation.decisions:
        relationship = decision.relationship
        if decision.disposition != 'correct' or relationship is None:
            continue
        final = _edge(relationship.source_name, relationship.relationship_type, relationship.target_name)
        if final in correct:
            for reference in decision.inputs:
                original = candidates.get(reference)
                if original is not None and original in eliminated:
                    corrections[original] = final
    return corrections


def _compare_evidence(edge: SemanticEdge, parent: RelationshipOutcome,
                      child: RelationshipOutcome | None) -> ReconciliationRelationshipEvidence:
    # Preserve Source attribution even when different Sources contain identical wording.
    original = {(quote.source_id, quote.text) for quote in parent.predicted}
    final = {(quote.source_id, quote.text) for quote in child.predicted} if child else set()
    return ReconciliationRelationshipEvidence(relationship=edge,
        preserved=_quotations(original & final), lost=_quotations(original - final),
        added=_quotations(final - original))


def _quotations(items: set[tuple[str, str]]) -> list[ReconciliationQuotation]:
    return [ReconciliationQuotation(source_id=source_id, text=text) for source_id, text in sorted(items)]
