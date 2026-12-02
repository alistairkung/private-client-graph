"""Benchmark-side verification and projection of an Exact-Edge recovery origin."""

import re
from pathlib import Path
from typing import TYPE_CHECKING

from benchmark_v3.evaluation_protocol import UnavailablePrediction
from private_client_graph.extraction.evidence_recovery import (
    CURRENT_RECOVERY_PLANNING_VERSION, RecoveryFlag, RecoveryPlanningVersion, RecoveryQuotation,
)
from private_client_graph.extraction.final_supported_relationships import relationship_key
from private_client_graph.extraction.reflector import VerifiedReflectionDecision
from private_client_graph.models.canonical_state import CanonicalState

from .agent_designs import CURRENT_RECOVERY_DESIGN_VERSION, recovery_stage_versions
from .artifacts import Bundle, checksum
from .benchmark_v4_discovery_origin import ReflectionOrigin
from .live_accounting import plan_digest, retained_run_attempts
from .provider import ModelSettings
from .recovery_inputs import (
    RecoveryCondition, RecoveryConditionCommitment, RecoveryFlagCommitment, RecoveryOrigin, RetainedRecoveryLineage,
    ordered_source_digest, planning_request, request_digest,
)
from .retained_inputs import value_digest
from .run_plan import RunPlan

if TYPE_CHECKING:
    from .benchmark_v4 import BenchmarkWorkload


def load_recovery_origin(root: Path, experiment_id: str, run_id: str, workload: 'BenchmarkWorkload', *,
                         design_version: int = CURRENT_RECOVERY_DESIGN_VERSION) -> RecoveryOrigin:
    from .benchmark_v4_run import evaluate_retained_run, graph_stage_complete

    if not re.fullmatch(r'[a-f0-9]{32}', run_id):
        raise ValueError('Invalid retained Reflector Run identity')
    path = root / run_id
    if path.is_symlink() or any(item.is_symlink() for item in path.rglob('*')):
        raise ValueError('Retained Reflector Run cannot contain symlinks')
    bundle = Bundle.open(path)
    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or not plan.is_reflection or plan.benchmark_design().label.version != 2
            or plan.experiment_id != experiment_id or plan.run_id != run_id or plan.execution_mode != 'live'
            or not graph_stage_complete(bundle)):
        raise ValueError('Recovery requires a published Exact-Edge Reflector Run in this Experiment')
    attempts, reasons = retained_run_attempts(bundle)
    if reasons:
        raise ValueError('Reflector origin is missing authoritative receipts')
    verified = evaluate_retained_run(bundle, workload, attempts=attempts)
    if (not isinstance(verified.origin, ReflectionOrigin) or verified.evaluation.summary.state != 'complete'
            or len(verified.results) != len(plan.planned_slots)):
        raise ValueError('Recovery requires verified, complete Reflector graph outcomes')

    planning_version, reassessment_version = recovery_stage_versions(design_version)
    commitments, conditions = {}, {}
    by_attempt = {attempt['attempt_id']: attempt for attempt in attempts}
    for item, template, slot in zip(workload.roster.inputs, plan.inputs, plan.planned_slots, strict=True):
        result = verified.results[item.id]
        reflection = result.reflection
        assert reflection is not None and template.sources is not None
        sources = [source.model_copy(deep=True) for source in template.sources]
        prediction = verified.predictions[item.id]
        discovery = verified.origin.lineage.conditions[template.sample_id]
        inherited_status = prediction.outcome if isinstance(prediction, UnavailablePrediction) else None
        state = result.state
        if state is not None and (state.sources != sources or reflection.status != 'completed'):
            raise ValueError('Published Reflector state differs from the frozen Sources or decisions')
        flags, flag_commitments = _flags(run_id, slot.sample_id, state, reflection.decisions or [], plan.settings,
                                       planning_version=planning_version)
        candidates = result.sourced_extraction if state is not None else None
        attempt = by_attempt.get(slot.reflection_attempt_id) if slot.reflection_attempt_id else None
        commitment = RecoveryConditionCommitment(
            source_digest=ordered_source_digest(sources),
            source_hashes={source.id: checksum(source.text.encode()) for source in sources},
            state_digest=value_digest(state.model_dump(mode='json')) if state is not None else None,
            candidates_digest=value_digest(candidates.model_dump(mode='json')) if candidates is not None else None,
            reflection_request_digest=discovery.request_digest,
            reflection_receipt_digest=value_digest(attempt) if attempt is not None else None,
            reflection_decisions_digest=(value_digest([row.model_dump(mode='json') for row in reflection.decisions])
                                         if reflection.decisions is not None else None),
            inherited_status=inherited_status, flags=flag_commitments,
        )
        commitments[template.sample_id] = commitment
        conditions[slot.sample_id] = RecoveryCondition(commitment, sources, state, candidates, flags, result.error_type,
                                                       planning_version=planning_version,
                                                       reassessment_version=reassessment_version)
    lineage = RetainedRecoveryLineage(
        experiment_id=experiment_id, run_id=run_id, plan_digest=plan_digest(bundle),
        discovery_run_id=verified.origin.lineage.run_id,
        discovery_lineage_digest=value_digest(verified.origin.lineage.model_dump(mode='json')), conditions=commitments,
    )
    return RecoveryOrigin(lineage, conditions)


