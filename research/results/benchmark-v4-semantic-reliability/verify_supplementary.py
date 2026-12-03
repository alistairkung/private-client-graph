"""Verify the four-Run supplementary packet and phase commitments offline."""
import argparse
import json
from decimal import Decimal
from pathlib import Path

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.live_accounting import read_task, task_state
from private_client_graph.research.semantic_evidence.assessment import (
    MAX_INPUT_TOKENS, MAX_OUTPUT_TOKENS, PRICING, Plan, _input_envelope, frozen_rates,
    open_plan, plan_retained_run, reservation_snapshot, upper_cost,
)
from private_client_graph.research.semantic_evidence.pairs import Comparison
from private_client_graph.research.semantic_evidence.reporting import report
from private_client_graph.research.semantic_evidence.store import entry, task_root

PACKET = Path(__file__).with_name('supplementary-plan.json')
HISTORICAL = Path('reports/evidence-completeness/full-matched-v4/semantic-evidence-assessment')
PRICE_VERIFIED_ON = '2026-12-03'


def ids_sha256(identities):
    return checksum(('\n'.join(sorted(identities)) + '\n').encode())


def request_commitment(plan: Plan) -> str:
    return checksum(json.dumps(plan.request_sha256, sort_keys=True, separators=(',', ':')).encode())


def ledger_usage(root: Path) -> int:
    return task_state(Path(read_task(task_root(root))['ledger']))['used']


def inventory(root: Path) -> dict:
    history = root / HISTORICAL
    raw = (history / 'approval-packet.json').read_bytes()
    historical_digest = checksum(raw)
    if historical_digest != json.loads((history / 'approval-packet-sha256.json').read_text()):
        raise ValueError('Historical approval packet seal mismatch')
    historical = json.loads(raw)
    # Assess both controls first so every treatment inherits its control's judgments.
    phases = []
    assigned: set[str] = set()
    starting_usage = ledger_usage(root)
    price = PRICING.model_copy(update={'retrieved_at': PRICE_VERIFIED_ON})
    for row in sorted(historical['runs'], key=lambda row: (row['role'] == 'treatment', row['arm'])):
        run_id = row['run_id']
        digest = json.loads((entry(root, run_id) / 'plan-sha256.json').read_text())
        if digest != row['assessment_plan_sha256']:
            raise ValueError('Historical assessment differs from the approved Run binding')
        plan = plan_retained_run(root / run_id, entry(root, run_id, supplementary=True),
                                 task_root=task_root(root), task_call_ceiling=10_000,
                                 max_usd=Decimal('100'), pricing=price, historical_plan_sha256=digest)
        comparisons = [item for item in plan.eligible if isinstance(item, Comparison)]
        eligible = set(plan.request_sha256)
        fresh = eligible - assigned
        phases.append({
            'arm': row['arm'], 'role': row['role'], 'run_id': run_id,
            'run_manifest_sha256': plan.inputs.extractor_manifest_sha256,
            'reference_sha256': plan.inputs.evidence_quality.qualified_reference_sha256,
            'graph_scorer_sha256': plan.inputs.evidence_quality.scoring_sha256,
            'historical_semantic_plan_sha256': digest,
            'semantic_pairs': sum(not item.exact_context for item in comparisons),
            'exact_context_reviews': sum(item.exact_context for item in comparisons),
            'largest_request_input_envelope': max(_input_envelope(plan.system_prompt, item) for item in comparisons),
            'unassessed_over_limit': [item.id for item in comparisons if plan.over_limit(item)],
            'compatible_predecessor_judgments': len(eligible & assigned),
            'new_attempts': len(fresh),
            'eligible_ids_sha256': ids_sha256(eligible),
            'new_ids_sha256': ids_sha256(fresh),
            'request_commitments_sha256': request_commitment(plan),
        })
        assigned.update(eligible)
    input_rate, output_rate = frozen_rates(plan)
    slot_cost = (MAX_INPUT_TOKENS * input_rate + MAX_OUTPUT_TOKENS * output_rate) / 1_000_000
    if ledger_usage(root) != starting_usage:
        raise ValueError('Task usage changed during offline verification')
    return {
        'contract': plan.version, 'roster_sha256': plan.inputs.evidence_quality.scope_sha256,
        'historical_approval_packet_sha256': historical_digest,
        'historical_comparison_result_sha256': checksum((history / 'results/matched-results.json').read_bytes()),
        'frozen_progression_sha256': checksum((history.parent / 'execution/fixed-verdicts.json').read_bytes()),
        'prompt_sha256': checksum(plan.system_prompt.encode()),
        'judge_settings': plan.settings.model_dump(mode='json'),
        'per_request_token_limits': [plan.max_input_tokens, plan.max_output_tokens],
        'pricing': {'verified_on': PRICE_VERIFIED_ON, 'source_url': price.source_url,
                    'uncached_input_usd_per_million': str(input_rate), 'output_usd_per_million': str(output_rate)},
        'existing_task_paid_attempts': starting_usage,
        'proposed_task_call_ceiling': starting_usage + len(assigned),
        'maximum_new_attempts': len(assigned), 'maximum_peak_usd': str(len(assigned) * slot_cost),
        'attempts_without_pair_reuse': sum(
            phase['new_attempts'] + phase['compatible_predecessor_judgments'] for phase in phases),
        'union_of_fitting_comparison_ids_sha256': ids_sha256(assigned), 'phases': phases,
        'paid_attempts_made': 0, 'upstream_attempts_allowed': 0, 'retries_allowed': 0,
    }


