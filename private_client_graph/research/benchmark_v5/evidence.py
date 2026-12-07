"""Project verified v5 graph outcomes into the canonical Evidence evaluator."""
from collections import Counter
from pathlib import Path
from typing import Any

from benchmark_v3.evaluation_protocol import GraphCounts, Outcome
from benchmark_v3.replay_evidence import EvidencePair
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.research.artifacts import Bundle, checksum
from private_client_graph.research.benchmark_v4_scoring import DeliveredGraphMetrics
from private_client_graph.research.evidence_quality import (
    EvidenceQuality, JointCoverage, ProofRate, match_proof_alternatives,
)
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.semantic_evidence.assessment import open_plan
from private_client_graph.research.semantic_evidence.inputs import (
    AssessmentInputs, Item, SnapshotPopulation, build_assessment_item,
)
from private_client_graph.research.semantic_evidence.reporting import report, snapshot_exact_report

from .contracts import Admission
from .fixed_development import FixedDevelopmentCase
from .snapshot import Snapshot


def assessment_items(case: Admission | FixedDevelopmentCase, attachments: dict[SemanticEdge, set[EvidencePair]],
                     *, has_graph: bool) -> list[Item]:
    items = []
    for target in case.reference.proofs:
        alternatives = [[(member.source_id, member.quote) for member in route.members]
                        for route in target.alternatives]
        credited = attachments.get(target.edge)
        proof = match_proof_alternatives(target.edge, alternatives, credited,
                                         joint_only=target.multi_source == 'qualified')
        items.append(build_assessment_item(case.setting, case.case_id, credited, case.reference.sources, proof,
                    has_graph=has_graph, include_commitments=True, multi_source_qualification=target.multi_source))
    return items


def assessment_inputs(bundle: Bundle, snapshot: Snapshot, cases: list[dict[str, Any]],
                      items: list[Item]) -> AssessmentInputs:
    assert isinstance(bundle.plan, RunPlan)
    counts = GraphCounts(tp=sum(row['tp'] for row in cases), fp=sum(len(row['fp']) for row in cases),
                        fn=sum(len(row['fn']) for row in cases))
    outcomes = Counter(_outcome(row['outcome']) for row in cases)
    scored = outcomes['scored']
    graph = DeliveredGraphMetrics(inputs=len(cases), valid_graphs=scored, without_graph=len(cases) - scored,
        exact_graphs=sum(row['outcome'] == 'scored' and not (row['fp'] or row['fn']) for row in cases),
        counts=counts, precision=_rate(counts.tp, counts.tp + counts.fp) or 0,
        recall=_rate(counts.tp, counts.tp + counts.fn) or 0, f1=counts.f1, outcomes=dict(outcomes))
    joint = [item for item in items if item.baseline.joint_only]
    complete = sum(item.baseline.exact_outcome == 'complete' for item in items)
    joint_complete = sum(item.baseline.exact_outcome == 'complete' for item in joint)
    joint_coverage = sum(item.baseline.best_exact_pair_coverage for item in joint)
    live_graph = bundle.plan.execution_mode == 'live' and bundle.plan.protected_rsi_graph is None
    quality = EvidenceQuality(state='complete', scope_sha256=snapshot.digest,
        scoring_sha256=value_digest(snapshot.scoring), qualified_reference_sha256=value_digest(snapshot.roster),
        observation_origin='live' if live_graph else 'offline_fixture',
        planned_inputs=len(cases), observed_inputs=len(cases) - outcomes['not_attempted'],
        qualified_inputs=len(cases), observed_qualified_inputs=len(cases) - outcomes['not_attempted'],
        expected_relationships=snapshot.weight.denominator, observed_proof_targets=len(items),
        observed_joint_targets=len(joint), combined_graph=graph, qualified_graph=graph,
        complete_proof=ProofRate(complete=complete, targets=len(items), rate=_rate(complete, len(items))),
        joint_only_complete_proof=ProofRate(complete=joint_complete, targets=len(joint),
                                           rate=_rate(joint_complete, len(joint))),
        joint_only_coverage=JointCoverage(targets=len(joint),
                                          mean=joint_coverage / len(joint) if joint else None))
    return AssessmentInputs(extractor_run=bundle.path.name,
        extractor_manifest_sha256=checksum((bundle.path / 'manifest.json').read_bytes()),
        evidence_quality=quality, targets=tuple(items), population=SnapshotPopulation(
            scoring_contract=snapshot.scoring, formal_targets=snapshot.weight.numerator,
            multi_source_targets=len(joint), expected_relationships=snapshot.weight.denominator))


def assessment_directory(root: Path, identity: str) -> Path:
    return root / 'v5-evidence' / identity


def assessment_report(directory: Path, inputs: AssessmentInputs) -> dict[str, Any]:
    if not directory.exists():
        return snapshot_exact_report(inputs)
    plan, _, _ = open_plan(directory)
    if plan.inputs != inputs:
        raise ValueError('Retained assessment inputs differ from verified v5 graphs and reference')
    return report(directory)


def _rate(count: int, total: int) -> float | None:
    return count / total if total else None


def _outcome(status: str) -> Outcome:
    if status == 'scored':
        return 'scored'
    if status == 'unattempted':
        return 'not_attempted'
    if status in ('provider_error', 'provider_failure'):
        return 'provider_failure'
    if status in ('parse_error', 'parse_failure'):
        return 'parse_failure'
    if status == 'uncertain':
        return 'uncertain'
    if status == 'execution_failure':
        return 'execution_failure'
    return 'validation_failure'
