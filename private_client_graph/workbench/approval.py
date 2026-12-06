"""Explicit local-browser authorization, bound to one immutable invocation."""
import json
from pathlib import Path

from private_client_graph.research.artifacts import Bundle, utc_now, write_json_once
from private_client_graph.research.evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from private_client_graph.research.live_accounting import (
    benchmark_stage_grant, reconciliation_grant, task_lock, task_state,
)
from private_client_graph.research.retained_graph_plan import RetainedGraphPlan
from private_client_graph.research.run_plan import RunPlan
from .execution_contracts import FrozenPlan, LiveApproval


def authorize(bundle: Bundle, plan: FrozenPlan, approval: LiveApproval, origin: str) -> None:
    if approval.plan_digest != plan.digest:
        raise ValueError('Approval does not match the frozen plan digest')
    if approval.task_id != plan.task_id or (not isinstance(bundle.plan, RetainedGraphPlan)
            and approval.task_cap != plan.preview.proposal.task_call_cap):
        raise ValueError('Approval does not match the frozen task identity and proposed cap')
    from .replay_gate import require_replay_control
    replay_gate_digest = require_replay_control(bundle, approval.request_id)
    grant_details = benchmark_stage_grant(bundle.plan)
    from private_client_graph.research.rolling_funding import funding_for

    funding = funding_for(bundle)
    if funding is not None:
        if not grant_details:
            raise ValueError('Rolling funding requires a versioned Benchmark v4 allowance')
        grant_details['rolling_funding_sha256'] = funding[1]
    versioned = bool(grant_details)
    if versioned:
        if (grant_details['graph_usd_ceiling'] != plan.preview.graph_maximum_usd
                or grant_details['judge_usd_ceiling'] != plan.preview.judge_maximum_usd
                or grant_details['graph_attempt_cap'] != plan.preview.matrix_call_maximum
                or grant_details['judge_attempt_cap'] != plan.preview.evidence_call_maximum):
            raise ValueError('Reviewed stage ceilings differ from the frozen Benchmark v4 Run')
    if isinstance(bundle.plan, RetainedGraphPlan):
        from .hybrid_execution import review_approval
        grant_details.update(review_approval(bundle, approval))
    elif approval.hybrid_phase is not None or approval.hybrid_remainder_binding_sha256 is not None:
        raise ValueError('Hybrid phase approval requires a Hybrid child')
    elif isinstance(bundle.plan, RunPlan) and bundle.plan.is_retrieved_reconciliation and not versioned:
        if (plan.preview.maximum_cost_usd != float(bundle.plan.reconciliation_usd_ceiling)
                or plan.preview.agent_token_limits != (AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT)):
            raise ValueError('Reviewed reconciliation preview differs from the frozen provider ceiling')
        grant_details = reconciliation_grant(bundle.plan)
    key = f'{plan.id}-{approval.request_id}'
    shared = bundle.task_ledger / 'authorizations' / f'{key}.json'
    local = bundle.path / 'authorizations' / f'{approval.request_id}.json'
    unified = versioned or isinstance(bundle.plan, RunPlan) and bundle.plan.unified_benchmark_execution
    total_calls = grant_details.get('invocation_cap', bundle.plan.max_calls)
    with task_lock(bundle.task_ledger):
        if unified and (approval.continuation or any(
                path != shared for path in _unified_authorizations(bundle))):
            raise ValueError('A unified Run can have only one original approval')
        existing = shared.exists()
        state = task_state(bundle.task_ledger) if unified or not existing else None
        if unified and state is not None and approval.task_cap - state['used'] < total_calls - bundle.attempt_count:
            raise ValueError('The approved task has insufficient allowance for the complete Run')
        if existing:
            record = json.loads(shared.read_text())
            if record.get('replay_gate_digest') != replay_gate_digest:
                raise ValueError('Replay control differs from the original authorization')
            if any(record.get(key) != value for key, value in grant_details.items()):
                raise ValueError('Frozen spending authority differs from the original authorization')
            if record['request'] != approval.model_dump() or record['origin'] != origin:
                raise ValueError('Approval replay differs from the original authorization')
        else:
            assert state is not None
            if state['used'] != approval.expected_task_usage or state['cap'] != approval.expected_task_cap:
                raise ValueError('Task budget changed; refresh status and review a new approval')
            if approval.task_cap < state['cap']:
                raise ValueError('Task cap cannot be reduced; freeze a new plan')
            if total_calls and approval.task_cap <= state['used']:
                raise ValueError('Task allowance exhausted; freeze and explicitly approve a larger cap')
            invocation_cap = plan.preview.invocation_cap
            if unified:
                invocation_cap = total_calls
            if isinstance(bundle.plan, RetainedGraphPlan) and not versioned:
                assert approval.hybrid_phase is not None
                invocation_cap = len(bundle.plan.phase_slots(approval.hybrid_phase))
            record = {'version': 1, 'authorization': key, 'at': utc_now(),
                'origin': origin, 'actor': 'explicit-local-browser',
                'task_id': plan.task_id, 'task_cap': approval.task_cap,
                'plan_digest': plan.digest, 'bundle_path': str(bundle.path.resolve()),
                'invocation': approval.request_id, 'invocation_cap': invocation_cap,
                'request': approval.model_dump(), **grant_details}
            if replay_gate_digest is not None:
                record['replay_gate_digest'] = replay_gate_digest
            write_json_once(shared, record)
        # Recover publication interrupted between the authoritative ledger and bundle copy.
        if not local.exists():
            write_json_once(local, record)
        elif json.loads(local.read_text()) != record:
            raise ValueError('Local approval differs from task authority')


def recover_unified_approval(bundle: Bundle, approval: LiveApproval, origin: str) -> LiveApproval:
    """Recover the grant if publication stopped before its command was retained."""
    with task_lock(bundle.task_ledger):
        records = _unified_authorizations(bundle)
        if not records:
            return approval
        if len(records) != 1:
            raise ValueError('A unified Run requires exactly one original approval')
        record = json.loads(records[0].read_text())
    existing = LiveApproval.model_validate(record['request'])
    if (record['origin'] != origin or existing.plan_digest != approval.plan_digest
            or existing.task_id != approval.task_id or existing.task_cap != approval.task_cap):
        raise ValueError('Submitted approval differs from the retained Run approval')
    return existing


def _unified_authorizations(bundle: Bundle) -> list[Path]:
    return sorted((bundle.task_ledger / 'authorizations').glob(f'{bundle.path.name}-*.json'))


def main() -> None:
    import argparse
    from private_client_graph.research.live_accounting import initialize_task
    parser = argparse.ArgumentParser(description='Provision one persistent local research task, with zero initial paid allowance.')
    parser.add_argument('root', type=Path)
    parser.add_argument('--label', required=True)
    args = parser.parse_args()
    task = initialize_task(args.root, args.label)
    print(f"Provisioned {task['task_id']}; no calls authorized.")


if __name__ == '__main__':
    main()
