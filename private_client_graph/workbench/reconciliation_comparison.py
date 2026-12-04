"""Compare recovered graphs, adjudicated relationships and attached Evidence."""
from collections.abc import Set
from typing import Literal

from private_client_graph.evaluation import _edge
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.research.agent_designs import (
    DENSE_HYBRID_RECONCILIATION, EVIDENCE_COMPLETENESS, EVIDENCE_RECOVERY, HYBRID_RECONCILIATION,
    LEXICAL_DENSE_HYBRID_RECONCILIATION, PARALLEL_DISCOVERY, PARALLEL_DISCOVERY_REFLECTOR, REASONED_RECONCILIATION,
    RETRIEVED_HYBRID_RECONCILIATION,
)

from .contracts import RelationshipOutcome
from .run_evaluation_contracts import (
    ReconciliationComparison, ReconciliationConditionComparison, ReconciliationQuotation, ReflectionUnresolvedRelationship,
    ReconciliationRelationshipCorrection, ReconciliationRelationshipEvidence,
    VerifiedAttachmentChanges,
)
from .run_inspection import RunDetail, RunObservation


def compare_reconciliation(left: RunDetail, right: RunDetail) -> ReconciliationComparison | None:
    """Orient the comparison from the verified control to the selected treatment."""
    return _compare_paired_review(left, right, review='reconciliation')


def compare_reflection(left: RunDetail, right: RunDetail) -> ReconciliationComparison | None:
    return _compare_paired_review(left, right, review='reflection')


def compare_recovery(left: RunDetail, right: RunDetail) -> ReconciliationComparison | None:
    return _compare_paired_review(left, right, review='recovery')


def compare_completeness(left: RunDetail, right: RunDetail) -> ReconciliationComparison | None:
    return _compare_paired_review(left, right, review='completeness')


def _compare_paired_review(left: RunDetail, right: RunDetail, *,
                           review: Literal['reconciliation', 'reflection', 'recovery', 'completeness']) -> ReconciliationComparison | None:
    reflection = review == 'reflection'
    origin = _paired_origin(left, right, review=review)
    baseline, child = left, right
    if origin is None:
        origin = _paired_origin(right, left, review=review)
        baseline, child = right, left
    if origin is None:
        return None

    child_observations = {row.sample_id: row for row in child.observations}
    conditions = [_compare_condition(row, child_observations[row.sample_id]) for row in baseline.observations
                  if row.sample_id in child_observations]
    evidence = [item for row in conditions for item in row.correct_relationship_evidence]
    shared = [row for row in conditions if row.parent_outcome == row.child_outcome == 'scored']
    unresolved = [item for row in conditions for item in row.unresolved_reflection_relationships or ()]
    return ReconciliationComparison(parent_run_id=origin, baseline_run_id=baseline.id, child_run_id=child.id,
        recovered_graphs=sum(row.graph_recovered for row in conditions),
        lost_graphs=sum(row.graph_lost for row in conditions),
        corrected_incorrect_relationships=sum(len({item.original for item in row.corrected_incorrect_relationships})
                                              for row in conditions),
        removed_incorrect_relationships=sum(len(row.removed_incorrect_relationships) for row in conditions),
        introduced_incorrect_relationships=sum(len(row.introduced_incorrect_relationships) for row in conditions),
        preserved_correct_relationships=sum(len(row.preserved_correct_relationships) for row in conditions),
        lost_correct_relationships=sum(len(row.lost_correct_relationships) for row in conditions),
        correct_relationships_lost_to_unavailability=sum(len(row.lost_correct_relationships)
                                                         for row in conditions if row.graph_lost),
        correct_relationships_gained_on_shared_graphs=sum(len(row.gained_correct_relationships) for row in shared),
        correct_relationships_gained_on_recovered_graphs=sum(len(row.gained_correct_relationships)
                                                            for row in conditions if row.graph_recovered),
        preserved_evidence_attachments=sum(len(row.preserved) for row in evidence),
        lost_evidence_attachments=sum(len(row.lost) for row in evidence),
        added_evidence_attachments=sum(len(row.added) for row in evidence),
        verified_attachments=_sum_attachment_changes(conditions),
        shared_graph_attachments=_sum_attachment_changes(shared),
        pruned_correct_relationships=(sum(len(row.pruned_correct_relationships or ()) for row in shared)
                                      if reflection else None),
        unresolved_correct=sum(item.benchmark_outcome == 'correct' for item in unresolved) if reflection else None,
        unresolved_incorrect=sum(item.benchmark_outcome == 'incorrect' for item in unresolved) if reflection else None,
        conditions=conditions)


