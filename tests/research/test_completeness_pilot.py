"""Provider-free verification of the paired pilot freezer and task boundary."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from private_client_graph.extraction.evidence_completeness import CompletenessPacket
from private_client_graph.research import completeness_pilot
from private_client_graph.research.agent_designs import EVIDENCE_COMPLETENESS, get_agent_design
from private_client_graph.research.artifacts import write_json_once
from private_client_graph.research.completeness import completeness_request, completeness_request_digest
from private_client_graph.research.evidence_stage import AGENT_PEAK_PRICING
from private_client_graph.research.live_accounting import initialize_task, task_state
from private_client_graph.research.retained_inputs import RetainedCompletenessCondition, RetainedCompletenessLineage
from private_client_graph.workbench import benchmark_v4, run_planning

REVISION = 'a' * 40
IDS = ['condition_1', 'condition_2', 'condition_3']


@pytest.fixture
def setup_packet(monkeypatch, tmp_path):
    def setup(*, cap=12, mismatched_cap=False):
        task = initialize_task(tmp_path, 'Feasibility fixture')
        ledger = Path(task['ledger'])
        write_json_once(ledger / 'authorizations' / 'existing.json', {'task_cap': cap})
        panel = completeness_pilot.Panel(experiment_id='e' * 32, parents={'1' * 32: IDS, '2' * 32: IDS})
        inputs = [SimpleNamespace(sample_id=identity) for identity in IDS]
        workload = SimpleNamespace(inputs=inputs, roster=SimpleNamespace(sha256='b' * 64))
        monkeypatch.setattr(benchmark_v4, 'load_private_workload', lambda: workload)
        design = get_agent_design(EVIDENCE_COMPLETENESS)
        settings = design.default_settings()
        context = CompletenessPacket(sources=[], entities=[], relationships=[], evidence=[], unresolved=[])
        request_hash = completeness_request_digest(completeness_request(context, settings, 'search'))
        condition = RetainedCompletenessCondition(source_digest='source', parent_graph_digest='graph',
            parent_result_digest='result', parent_receipt_digest='receipt', request_digest=request_hash)
        origins = {}

        def planned(configuration, root):
            assert root == tmp_path
            assert configuration.completeness_input_ids == IDS
            identity = configuration.retained_run_id
            lineage = RetainedCompletenessLineage(experiment_id=panel.experiment_id, run_id=identity,
                plan_digest='parent', discovery_run_id='discovery', discovery_lineage_digest='workers',
                mode='search', selected_inputs=tuple(IDS), conditions=dict.fromkeys(IDS, condition))
            slots = [SimpleNamespace(observation_id=f'{row.sample_id}-noop', sample_id=row.sample_id,
                completeness_attempt_id=f'{row.sample_id}-planning',
                completeness_selection_attempt_id=f'{row.sample_id}-selection') for row in inputs]
            origins[identity] = SimpleNamespace(lineage=lineage, packets=dict.fromkeys(IDS, context))
            plan = SimpleNamespace(retained_completeness_lineage=lineage, pricing=AGENT_PEAK_PRICING,
                settings=settings, planned_slots=slots, inputs=inputs, benchmark_design=lambda: design,
                task_id=task['task_id'], task_call_cap=cap + int(mismatched_cap), max_calls=6)
            return SimpleNamespace(proposal=configuration, maximum_cost_usd=0.1622016), plan

        monkeypatch.setattr(run_planning, '_planned_run', planned)
        monkeypatch.setattr(completeness_pilot, 'load_completeness_origin', lambda _root, _experiment, run, *_: origins[run])
        monkeypatch.setattr(completeness_pilot, '_clean_revision', lambda: REVISION)
        return panel, ledger
    return setup


def test_freeze_and_verify_both_arms_without_creating_authority(setup_packet, monkeypatch, tmp_path):
    panel, ledger = setup_packet()
    before = task_state(ledger)
    panel_path = tmp_path / 'panel.json'
    panel_path.write_text(panel.model_dump_json())
    output = tmp_path / 'pilot.json'
    args = ['completeness_pilot', '--root', str(tmp_path), '--panel', str(panel_path)]
    monkeypatch.setattr(sys, 'argv', [*args, '--output', str(output)])
    completeness_pilot.main()
    packet = json.loads(output.read_text())
    assert packet['authorization'] == 'none'
    assert packet['maximum_new_attempts'] == 12
    assert packet['maximum_usd'] == '0.3244032'
    assert [len(arm['inventory']) for arm in packet['arms']] == [3, 3]
    assert packet['task_call_cap'] == 12
    monkeypatch.setattr(sys, 'argv', [*args, '--verify', str(output)])
    completeness_pilot.main()
    packet['maximum_new_attempts'] = 13
    output.write_text(json.dumps(packet))
    with pytest.raises(ValueError, match='differs from verified replay'):
        completeness_pilot.main()
    assert task_state(ledger) == before


@pytest.mark.parametrize(('cap', 'mismatched_cap', 'diagnostic'), [
    (11, False, 'cover both matched arms'),
    (12, True, 'same verified task ceiling'),
])
def test_freezer_requires_a_combined_task_ceiling(setup_packet, tmp_path, cap, mismatched_cap, diagnostic):
    panel, ledger = setup_packet(cap=cap, mismatched_cap=mismatched_cap)
    before = task_state(ledger)
    with pytest.raises(ValueError, match=diagnostic):
        completeness_pilot.freeze_packet(tmp_path, panel, REVISION, full=False)
    assert task_state(ledger) == before
