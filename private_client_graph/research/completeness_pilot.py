"""Freeze or verify Evidence Completeness commitments without creating spending authority."""
import argparse
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .agent_designs import EVIDENCE_COMPLETENESS
from .artifacts import _completeness_provenance, benchmark_v4_scoring_digest, write_json_once
from .completeness import completeness_request, load_completeness_origin
from .provider import json_request_envelope
from .recovery_pilot import _clean_revision
from .retained_inputs import value_digest


class Panel(BaseModel):
    model_config = ConfigDict(extra='forbid')

    experiment_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    parents: dict[str, list[str]]


def freeze_packet(root: Path, panel: Panel, revision: str, *, full: bool) -> dict[str, Any]:
    from private_client_graph.workbench.benchmark_v4 import load_private_workload
    from private_client_graph.workbench.planning import live_budget
    from private_client_graph.workbench.run_planning import _planned_run
    from private_client_graph.workbench.workspace_contracts import RunConfiguration

    if (not re.fullmatch(r'[a-f0-9]{40}', revision) or len(panel.parents) != 2
            or any(len(selected) != 3 for selected in panel.parents.values())):
        raise ValueError('Expected one verified revision and three pilot Conditions in each of two matched arms')
    workload = load_private_workload()
    arms: list[dict[str, Any]] = []
    for parent, selected in panel.parents.items():
        configuration = RunConfiguration(agent_design_id=EVIDENCE_COMPLETENESS,
            benchmark_v4_sha256=workload.roster.sha256, input_ids=[row.sample_id for row in workload.inputs],
            retained_experiment_id=panel.experiment_id, retained_run_id=parent,
            completeness_mode='search', completeness_input_ids=None if full else selected)
        preview, plan = _planned_run(configuration, root)
        lineage = plan.retained_completeness_lineage
        assert lineage is not None and plan.pricing is not None and preview.maximum_cost_usd is not None
        origin = load_completeness_origin(root, panel.experiment_id, parent, workload, plan.settings,
                                          lineage.selected_inputs, lineage.mode)
        if origin.lineage != lineage:
            raise ValueError('Frozen pilot lineage differs from the verified parent')
        inventory = [{
            'input_id': sample.sample_id, 'observation_id': slot.observation_id,
            'planning_attempt_id': slot.completeness_attempt_id,
            'conditional_selection_attempt_id': slot.completeness_selection_attempt_id,
            'planning_request_sha256': lineage.conditions[sample.sample_id].request_digest,
            'planning_input_bound': json_request_envelope(completeness_request(
                origin.packets[slot.sample_id], plan.settings, lineage.mode)),
        } for sample, slot in zip(plan.inputs, plan.planned_slots, strict=True) if slot.completeness_attempt_id]
        arms.append({'parent_run_id': parent, 'retained_lineage': lineage.model_dump(mode='json'),
            'retained_lineage_sha256': value_digest(lineage.model_dump(mode='json')),
            'configuration': preview.proposal.model_dump(mode='json'), 'inventory': inventory,
            'task_id': plan.task_id, 'proposed_task_cap': plan.task_call_cap, 'pricing': plan.pricing.model_dump(mode='json'),
            'maximum_new_attempts': plan.max_calls, 'maximum_usd': preview.maximum_cost_usd})
    maximum_attempts = sum(arm['maximum_new_attempts'] for arm in arms)
    budget = live_budget(root)
    if budget.remaining < maximum_attempts:
        raise ValueError('The existing task allowance must cover both matched arms')
    if any(arm['task_id'] != budget.task_id or arm['proposed_task_cap'] != budget.cap for arm in arms):
        raise ValueError('Both matched arms must use the same verified task ceiling')
    provenance = _completeness_provenance(plan.benchmark_design())
    payload = {'version': 1, 'status': 'proposed_full_comparison' if full else 'frozen_feasibility_pilot',
        'authorization': 'none', 'implementation_revision': revision, 'experiment_id': panel.experiment_id,
        'task_id': budget.task_id, 'task_call_cap': budget.cap,
        'benchmark_sha256': workload.roster.sha256, 'scoring_sha256': benchmark_v4_scoring_digest(),
        'design': plan.benchmark_design().commit().model_dump(mode='json'),
        'settings': plan.settings.model_dump(mode='json'), 'prompt_hashes': provenance['prompt_hashes'],
        'schema_sha256': provenance['response_schema_sha256'], 'execution': provenance['completeness_execution'],
        'maximum_new_attempts': maximum_attempts,
        'maximum_usd': str(sum(Decimal(str(arm['maximum_usd'])) for arm in arms)),
        'discovery_attempts': 0, 'reflection_attempts': 0, 'judge_attempts': 0, 'retries': 0,
        'conditional_selection': {
            'trigger': 'valid_relationship_scoped_plan_with_returned_passages_and_admissible_envelope',
            'derivation': 'verified planning receipt, committed shared scanner and exact frozen graph context',
            'request_digest': 'completeness_request_digest at reservation',
        }, 'arms': arms,
        'approval': {'native_run_plan_digest_required_per_arm': True, 'original_approvals_per_run': 1,
            'match_current_task_usage_and_cap': True, 'reuse_original_approval_on_continuation': True}}
    return {**payload, 'commitment_sha256': value_digest(payload)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--panel', required=True, type=Path)
    parser.add_argument('--full', action='store_true')
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument('--output', type=Path)
    output.add_argument('--verify', type=Path)
    args = parser.parse_args()
    packet = freeze_packet(args.root, Panel.model_validate_json(args.panel.read_bytes()), _clean_revision(), full=args.full)
    if args.output:
        write_json_once(args.output, packet)
    elif json.loads(args.verify.read_text()) != packet:
        raise ValueError('Retained completeness packet differs from verified replay')
    print(json.dumps({key: packet[key] for key in ('commitment_sha256', 'maximum_new_attempts', 'maximum_usd')}))


if __name__ == '__main__':
    main()
