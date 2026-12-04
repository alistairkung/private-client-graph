"""Verify Recovery graph and semantic allowances without a provider."""
from types import SimpleNamespace

import pytest

from private_client_graph.models.source import Source
from private_client_graph.research.agent_designs import EVIDENCE_RECOVERY
from private_client_graph.research.fixtures import load_inputs
from private_client_graph.research.recovery_inputs import (
    RecoveryConditionCommitment, RecoveryFlagCommitment, RetainedRecoveryLineage, ordered_source_digest,
)
from private_client_graph.workbench.case_catalog import frozen_case_metadata
from private_client_graph.workbench.execution_contracts import TaskBudget
from private_client_graph.workbench.run_planning import _planned_run
from private_client_graph.workbench.workspace_contracts import RunConfiguration


def recovery_configuration(monkeypatch, flag_count=4):
    from private_client_graph.workbench import run_planning

    sample = load_inputs()[0]
    sources = [Source(id='S1', title='Frozen synthetic Source', text=sample.source)]
    samples = [sample.model_copy(update={'sample_id': f'v4_c{index}', 'sources': sources}) for index in range(35)]
    conditions = {}
    for index, item in enumerate(samples):
        flags = tuple(RecoveryFlagCommitment(flag_id=f'f{i}', relationship_id=f'r{i}',
            planning_attempt_id=f'planning-{i}', reassessment_attempt_id=f'reassessment-{i}',
            planning_request_sha256='a' * 64) for i in range(flag_count)) if index == 0 else ()
        conditions[item.sample_id] = RecoveryConditionCommitment(
            source_digest=ordered_source_digest(sources), source_hashes={'S1': 'a' * 64}, state_digest=None,
            candidates_digest=None, reflection_request_digest=None, reflection_receipt_digest=None,
            reflection_decisions_digest=None, inherited_status='provider_failure', flags=flags)
    lineage = RetainedRecoveryLineage(experiment_id='a' * 32, run_id='b' * 32,
        plan_digest='c' * 64, discovery_run_id='d' * 32, discovery_lineage_digest='e' * 64, conditions=conditions)
    monkeypatch.setattr(run_planning, '_selected_inputs', lambda *args: (samples, frozen_case_metadata(samples), lineage))
    monkeypatch.setattr(run_planning, 'require_live', lambda root: TaskBudget(
        task_id='new-recovery-task', label='Recovery', used=0, cap=14, remaining=14))
    monkeypatch.setattr(run_planning, 'run_pricing', lambda: None)
    return RunConfiguration(agent_design_id=EVIDENCE_RECOVERY, benchmark_v4_sha256='f' * 64,
        input_ids=[item.sample_id for item in samples], retained_experiment_id=lineage.experiment_id,
        retained_run_id=lineage.run_id, task_call_cap=14), lineage


def test_recovery_preview_preserves_each_flag_stage_and_includes_semantic_evaluation(tmp_path, monkeypatch):
    configuration, lineage = recovery_configuration(monkeypatch)
    preview, plan = _planned_run(configuration, tmp_path)
    assert preview.recovery_flag_count == 4
    assert preview.recovery_planning_call_maximum == preview.recovery_reassessment_call_maximum == 4
    assert preview.extraction_call_maximum == preview.resolution_call_maximum == 0
    assert preview.matrix_call_maximum == preview.invocation_cap == 8
    assert preview.total_call_maximum == 200
    assert preview.evidence_call_maximum == 192
    assert preview.graph_request_input_limit_bytes == 32768
    assert preview.agent_token_limits == (1_048_576, 2048)
    assert preview.graph_maximum_usd == '2.531328'
    assert plan.evidence_stage.judge_calls == 192
    assert plan.retained_recovery_lineage == lineage
    assert plan.task_id == 'new-recovery-task'
    assert plan.max_calls == 200
    assert len(plan.planned_slots) == preview.planned_observations == 35


def test_unflagged_recovery_keeps_roster_without_graph_calls(tmp_path, monkeypatch):
    configuration, _ = recovery_configuration(monkeypatch, flag_count=0)
    preview, plan = _planned_run(configuration, tmp_path)
    assert float(preview.graph_maximum_usd) == 0
    assert preview.evidence_call_maximum == 192
    assert plan.invocation_cap == 0
    assert len(plan.planned_slots) == 35


def test_exact_only_recovery_requires_explicit_selection(tmp_path, monkeypatch):
    configuration, _ = recovery_configuration(monkeypatch, flag_count=0)
    preview, plan = _planned_run(configuration.model_copy(update={'evaluation_mode': 'exact_only'}), tmp_path)
    assert preview.total_call_maximum == preview.maximum_cost_usd == 0
    assert plan.invocation_cap == 0
    assert len(plan.planned_slots) == 35


