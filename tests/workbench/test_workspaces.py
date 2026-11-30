"""Persistent workspace public application contract, independent of execution."""
import pytest
from private_client_graph.workbench.workspaces import create_experiment, read_experiment, update_draft
from private_client_graph.workbench.workspace_contracts import CreateExperiment, DraftUpdate


def test_named_experiments_recover_draft_and_idempotent_identity(tmp_path):
    command = CreateExperiment(request_id='create', name='Alias consistency', hypothesis='Resolution helps')
    first = create_experiment(tmp_path, command)
    assert create_experiment(tmp_path, command).id == first.id
    duplicate_name = create_experiment(tmp_path, command.model_copy(update={'request_id': 'other'}))
    assert duplicate_name.id != first.id
    recovered = read_experiment(tmp_path, first.id)
    assert recovered.name == 'Alias consistency'
    assert recovered.hypothesis == 'Resolution helps'
    assert recovered.draft.configuration.input_ids == [
        'case_01_fixture', 'case_02_fixture', 'case_03_fixture',
        'case_04_fixture', 'case_05_fixture']
    update = DraftUpdate(request_id='draft', expected_revision=0, configuration=recovered.draft.configuration)
    saved = update_draft(tmp_path, first.id, update)
    assert saved.revision == 1
    assert update_draft(tmp_path, first.id, update) == saved
    assert read_experiment(tmp_path, first.id).draft == saved
    with pytest.raises(ValueError, match='revision'):
        update_draft(tmp_path, first.id, update.model_copy(update={'request_id': 'stale'}))
    with pytest.raises(ValueError):
        CreateExperiment(request_id='blank', name='  ')


def test_repeated_configuration_freezes_new_runs_without_mutating_draft(tmp_path):
    from private_client_graph.workbench.run_planning import freeze_run, copy_run_draft
    from private_client_graph.workbench.workspace_contracts import FreezeRun, CopyRunDraft
    workspace = create_experiment(tmp_path, CreateExperiment(request_id='e', name='Repeated run'))
    command = FreezeRun(request_id='first', expected_revision=0)
    first = freeze_run(tmp_path, workspace.id, command)
    assert freeze_run(tmp_path, workspace.id, command) == first
    second = freeze_run(tmp_path, workspace.id, command.model_copy(update={'request_id': 'second'}))
    assert second.id != first.id
    assert read_experiment(tmp_path, workspace.id).run_ids == [first.id, second.id]
    before = (tmp_path / first.id / 'manifest.json').read_bytes()
    copied = copy_run_draft(tmp_path, workspace.id, CopyRunDraft(request_id='copy', expected_revision=0, run_id=first.id))
    assert copied.revision == 1 and copied.copied_from_run == first.id
    assert (tmp_path / first.id / 'manifest.json').read_bytes() == before
    assert not list((tmp_path / first.id / 'authorizations').glob('*'))


def test_copying_archived_no_echo_uses_exact_edge_for_new_drafts(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from private_client_graph.workbench import run_inspection
    from private_client_graph.workbench.run_planning import copy_run_draft
    from private_client_graph.workbench.workspace_contracts import CopyRunDraft, RunConfiguration, RunDraft
    from private_client_graph.workbench.workspaces import experiment_path, write_record

    workspace = create_experiment(tmp_path, CreateExperiment(request_id='archived', name='Reflector archive'))
    experiment = experiment_path(tmp_path, workspace.id)
    run_id, parent_id = '3' * 32, '2' * 32
    historical = RunConfiguration(benchmark_v4_sha256='a' * 64, agent_design_id='parallel-discovery-reflector',
        agent_design_version=3, retained_run_id=parent_id, retained_experiment_id=workspace.id)
    write_record(experiment / 'runs' / f'{run_id}.json', {
        'experiment_id': workspace.id, 'run_id': run_id, 'created_at': workspace.created_at,
    })
    old = RunDraft(revision=1, configuration=historical, copied_from_run=run_id)
    draft_path = experiment / 'drafts' / '00000001.json'
    write_record(draft_path, {
        'command': DraftUpdate(request_id='previous-copy', expected_revision=0, configuration=historical).model_dump(mode='json'),
        'copied_from': run_id, 'draft': old.model_dump(mode='json'),
    })
    retained = SimpleNamespace(plan=SimpleNamespace(preview=SimpleNamespace(proposal=historical)))
    monkeypatch.setattr(run_inspection, 'read_run', lambda *_: retained)
    before = draft_path.read_bytes()
    assert copy_run_draft(tmp_path, workspace.id, CopyRunDraft(
        request_id='previous-copy', expected_revision=0, run_id=run_id)) == old
    command = CopyRunDraft(request_id='new-copy', expected_revision=1, run_id=run_id)
    new = copy_run_draft(tmp_path, workspace.id, command)
    assert new.agent_design.version == 2 and new.configuration.retained_run_id == parent_id
    assert copy_run_draft(tmp_path, workspace.id, command) == new
    assert draft_path.read_bytes() == before and historical.agent_design_version == 3


def test_draft_and_membership_corruption_fail_without_repair(tmp_path):
    import json
    from private_client_graph.workbench.workspaces import experiment_path
    workspace = create_experiment(tmp_path, CreateExperiment(request_id='e', name='Integrity'))
    record = experiment_path(tmp_path, workspace.id) / 'workspace.json'
    original = json.loads(record.read_text())
    original['record']['command']['name'] = 'Corrupted'
    record.write_text(json.dumps(original))
    before = record.read_bytes()
    with pytest.raises(ValueError, match='checksum'):
        read_experiment(tmp_path, workspace.id)
    assert record.read_bytes() == before


def test_freeze_recovers_published_plan_before_membership_without_duplicate(tmp_path):
    from private_client_graph.workbench.run_planning import freeze_run
    from private_client_graph.workbench.workspace_contracts import FreezeRun
    from private_client_graph.workbench.workspaces import experiment_path
    workspace = create_experiment(tmp_path, CreateExperiment(request_id='e', name='Recovery'))
    command = FreezeRun(request_id='one', expected_revision=0)
    frozen = freeze_run(tmp_path, workspace.id, command)
    membership = experiment_path(tmp_path, workspace.id) / 'runs' / f'{frozen.id}.json'
    membership.unlink()  # Crash boundary: plan durable, membership not yet published.
    recovered = freeze_run(tmp_path, workspace.id, command)
    assert recovered == frozen
    assert read_experiment(tmp_path, workspace.id).run_ids == [frozen.id]


def test_copy_rejects_corrupt_frozen_preview_without_changing_draft(tmp_path):
    import json
    from private_client_graph.workbench.run_planning import freeze_run, copy_run_draft
    from private_client_graph.workbench.workspace_contracts import FreezeRun, CopyRunDraft
    workspace = create_experiment(tmp_path, CreateExperiment(request_id='e', name='Integrity'))
    frozen = freeze_run(tmp_path, workspace.id, FreezeRun(request_id='run', expected_revision=0))
    artifact = tmp_path / frozen.id / 'execution.json'
    changed = json.loads(artifact.read_text())
    changed['preview']['proposal']['temperature'] = 0.7
    artifact.write_text(json.dumps(changed))
    before = read_experiment(tmp_path, workspace.id).draft
    with pytest.raises(ValueError, match='preview mismatch'):
        copy_run_draft(tmp_path, workspace.id, CopyRunDraft(request_id='copy', expected_revision=0, run_id=frozen.id))
    assert read_experiment(tmp_path, workspace.id).draft == before
