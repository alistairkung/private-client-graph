from private_client_graph.extraction.parallel_discovery import WorkerOutput
from private_client_graph.extraction.reasoned_reconciliation import ReconciledRelationship, ReconciliationDecision
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.models.sourced_extraction import SourcedRelationshipCandidate
from private_client_graph.research.agent_designs import get_agent_design
from private_client_graph.research.benchmark_v4_scoring import BenchmarkV4Summary, ConsensusEvidenceDiagnostics
from private_client_graph.research.benchmark_v4_operations import BenchmarkStageUsage, BenchmarkV4Operations
from private_client_graph.research.provider import TokenUsage
from private_client_graph.workbench.benchmark_v4_comparison import compare_benchmark_v4_runs
from private_client_graph.workbench.contracts import EvidenceQuote, RelationshipOutcome
from private_client_graph.workbench.execution_contracts import FrozenPlan, Preview, Proposal
from private_client_graph.workbench.parallel_discovery_inspection import (
    ParallelDiscoveryInspection, ParallelWorkerInspection,
)
from private_client_graph.workbench.reconciliation_inspection import ReconciliationInputInspection, ReconciliationInspection
from private_client_graph.workbench.run_evaluation_contracts import RunAggregate, RunCost, RunEvaluation
from private_client_graph.workbench.run_inspection import RunDetail, RunObservation


REVERSED: SemanticEdge = ('Orla', 'parent_of', 'Tobin')
CORRECTED: SemanticEdge = ('Tobin', 'parent_of', 'Orla')
UNSUPPORTED: SemanticEdge = ('Niall', 'parent_of', 'Leona')
PRESERVED: SemanticEdge = ('Orla', 'parent_of', 'Leona')
LOST: SemanticEdge = ('Mira', 'parent_of', 'Niall')
QUOTE = 'I am the parent.'