def test_recovery_origin_membership_and_frozen_plan_are_verified(tmp_path, monkeypatch):
    from private_client_graph.workbench import retained_inputs
    from private_client_graph.research import recovery_origin

    calls = []
    origin = SimpleNamespace(lineage=SimpleNamespace(plan_digest='verified-plan'))
    monkeypatch.setattr(retained_inputs, 'read_experiment', lambda *args: SimpleNamespace(run_ids=['parent']))
    monkeypatch.setattr(retained_inputs, '_verify_execution_binding', lambda path: calls.append(path))
    monkeypatch.setattr(recovery_origin, 'load_recovery_origin', lambda *args: origin)
    monkeypatch.setattr(retained_inputs, 'read_record', lambda *args: {'plan_digest': 'verified-plan'})
    assert retained_inputs.load_benchmark_v4_recovery_origin(tmp_path, 'a' * 32, 'parent', None) is origin
    assert calls == [tmp_path / 'parent']
    with pytest.raises(ValueError, match='belong'):
        retained_inputs.load_benchmark_v4_recovery_origin(tmp_path, 'a' * 32, 'other', None)
    monkeypatch.setattr(retained_inputs, 'read_record', lambda *args: {'plan_digest': 'substituted-plan'})
    with pytest.raises(ValueError, match='membership'):
        retained_inputs.load_benchmark_v4_recovery_origin(tmp_path, 'a' * 32, 'parent', None)


def test_recovery_pair_requires_exact_retained_reflector_parent_in_same_experiment():
    from private_client_graph.research.agent_designs import get_agent_design, PARALLEL_DISCOVERY_REFLECTOR
    from private_client_graph.research.benchmark_v4_operations import BenchmarkV4Operations
    from private_client_graph.workbench.reconciliation_comparison import compare_recovery
    from private_client_graph.workbench.run_inspection import RunDetail

    parent = RunDetail.model_construct(id='parent', experiment_id='experiment', observations=[],
        agent_design=get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, version=2).label)
    child = RunDetail.model_construct(id='child', experiment_id='experiment', observations=[],
        agent_design=get_agent_design(EVIDENCE_RECOVERY).label,
        pipeline_usage=BenchmarkV4Operations.model_construct(origin_run_id='parent'))
    paired = compare_recovery(parent, child)
    assert paired is not None
    assert (paired.baseline_run_id, paired.child_run_id) == ('parent', 'child')
    assert compare_recovery(child, parent) == paired
    assert compare_recovery(parent.model_copy(update={'experiment_id': 'other'}), child) is None
    assert compare_recovery(parent.model_copy(update={'agent_design':
        get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, version=1).label}), child) is None
    assert compare_recovery(parent.model_copy(update={'id': 'unrelated'}), child) is None


def test_exact_only_worker_publishes_graph_checkpoint_without_judge(tmp_path, monkeypatch):
    import json
    import os
    from private_client_graph.workbench import worker

    configuration, _ = recovery_configuration(monkeypatch)
    preview, plan = _planned_run(configuration.model_copy(update={'evaluation_mode': 'exact_only'}), tmp_path)
    path = tmp_path / 'run'
    (path / 'commands').mkdir(parents=True)
    (path / 'recorded-responses.json').write_text('{}')
    (path / 'manifest.json').write_text('{}')
    (path / 'commands' / 'approved.json').write_text(json.dumps({'authorization_id': 'approved'}))
    bundle = SimpleNamespace(path=path, plan=plan)
    monkeypatch.setattr(worker, 'open_executable', lambda *args: (bundle, SimpleNamespace(preview=preview)))
    monkeypatch.setattr(worker, 'require_live', lambda *args: None)
    from contextlib import nullcontext
    monkeypatch.setattr(worker, 'workbench_tracing', lambda *args: nullcontext(None))
    received = []
    def execute(bundle, **kwargs):
        received.append(kwargs['provider'].keywords['max_output_tokens'])
        return {'stop_reason': 'matrix_complete'}
    monkeypatch.setattr(worker, 'execute', execute)
    monkeypatch.setattr(worker, '_evaluate_evidence', lambda *args: pytest.fail('No new judge stage is authorized'))
    finished = []
    monkeypatch.setattr(worker, '_finish', lambda *args: finished.append(args[2]))
    worker.run(tmp_path, 'run', 'approved', os.getppid())
    assert received == [2048]
    assert (path / 'graph-complete.json').exists()
    assert finished == ['complete']


def test_recovery_inspection_retains_invalid_provider_response_for_flag():
    from private_client_graph.research.recovery_audit import RecoveryAudit, RecoveryAttemptAudit, RecoveryFlagAudit
    from private_client_graph.extraction.evidence_recovery import RecoveryFlag
    from private_client_graph.research.results import ResearchResult
    from private_client_graph.workbench.recovery_inspection import project_recovery_inspection

    audit = RecoveryAudit(parent_run_id='reflector', discovery_run_id='discovery', status='unchanged', flags=[
        RecoveryFlagAudit(flag=RecoveryFlag(flag_id='flag', relationship={
            'source_name': 'Alex', 'relationship_type': 'parent_of', 'target_name': 'Robin'},
            rationale='Uncertain parentage.', citations=[], existing_evidence=[]),
            planning=RecoveryAttemptAudit(attempt_id='planning', status='invalid', request_sha256='request',
                failure_detail='Invalid response schema'))])
    result = ResearchResult.model_construct(recovery=audit)
    projected = project_recovery_inspection(result, {'planning': {'response': {
        'raw_response': {'unexpected': 'retained'}, 'error_type': 'InvalidSchema'}}})
    assert projected.status == 'unchanged'
    assert not projected.flags[0].applied
    assert projected.responses['planning'].raw_response == {'unexpected': 'retained'}
    assert projected.responses['planning'].error_type == 'InvalidSchema'
    assert project_recovery_inspection(None, {}) is None
