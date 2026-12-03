"""Protect the retained, read-only Hybrid Workbench projection."""
import json
from pathlib import Path

import pytest

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.live_accounting import initialize_task
from private_client_graph.workbench.artifacts import artifact_digest
from private_client_graph.workbench.hybrid_study import find_hybrid_semantic, import_completed_study
from private_client_graph.workbench.run_inspection import read_run
from private_client_graph.workbench.semantic_evidence_api import SemanticPairAssessment
from private_client_graph.workbench.workspace_contracts import DraftUpdate, RunDraft
from private_client_graph.workbench.workspaces import read_record, update_draft, write_record


@pytest.fixture
def imported_study(tmp_path):
    identity, run_id = 'a' * 32, 'b' * 32
    workspace = tmp_path / 'experiments' / identity
    write_record(workspace / 'workspace.json', {'schema_version': 1, 'id': identity,
        'created_at': '2026-12-04T00:00:00Z', 'command': {'request_id': 'test', 'name': 'Hybrid research'},
        'read_only_import': True, 'initial_draft': RunDraft().model_dump(mode='json')})
    write_record(workspace / 'runs' / f'{run_id}.json', {'experiment_id': identity, 'run_id': run_id,
        'created_at': '2026-12-04T00:00:00Z', 'read_only_import': True, 'import_kind': 'hybrid-research',
        'detail_sha256': 'a' * 64, 'semantic_sha256': 'a' * 64})
    return workspace, run_id


def test_hybrid_run_refuses_a_missing_committed_projection(tmp_path, imported_study):
    workspace, run_id = imported_study
    with pytest.raises(ValueError, match='Hybrid Run projection is unavailable'):
        read_run(tmp_path, workspace.name, run_id)


def test_hybrid_run_refuses_a_substituted_projection(tmp_path, imported_study):
    workspace, run_id = imported_study
    path = workspace / 'hybrid' / run_id / 'detail.json'
    path.parent.mkdir(parents=True)
    path.write_text('{"id":"substituted"}')
    with pytest.raises(ValueError, match='Hybrid Run projection differs from the sealed import'):
        read_run(tmp_path, workspace.name, run_id)


def test_imported_workspaces_refuse_draft_changes(tmp_path, imported_study):
    workspace, _ = imported_study
    change = DraftUpdate(request_id='edit', expected_revision=0, configuration=RunDraft().configuration)
    with pytest.raises(ValueError, match='Imported Benchmarks are read-only'):
        update_draft(tmp_path, workspace.name, change)
    assert not (workspace / 'drafts').exists()


def test_pair_projection_retains_the_sealed_recovery_disposition():
    pair = SemanticPairAssessment.model_validate({'id': 'pair', 'member_id': 'member', 'quotation_id': 'quote',
        'exact_context': True, 'status': 'recovered_exact_context_non_scoring',
        'recovery': {'original_validation_status': 'parse_error'}})
    assert pair.status == 'recovered_exact_context_non_scoring'
    assert pair.recovery == {'original_validation_status': 'parse_error'}


def test_semantic_reader_uses_final_sealed_evaluation_and_rejects_a_substitution(tmp_path, imported_study):
    workspace, run_id = imported_study
    write_record(workspace / 'hybrid-study.json', {'experiment_id': workspace.name, 'rows': []})
    member = read_record(workspace / 'runs' / f'{run_id}.json')
    final = workspace / 'semantic-final'
    final.mkdir()
    raw = json.dumps({'run_id': run_id, 'state': 'complete_with_failures'}).encode()
    path = final / f'{run_id}.json'
    path.write_bytes(raw)
    write_record(final / 'reports.json', {'study_id': workspace.name, 'reports': {
        run_id: {'base_semantic_sha256': member['semantic_sha256'], 'sha256': checksum(raw)},
    }})

    assert find_hybrid_semantic(tmp_path, run_id)['state'] == 'complete_with_failures'
    path.write_bytes(raw + b' ')
    with pytest.raises(ValueError, match='Final semantic evaluation differs from the sealed import'):
        find_hybrid_semantic(tmp_path, run_id)


def test_archive_import_rejects_task_ledger_substitution_before_publication(tmp_path):
    root, task, evaluation = (tmp_path / name for name in ('workbench', 'task', 'evaluation'))
    for directory in (root, task, evaluation):
        directory.mkdir(mode=0o700)
    initialize_task(task, 'Substituted Hybrid ledger')
    _seal_evaluation(evaluation, {'full-evaluation.json': {}, 'study-findings.json': {},
                                 'run-commitments.json': {'task_ledger_artifacts_sha256': '0' * 64}})

    with pytest.raises(ValueError, match='Hybrid task ledger differs from the sealed evaluation custody'):
        import_completed_study(root, task, evaluation)
    assert not (root / 'experiments').exists()


def test_archive_import_rejects_changed_arm_labels_before_publication(tmp_path):
    root, task, evaluation = (tmp_path / name for name in ('workbench', 'task', 'evaluation'))
    for directory in (root, task, evaluation):
        directory.mkdir(mode=0o700)
    ledger = Path(initialize_task(task, 'Hybrid arm commitments')['ledger'])
    frozen = [{'id': str(index) * 32, 'arm': 1 + index // 2, 'parent': 'p' * 32,
               'treatment': ['hybrid-pruning', 'hybrid-evidence-completeness'][index % 2], 'plan_digest': 'a' * 64}
              for index in range(4)]
    (task / 'frozen-canary-runs.json').write_text(json.dumps(frozen))
    reports = [{**frozen[0], 'arm': 2}, *frozen[1:]]
    commitments = {row['id']: {**row, 'frozen_plan_sha256': row['plan_digest']} for row in frozen}
    _seal_evaluation(evaluation, {'full-evaluation.json': {'runs': reports},
        'study-findings.json': {row['id']: {} for row in frozen},
        'run-commitments.json': {'task_ledger_artifacts_sha256': artifact_digest(ledger), 'runs': commitments}})

    with pytest.raises(ValueError, match='Hybrid evaluation Run identity differs from frozen custody'):
        import_completed_study(root, task, evaluation)
    assert not (root / 'experiments').exists()


def _seal_evaluation(evaluation, files):
    manifest = []
    for name, value in files.items():
        raw = json.dumps(value).encode()
        (evaluation / name).write_bytes(raw)
        manifest.append(f'{checksum(raw)}  {name}')
    (evaluation / 'SHA256SUMS').write_text('\n'.join(manifest))