def _paired_origin(baseline: RunDetail, child: RunDetail, *,
                   review: Literal['reconciliation', 'reflection', 'recovery', 'completeness']) -> str | None:
    if (baseline.experiment_id != child.experiment_id or baseline.agent_design is None
            or child.agent_design is None):
        return None
    if child.hybrid_research is not None:
        expected_review = {'hybrid-pruning': 'reflection', 'hybrid-evidence-completeness': 'completeness'}
        if (baseline.agent_design.id == HYBRID_RECONCILIATION
                and baseline.id == child.hybrid_research.parent_run_id
                and expected_review.get(child.agent_design.id) == review):
            return baseline.id
        return None
    if child.pipeline_usage is None:
        return None
    origin = child.pipeline_usage.origin_run_id
    if review in ('recovery', 'completeness'):
        design = EVIDENCE_RECOVERY if review == 'recovery' else EVIDENCE_COMPLETENESS
        if (baseline.agent_design.id == PARALLEL_DISCOVERY_REFLECTOR and baseline.agent_design.version == 2
                and child.agent_design.id == design and baseline.id == origin):
            return origin
        return None
    if review == 'reflection':
        if (baseline.agent_design.id == PARALLEL_DISCOVERY and baseline.id == origin
                and child.agent_design.id == PARALLEL_DISCOVERY_REFLECTOR):
            return origin
        return None
    if (baseline.agent_design.id == PARALLEL_DISCOVERY and baseline.id == origin
            and child.agent_design.id in (REASONED_RECONCILIATION, HYBRID_RECONCILIATION, RETRIEVED_HYBRID_RECONCILIATION)):
        return origin
    if (origin and baseline.agent_design.id == REASONED_RECONCILIATION and child.agent_design.id == HYBRID_RECONCILIATION
            and baseline.pipeline_usage is not None and baseline.pipeline_usage.origin_run_id == origin):
        return origin
    retrieval_controls = {
        RETRIEVED_HYBRID_RECONCILIATION: (HYBRID_RECONCILIATION,),
        DENSE_HYBRID_RECONCILIATION: (HYBRID_RECONCILIATION, RETRIEVED_HYBRID_RECONCILIATION),
        LEXICAL_DENSE_HYBRID_RECONCILIATION: (HYBRID_RECONCILIATION, RETRIEVED_HYBRID_RECONCILIATION,
                                             DENSE_HYBRID_RECONCILIATION),
    }
    if (origin and baseline.pipeline_usage is not None and baseline.pipeline_usage.origin_run_id == origin
            and baseline.agent_design.id in retrieval_controls.get(child.agent_design.id, ())):
        return origin
    return None


def _compare_condition(parent: RunObservation, child: RunObservation) -> ReconciliationConditionComparison:
    benchmark = parent.benchmark
    completeness = child.result.completeness if child.result else None
    adjudication = completeness or child.recovery or child.reflection or child.reconciliation
    row = ReconciliationConditionComparison(
        family=benchmark.family if benchmark else parent.case_id,
        condition=benchmark.condition if benchmark else parent.sample_id,
        reference_scope='consensus' if benchmark and benchmark.role == 'consensus' else 'qualified',
        parent_outcome=parent.status, parent_failure_detail=parent.reason,
        child_outcome=child.status,
        child_failure_detail=(adjudication.failure_detail if adjudication else None) or child.reason,
        reconciliation_status=adjudication.status if adjudication else None,
        graph_recovered=parent.status not in ('scored', 'not_attempted') and child.status == 'scored',
        graph_lost=parent.status == 'scored' and child.status not in ('scored', 'not_attempted'))
    if 'not_attempted' in (parent.status, child.status):
        return row

    row.verified_attachments = _attachment_changes(parent, child)
    if completeness is not None and row.reference_scope == 'qualified':
        previous, final = _complete_proofs(parent), _complete_proofs(child)
        row.newly_completed_proofs = sorted(final - previous)
        row.regressed_proofs = sorted(previous - final)
    parent_correct = _correct_relationships(parent) if parent.status == 'scored' else {}
    child_correct = _correct_relationships(child) if child.status == 'scored' else {}
    row.preserved_correct_relationships = sorted(parent_correct.keys() & child_correct.keys())
    row.gained_correct_relationships = sorted(child_correct.keys() - parent_correct.keys())
    row.lost_correct_relationships = sorted(parent_correct.keys() - child_correct.keys())
    row.correct_relationship_evidence = [_compare_evidence(edge, parent_correct.get(edge), child_correct.get(edge))
                                         for edge in sorted(parent_correct.keys() | child_correct.keys())]

    if parent.status == child.status == 'scored':
        if child.reflection is not None:
            _add_reflection_decisions(row, child, parent_correct.keys())
        parent_incorrect = {item.edge for item in parent.relationships if item.outcome == 'extra'}
        child_incorrect = {item.edge for item in child.relationships if item.outcome == 'extra'}
        eliminated = parent_incorrect - child_incorrect
        if child.reflection is None:
            corrections = _corrected_relationships(child, eliminated, child_correct.keys())
            row.corrected_incorrect_relationships = [
                ReconciliationRelationshipCorrection(original=original, corrected=final)
                for original, final in sorted(corrections)]
            row.removed_incorrect_relationships = sorted(eliminated - {original for original, _ in corrections})
        elif row.reference_scope == 'qualified':
            row.removed_incorrect_relationships = sorted(eliminated & _reviewed_edges(child, 'remove'))
        row.introduced_incorrect_relationships = sorted(child_incorrect - parent_incorrect)
    return row


