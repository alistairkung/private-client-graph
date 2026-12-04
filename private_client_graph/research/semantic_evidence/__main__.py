"""Plan, execute and report ground-truth-aligned Semantic Evidence."""
import argparse
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from private_client_graph.research.evidence_stage import RELIABILITY_POLICY

from .assessment import MAX_USD, PRICING, execute, open_plan, prepare, prepare_overflow, upper_cost, frozen_rates
from .comparison import compare_reports
from .reporting import report, report_run
from .store import entry, initialize, require, task_root


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    plan = commands.add_parser('plan', help='Freeze a Workbench Run assessment offline')
    plan.add_argument('artifact_root', type=Path)
    plan.add_argument('run_id')
    plan.add_argument('--overflow', action='store_true', help='Freeze additional authority for an existing inventory hold')
    plan.add_argument('--reuse-from', action='append', default=[], metavar='RUN_ID')
    plan.add_argument('--historical-plan-sha256', help='Import the sealed v1 inputs and preserve their judge prompt')
    plan.add_argument('--peak-rates', nargs=2, type=Decimal, metavar=('INPUT', 'OUTPUT'), required=True)
    plan.add_argument('--usd-ceiling', type=Decimal, default=MAX_USD)
    plan.add_argument('--task-call-ceiling', type=int, required=True)
    commands.add_parser('initialize-task', help='Provision the shared Semantic Evidence ledger with zero authority'
                        ).add_argument('artifact_root', type=Path)
    run = commands.add_parser('run', help='Dispatch only the explicitly approved assessment')
    run.add_argument('directory', type=Path)
    run.add_argument('--approve-plan-sha256', required=True)
    run.add_argument('--approval-reference', required=True)
    run.add_argument('--verified-peak-rates', type=Decimal, nargs=2, metavar=('INPUT', 'OUTPUT'), required=True)
    read = commands.add_parser('report', help='Regenerate a PCG Evaluation report offline')
    read.add_argument('directory', type=Path)
    read.add_argument('--run-id', help='Read a Benchmark v4 Run using the given artifact root')
    read.add_argument('--supplementary', action='store_true', help='Read the supplementary pair assessment by Run ID')
    read.add_argument('--legacy-pair-v2', action='store_true', help='Read the original supplementary pair-v2 projection')
    comparison = commands.add_parser('compare', help='Compare two Workbench Run assessments offline')
    comparison.add_argument('artifact_root', type=Path)
    comparison.add_argument('left')
    comparison.add_argument('right')
    comparison.add_argument('--supplementary', action='store_true', help='Read both supplementary pair assessments')
    comparison.add_argument('--legacy-pair-v2', action='store_true', help='Read the original supplementary pair-v2 projections')
    args = parser.parse_args()

    if args.command == 'plan':
        _plan(args)
    elif args.command == 'initialize-task':
        print(initialize(args.artifact_root)['task_id'])
    elif args.command == 'run':
        input_rate, output_rate = args.verified_peak_rates
        execute(args.directory, approved_digest=args.approve_plan_sha256, approval_reference=args.approval_reference,
                verified_rates=(input_rate, output_rate), api_key=os.getenv('DEEPSEEK_API_KEY', ''))
    else:
        if args.legacy_pair_v2 and not args.supplementary:
            parser.error('--legacy-pair-v2 requires --supplementary')
        if args.command == 'compare':
            result = compare_reports(*(report_run(args.artifact_root, run_id, supplementary=args.supplementary,
                                                  legacy_pair=args.legacy_pair_v2) for run_id in (args.left, args.right)))
        elif args.run_id:
            result = report_run(args.directory, args.run_id, supplementary=args.supplementary,
                                legacy_pair=args.legacy_pair_v2)
        else:
            if args.supplementary:
                parser.error('--supplementary requires --run-id when reporting by artifact root')
            result = report(args.directory)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))


def _plan(args: argparse.Namespace) -> None:
    root = args.artifact_root.resolve()
    directory = entry(root, args.run_id, supplementary=True, reliability=True)
    input_rate, output_rate = args.peak_rates
    pricing = PRICING.model_copy(update={'input_per_million': float(input_rate),
        'output_per_million': float(output_rate), 'retrieved_at': datetime.now(timezone.utc).date().isoformat()})
    donors = [require(root, run_id, supplementary=True) for run_id in args.reuse_from]
    directory.parent.mkdir(mode=0o700, exist_ok=True)
    if args.overflow:
        if args.reuse_from or args.historical_plan_sha256:
            raise ValueError('A held inventory already commits its donors and reference')
        digest = prepare_overflow(root / args.run_id, directory, task_root=task_root(root),
                                  task_call_ceiling=args.task_call_ceiling, max_usd=args.usd_ceiling,
                                  rates=(input_rate, output_rate))
    else:
        digest = prepare(root / args.run_id, directory, task_root=task_root(root), task_call_ceiling=args.task_call_ceiling,
                         donors=donors, pricing=pricing, max_usd=args.usd_ceiling,
                         historical_plan_sha256=args.historical_plan_sha256, reliability_policy=RELIABILITY_POLICY)
    plan, _, _ = open_plan(directory)
    print(json.dumps({'directory': str(directory), 'plan_sha256': digest, 'maximum_paid_attempts': plan.max_calls,
        'reused_judgments': len(plan.reused), 'usd_ceiling': str(plan.max_usd),
        'carried_failures': len(plan.carried_failures), 'reliability_policy': plan.reliability_policy,
        'task_call_ceiling': plan.task_limit,
        'maximum_estimated_peak_usd': str(upper_cost(plan, frozen_rates(plan)))}, indent=2))


if __name__ == '__main__':
    main()