def test_paired_report_distinguishes_recovery_corrections_and_evidence_loss():
    parent_rows = [
        _row('construction', 'validation_failure', reason='Conflicting endpoint types'),
        _row('valid', 'scored', [
            _relationship(REVERSED, 'extra'),
            _relationship(CORRECTED, 'missing'),
            _relationship(UNSUPPORTED, 'extra'),
            _relationship(PRESERVED, 'matched', 'kept', 'lost'),
            _relationship(LOST, 'provenance_failure', 'original'),
        ]),
        _row('child-failure', 'scored', [
            _relationship(PRESERVED, 'matched', 'original'),
            _relationship(UNSUPPORTED, 'extra'),
        ]),
        _row('pending', 'scored', [_relationship(PRESERVED, 'matched', 'original')]),
        _row('worker-failure', 'parse_failure'),
    ]
    adjudication = ReconciliationInspection(
        status='completed', evidence=[],
        inputs=[ReconciliationInputInspection(reference='g-c1', role='graph_worker', kind='candidate', index=0)],
        decisions=[ReconciliationDecision(disposition='correct', inputs=['g-c1'],
            relationship=ReconciledRelationship(source_name='Tobin', relationship_type='parent_of', target_name='Orla'),
            attachments=['q1'], rationale='The recovered quotation identifies Tobin as the parent.')],
    )
    worker = ParallelWorkerInspection(
        role='graph_worker', attempt_id='attempt', status='completed', failure_detail=None,
        payload=WorkerOutput(relationships=[SourcedRelationshipCandidate(
            source_name='Orla', relationship_type='parent_of', target_name='Tobin',
            source_id='quote', supporting_text=QUOTE,
        )], findings=[]),
    )
    child_rows = [
        _row('construction', 'scored', [_relationship(CORRECTED, 'matched', 'original')]),
        _row('valid', 'scored', [
            _relationship(CORRECTED, 'matched', 'original'),
            _relationship(PRESERVED, 'matched', 'kept', 'new'),
            _relationship(LOST, 'missing'),
        ]).model_copy(update={
            'reconciliation': adjudication,
            'parallel_discovery': ParallelDiscoveryInspection(workers=[worker], merge=None, pair_seconds=None),
        }),
        _row('child-failure', 'parse_failure'),
        _row('pending', 'not_attempted'),
        _row('worker-failure', 'parse_failure'),
    ]
    parent = _run('parent', 'parallel-discovery', parent_rows)
    child = _run('child', 'reasoned-reconciliation', child_rows, origin='parent')

    result = compare_benchmark_v4_runs(parent, child)
    assert result.benchmark_v4 is not None
    report = result.benchmark_v4.reconciliation
    assert report is not None
    assert (report.parent_run_id, report.child_run_id) == ('parent', 'child')
    assert report.recovered_graphs == 1
    assert report.corrected_incorrect_relationships == report.removed_incorrect_relationships == 1
    assert report.preserved_correct_relationships == 1
    assert report.lost_correct_relationships == 2
    assert report.preserved_evidence_attachments == 1
    assert report.lost_evidence_attachments == 3

    recovered, valid, failed, pending, worker_failure = report.conditions
    assert recovered.graph_recovered
    assert (recovered.parent_outcome, recovered.parent_failure_detail) == (
        'validation_failure', 'Conflicting endpoint types')
    assert [(item.original, item.corrected) for item in valid.corrected_incorrect_relationships] == [
        (REVERSED, CORRECTED)]
    assert valid.removed_incorrect_relationships == [UNSUPPORTED]
    assert valid.preserved_correct_relationships == [PRESERVED]
    assert valid.lost_correct_relationships == [LOST]
    evidence = {item.relationship: item for item in valid.correct_relationship_evidence}
    kept, lost = evidence[PRESERVED], evidence[LOST]
    assert [(item.source_id, item.text) for item in kept.preserved] == [('kept', QUOTE)]
    assert [item.source_id for item in kept.lost] == ['lost']
    assert [item.source_id for item in kept.added] == ['new']
    assert [item.source_id for item in lost.lost] == ['original']
    assert failed.lost_correct_relationships == [PRESERVED]
    assert failed.removed_incorrect_relationships == []
    assert pending.lost_correct_relationships == []
    assert not worker_failure.graph_recovered
    reversed_result = compare_benchmark_v4_runs(child, parent)
    assert reversed_result.benchmark_v4 is not None
    assert reversed_result.benchmark_v4.reconciliation == report


def test_paired_report_requires_the_verified_parallel_parent_and_matching_scope():
    parent = _run('parent', 'parallel-discovery', [])
    unrelated = _run('child', 'reasoned-reconciliation', [], origin='other')
    comparison = compare_benchmark_v4_runs(parent, unrelated)
    assert comparison.benchmark_v4 is not None
    assert comparison.benchmark_v4.reconciliation is None

    child = _run('child', 'reasoned-reconciliation', [], origin='parent')
    assert child.benchmark_v4 is not None
    child.benchmark_v4.scoring_sha256 = 'different'
    assert compare_benchmark_v4_runs(parent, child).benchmark_v4 is None