def _add_reflection_decisions(row: ReconciliationConditionComparison, child: RunObservation,
                              parent_correct: Set[SemanticEdge]) -> None:
    qualified = row.reference_scope == 'qualified'
    row.unresolved_reflection_relationships = [
        ReflectionUnresolvedRelationship(relationship=edge, benchmark_outcome=(
            ('correct' if edge in parent_correct else 'incorrect') if qualified else 'not_qualified'))
        for edge in sorted(_reviewed_edges(child, 'unresolved'))
    ]
    if qualified:
        row.pruned_correct_relationships = sorted(
            set(row.lost_correct_relationships) & _reviewed_edges(child, 'remove'))


def _reviewed_edges(child: RunObservation, status: str) -> set[SemanticEdge]:
    audit = child.reflection
    if audit is None or audit.status != 'completed' or audit.decisions is None:
        return set()
    return {_edge(decision.relationship.source_name, decision.relationship.relationship_type,
                  decision.relationship.target_name) for decision in audit.decisions if decision.status == status}


def _correct_relationships(observation: RunObservation) -> dict[SemanticEdge, RelationshipOutcome]:
    return {row.edge: row for row in observation.relationships if row.outcome in ('matched', 'provenance_failure')}


def _complete_proofs(observation: RunObservation) -> set[SemanticEdge]:
    if observation.benchmark is None:
        return set()
    return {proof.edge for proof in observation.benchmark.proof_targets if proof.status == 'complete'}


def _published_attachments(observation: RunObservation) -> set[tuple[SemanticEdge, str, str]]:
    if observation.status != 'scored':
        return set()
    return {(item.edge, quote.source_id, quote.text)
            for item in observation.relationships for quote in item.predicted}


def _attachment_changes(before: RunObservation, after: RunObservation) -> VerifiedAttachmentChanges:
    original, final = _published_attachments(before), _published_attachments(after)
    added = final - original
    omitted = original - final
    omitted_quotes = {(source_id, text) for _, source_id, text in omitted}
    return VerifiedAttachmentChanges(preserved=len(original & final), added=len(added), omitted=len(omitted),
        reassigned=sum((source_id, text) in omitted_quotes for _, source_id, text in added))


def _sum_attachment_changes(rows: list[ReconciliationConditionComparison]) -> VerifiedAttachmentChanges:
    changes = [row.verified_attachments for row in rows]
    return VerifiedAttachmentChanges(preserved=sum(item.preserved for item in changes),
        added=sum(item.added for item in changes), omitted=sum(item.omitted for item in changes),
        reassigned=sum(item.reassigned for item in changes))


def _corrected_relationships(child: RunObservation, eliminated: set[SemanticEdge],
                             correct: Set[SemanticEdge]) -> set[tuple[SemanticEdge, SemanticEdge]]:
    reconciliation = child.reconciliation
    discovery = child.parallel_discovery
    if reconciliation is None:
        return set()
    if reconciliation.deterministic_processing is not None:
        return {(item.original, item.final) for item in reconciliation.deterministic_processing.corrections
                if item.original in eliminated and item.final in correct}
    if not reconciliation.decisions or not discovery:
        return set()

    outputs = {worker.role: worker.payload for worker in discovery.workers if worker.payload is not None}
    candidates = {}
    for item in reconciliation.inputs:
        payload = outputs.get(item.role)
        if item.kind == 'candidate' and payload is not None and 0 <= item.index < len(payload.relationships):
            candidate = payload.relationships[item.index]
            candidates[item.reference] = _edge(candidate.source_name, candidate.relationship_type, candidate.target_name)

    corrections = set()
    for decision in reconciliation.decisions:
        relationship = decision.relationship
        if decision.disposition != 'correct' or relationship is None:
            continue
        final = _edge(relationship.source_name, relationship.relationship_type, relationship.target_name)
        if final in correct:
            for reference in decision.inputs:
                original = candidates.get(reference)
                if original is not None and original in eliminated:
                    corrections.add((original, final))
    return corrections


def _compare_evidence(edge: SemanticEdge, parent: RelationshipOutcome | None,
                      child: RelationshipOutcome | None) -> ReconciliationRelationshipEvidence:
    # Preserve Source attribution even when different Sources contain identical wording.
    original = {(quote.source_id, quote.text) for quote in parent.predicted} if parent else set()
    final = {(quote.source_id, quote.text) for quote in child.predicted} if child else set()
    return ReconciliationRelationshipEvidence(relationship=edge,
        preserved=_quotations(original & final), lost=_quotations(original - final),
        added=_quotations(final - original))


def _quotations(items: set[tuple[str, str]]) -> list[ReconciliationQuotation]:
    return [ReconciliationQuotation(source_id=source_id, text=text) for source_id, text in sorted(items)]
