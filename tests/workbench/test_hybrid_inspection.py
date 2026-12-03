"""Protect the retained, read-only Hybrid Workbench projection."""
import pytest

from private_client_graph.workbench.run_inspection import read_run
from private_client_graph.workbench.semantic_evidence_api import SemanticPairAssessment
from private_client_graph.workbench.workspace_contracts import DraftUpdate, RunDraft
from private_client_graph.workbench.workspaces import update_draft, write_record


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