def test_hybrid_compares_to_both_baselines_and_keeps_unavailability_separate():
    parent_rows = [
        _row('recovered', 'validation_failure'),
        _row('shared', 'scored', [_relationship(REVERSED, 'extra', 'moved'), _relationship(PRESERVED, 'matched', 'kept')]),
        _row('lost', 'scored', [_relationship(LOST, 'matched', 'original'), _relationship(REVERSED, 'extra')]),
    ]
    hybrid_rows = [
        _row('recovered', 'scored', [_relationship(CORRECTED, 'matched', 'recovered')]),
        _row('shared', 'scored', [_relationship(CORRECTED, 'matched', 'moved'), _relationship(UNSUPPORTED, 'extra', 'kept'),
                                  _relationship(PRESERVED, 'matched', 'kept', 'new')]).model_copy(update={
            'reconciliation': ReconciliationInspection.model_validate({'status': 'completed', 'evidence': [], 'inputs': [],
                'deterministic_processing': {'status': 'constructed', 'corrections': [
                    {'anchor': 'g-f1', 'original': REVERSED, 'final': CORRECTED}]}}),
        }),
        _row('lost', 'parse_failure'),
    ]
    hybrid = _run('hybrid', 'hybrid-reconciliation', hybrid_rows, origin='parent')
    parent = _run('parent', 'parallel-discovery', parent_rows)
    reasoned = _run('reasoned', 'reasoned-reconciliation', parent_rows, origin='parent')
    for control in (parent, reasoned):
        comparison = compare_benchmark_v4_runs(hybrid, control)
        assert comparison.matched_inputs == 3
        assert comparison.benchmark_v4.shared_extraction_run_id == 'parent'
        report = comparison.benchmark_v4.reconciliation
        assert (report.parent_run_id, report.baseline_run_id, report.child_run_id) == ('parent', control.id, 'hybrid')
        assert report.recovered_graphs == report.lost_graphs == 1
        assert report.corrected_incorrect_relationships == report.introduced_incorrect_relationships == 1
        assert report.removed_incorrect_relationships == 0
        assert report.lost_correct_relationships == report.correct_relationships_lost_to_unavailability == 1
        assert report.correct_relationships_gained_on_shared_graphs == report.correct_relationships_gained_on_recovered_graphs == 1
        assert report.added_evidence_attachments == 3
        assert report.verified_attachments.model_dump() == {'preserved': 1, 'added': 4, 'omitted': 2, 'reassigned': 1}
        assert report.shared_graph_attachments.model_dump() == {'preserved': 1, 'added': 3, 'omitted': 1, 'reassigned': 1}
    unrelated = _run('other', 'reasoned-reconciliation', parent_rows, origin='different-parent')
    assert compare_benchmark_v4_runs(hybrid, unrelated).benchmark_v4.reconciliation is None


def test_one_worker_anchor_can_correct_multiple_final_relationships_without_counting_the_fp_twice():
    other: SemanticEdge = ('Tobin', 'parent_of', 'Leona')
    baseline = _run('parent', 'parallel-discovery', [_row('shared', 'scored', [_relationship(REVERSED, 'extra')])])
    adjudication = ReconciliationInspection.model_validate({'status': 'completed', 'evidence': [], 'inputs': [],
        'deterministic_processing': {'status': 'constructed', 'corrections': [
            {'anchor': 'g-f1', 'original': REVERSED, 'final': edge} for edge in (CORRECTED, other)]}})
    final = _row('shared', 'scored', [_relationship(edge, 'matched', 'ref') for edge in (CORRECTED, other)])
    hybrid = _run('hybrid', 'hybrid-reconciliation', [final.model_copy(update={'reconciliation': adjudication})],
                  origin='parent')
    comparison = compare_benchmark_v4_runs(baseline, hybrid).benchmark_v4.reconciliation
    assert comparison.corrected_incorrect_relationships == 1
    assert {(item.original, item.corrected) for item in comparison.conditions[0].corrected_incorrect_relationships} == {
        (REVERSED, CORRECTED), (REVERSED, other),
    }


def _relationship(edge: SemanticEdge, outcome: str, *source_ids: str) -> RelationshipOutcome:
    return RelationshipOutcome.model_validate(dict(
        id=repr(edge), edge=edge, outcome=outcome, expected=[],
        predicted=[EvidenceQuote(id=source, source_id=source, text=QUOTE, occurrences=[])
                   for source in source_ids],
    ))


def _row(sample: str, status: str, relationships: list[RelationshipOutcome] | None = None, *,
         reason: str | None = None) -> RunObservation:
    return RunObservation(id=sample, sample_id=sample, case_id='example', configuration='test',
                          repetition=0, status=status, reason=reason, relationships=relationships or [])