def verify_recovery_origin(bundle: Bundle, workload: 'BenchmarkWorkload') -> RecoveryOrigin:
    assert isinstance(bundle.plan, RunPlan) and bundle.plan.retained_recovery_lineage is not None
    frozen = bundle.plan.retained_recovery_lineage
    origin = load_recovery_origin(bundle.path.parent, frozen.experiment_id, frozen.run_id, workload,
                                  design_version=bundle.plan.benchmark_design().label.version)
    if origin.lineage != frozen:
        raise ValueError('Retained Reflector and Source lineage differs from the authorized recovery origin')
    return origin


def _flags(run_id: str, sample_id: str, state: CanonicalState | None, decisions: list[VerifiedReflectionDecision],
           settings: ModelSettings, *,
           planning_version: RecoveryPlanningVersion = CURRENT_RECOVERY_PLANNING_VERSION
           ) -> tuple[tuple[RecoveryFlag, ...], tuple[RecoveryFlagCommitment, ...]]:
    if state is None:
        return (), ()
    entities = {entity.id: entity.name for entity in state.entities}
    evidence = {item.id: item for item in state.evidence}
    relationships = {relationship_key(entities[row.source], row.type, entities[row.target]): row
                     for row in state.relationships}
    flags, commitments = [], []
    for row in sorted(decisions, key=lambda item: int(item.relationship_id.removeprefix('r'))):
        if row.status != 'unresolved':
            continue
        relationship = row.relationship
        key = relationship_key(relationship.source_name, relationship.relationship_type, relationship.target_name)
        edge = relationships.get(key)
        if edge is None:
            raise ValueError('Verified unresolved flag does not identify a published relationship')
        flag = RecoveryFlag(
            flag_id=value_digest([run_id, sample_id, row.relationship_id, key]), relationship=relationship,
            rationale=row.rationale,
            citations=[RecoveryQuotation(source_id=item.source_id, quotation=item.quotation) for item in row.citations],
            existing_evidence=[RecoveryQuotation(source_id=evidence[identity].source_id,
                                                 quotation=evidence[identity].supporting_text)
                               for identity in edge.evidence_ids],
        )
        flags.append(flag)
        commitments.append(RecoveryFlagCommitment(
            flag_id=flag.flag_id, relationship_id=row.relationship_id,
            planning_attempt_id=f'{sample_id}-{row.relationship_id}-recovery-planning',
            reassessment_attempt_id=f'{sample_id}-{row.relationship_id}-recovery-reassessment',
            planning_request_sha256=request_digest(planning_request(flag, settings, version=planning_version)),
        ))
    return tuple(flags), tuple(commitments)