def verify_phase(root: Path, frozen: dict, run_id: str) -> str:
    expected_usage = frozen['existing_task_paid_attempts']
    first_paid_by: dict[str, tuple[str, str]] = {}
    for phase in frozen['phases']:
        directory = entry(root, phase['run_id'], supplementary=True)
        plan, digest, task = open_plan(directory)
        verify_commitments(frozen, phase, plan, first_paid_by)
        if phase['run_id'] == run_id:
            if (ledger_usage(root) != expected_usage
                    or reservation_snapshot(plan, digest, task).authorization is not None):
                raise ValueError('The phase lacks its expected unspent authorization boundary')
            return digest
        earlier = report(directory)
        if earlier['state'] != 'complete' or earlier['operations']['reserved_attempts'] != phase['new_attempts']:
            raise ValueError('A predecessor lacks its complete verified pair judgments')
        expected_usage += phase['new_attempts']
        first_paid_by.update({item.id: (phase['run_id'], digest) for item in plan.payable})
    raise ValueError('The requested Run is outside the frozen experiment')


def verify_commitments(frozen: dict, phase: dict, plan: Plan, first_paid_by: dict[str, tuple[str, str]]) -> None:
    rates = tuple(Decimal(frozen['pricing'][key])
                  for key in ('uncached_input_usd_per_million', 'output_usd_per_million'))
    if (plan.version != frozen['contract'] or plan.historical_plan_sha256 != phase['historical_semantic_plan_sha256']
            or plan.inputs.extractor_manifest_sha256 != phase['run_manifest_sha256']
            or plan.inputs.evidence_quality.qualified_reference_sha256 != phase['reference_sha256']
            or plan.inputs.evidence_quality.scoring_sha256 != phase['graph_scorer_sha256']
            or checksum(plan.system_prompt.encode()) != frozen['prompt_sha256']
            or plan.settings.model_dump(mode='json') != frozen['judge_settings']
            or request_commitment(plan) != phase['request_commitments_sha256']
            or ids_sha256(plan.request_sha256) != phase['eligible_ids_sha256']
            or ids_sha256(item.id for item in plan.payable) != phase['new_ids_sha256']
            or plan.max_calls != phase['new_attempts'] or len(plan.reused) != phase['compatible_predecessor_judgments']
            or plan.task_limit != frozen['proposed_task_call_ceiling'] or frozen_rates(plan) != rates
            or plan.max_usd != upper_cost(plan, frozen_rates(plan))):
        raise ValueError('The published plan differs from its frozen supplementary phase')
    for identity, reuse in plan.reused.items():
        if first_paid_by.get(identity) != (reuse.origin_run, reuse.origin_plan_sha256):
            raise ValueError('Reused judgment is from outside its frozen predecessor phase')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('artifact_root', type=Path)
    parser.add_argument('--phase', metavar='RUN_ID')
    args = parser.parse_args()
    root = args.artifact_root.resolve()
    frozen = json.loads(PACKET.read_text())
    if args.phase:
        print(verify_phase(root, frozen, args.phase))
    elif inventory(root) != frozen:
        raise SystemExit('Offline inventory differs from the committed supplementary plan')
    else:
        print(f"Verified {frozen['maximum_new_attempts']} slots, US${frozen['maximum_peak_usd']} maximum")


if __name__ == '__main__':
    main()