def _run(identity: str, design: str, rows: list[RunObservation], origin: str | None = None) -> RunDetail:
    plan = FrozenPlan(id=identity, digest='plan', task_id='task', created_at='2026-11-29',
        preview=Preview(proposal=Proposal(input_ids=['example']), inputs=[],
            extraction_call_maximum=0, resolution_call_maximum=0, matrix_call_maximum=0,
            planned_observations=len(rows), invocation_cap=0))
    summary = BenchmarkV4Summary(scope_sha256='scope', scoring_sha256='scorer', observation_origin='live',
        state='complete', combined=None, qualified=None, consensus=None, by_matter={},
        consensus_evidence=ConsensusEvidenceDiagnostics(adjudicated_relationships=0, reference_citations=0,
                                matched_citations=None, assessed=False))
    usage = BenchmarkStageUsage(attempts=0, estimated_cost=None, currency=None, unpriced_attempts=0,
                                tokens=TokenUsage(), provider_seconds=None)
    return RunDetail(id=identity, experiment_id='experiment', plan=plan, lifecycle='complete',
        evaluation=RunEvaluation(run_id=identity, aggregate=RunAggregate(), cost=RunCost()),
        benchmark_v4=summary, observations=rows, provenance={}, artifact_digest='artifact',
        authorized_invocations=[], attempts=[], agent_design=get_agent_design(design).label,
        pipeline_usage=BenchmarkV4Operations(origin_run_id=origin, incremental=usage, inherited_extraction=None,
                                             full_pipeline=usage, full_pipeline_seconds=None))


def test_hybrid_reconciliation_accepts_an_explicit_context_strategy_for_preflight():
    from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput
    from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
    from private_client_graph.models.source import Source
    from private_client_graph.research.provider import ModelSettings
    from private_client_graph.research.reasoned_reconciliation import HYBRID, ReconciliationContextStrategy

    sources = [Source(id='kept', title='Kept', text='Trust deed.'),
               Source(id='omitted', title='Omitted', text='Cover letter.')]
    workers = {role: WorkerOutput(relationships=[], findings=[]) for role in WORKER_ROLES}
    packet = build_reconciliation_packet(sources, workers)
    fixture = ReconciliationContextStrategy('fixture-subset-v1', lambda admitted: admitted.sources[:1])

    prepared = HYBRID.prepare(packet, ModelSettings(), context=fixture)
    assert prepared.context_version == 'fixture-subset-v1'
    assert prepared.request.reconciliation.sources == sources[:1]
    assert prepared.request.reconciliation.workers == packet.workers
    assert prepared.request.reconciliation.evidence == packet.evidence
    assert prepared.authoritative_sources == tuple(sources)


def test_bm25_comparison_requires_matching_hybrid_parent_lineage():
    retained = _run('hybrid', 'hybrid-reconciliation', [_row('case', 'scored')], origin='shared')
    treatment = _run('bm25', 'bm25-hybrid-reconciliation', [_row('case', 'provider_failure')], origin='shared')
    paired = compare_benchmark_v4_runs(treatment, retained).benchmark_v4
    assert paired.reconciliation.conditions[0].graph_lost
    unrelated = _run('bm25', 'bm25-hybrid-reconciliation', [], origin='other')
    assert compare_benchmark_v4_runs(retained, unrelated).benchmark_v4.reconciliation is None


def test_lexical_dense_workbench_comparison_uses_each_same_arm_control():
    treatment = _run('fusion', 'lexical-dense-hybrid-reconciliation', [_row('case', 'provider_failure')], origin='shared')
    for design in ('hybrid-reconciliation', 'bm25-hybrid-reconciliation', 'dense-hybrid-reconciliation'):
        retained = _run('retained', design, [_row('case', 'scored')], origin='shared')
        paired = compare_benchmark_v4_runs(treatment, retained).benchmark_v4.reconciliation
        assert paired.baseline_run_id == 'retained'
        assert paired.conditions[0].graph_lost
        different_arm = _run('other', design, [_row('case', 'scored')], origin='other')
        assert compare_benchmark_v4_runs(treatment, different_arm).benchmark_v4.reconciliation is None
