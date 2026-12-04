"""Plan, run, inspect, summarize and export bounded alias-resolution experiments."""
import argparse
import json
import os
import time
from functools import partial
from pathlib import Path

from dotenv import load_dotenv

from .artifacts import Bundle
from .demo import recorded_response
from .export import export_bundle, verify_export
from .fixtures import load_inputs
from .plan import ExperimentPlan, Pricing
from .provider import ModelSettings, invoke_deepseek
from .run_plan import RunPlan
from .retained_graph_plan import RetainedGraphPlan
from .runner import Provider, execute
from .summary import summarize


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    plan = commands.add_parser('plan', help='Create a frozen manifest without making provider calls')
    plan.add_argument('bundle', type=Path)
    plan.add_argument('--kind', choices=['demonstration', 'task_a_diagnostic', 'task_b_pilot'], default='demonstration')
    plan.add_argument('--samples', help='Comma-separated frozen input IDs; default all six')
    plan.add_argument('--model')
    plan.add_argument('--effective-model', help='Provider-resolved model/version recorded during preflight')
    plan.add_argument('--repetitions', type=int, default=3)
    plan.add_argument('--fresh', type=int)
    plan.add_argument('--max-calls', type=int)
    plan.add_argument('--pricing', type=Path, help='Dated Pricing JSON; omit when unknown')
    plan.add_argument('--authorization-reference')
    plan.add_argument('--reviewed-commit')
    benchmark = commands.add_parser('plan-benchmark', help='Freeze a Workbench Benchmark v4 draft')
    benchmark.add_argument('artifact_root', type=Path)
    benchmark.add_argument('experiment_id')
    benchmark.add_argument('--request-id', required=True)
    benchmark.add_argument('--expected-revision', type=int, required=True)
    benchmark.add_argument('--agent-design', help='Select a registered Benchmark v4 Agent Design')
    benchmark.add_argument('--retained-run-id', help='Select a verified origin in the Experiment')
    benchmark.add_argument('--exact-only', action='store_true', help='Select the graph-only diagnostic')
    benchmark.add_argument('--judge-attempt-limit', type=int)
    benchmark.add_argument('--judge-prompt-sha256')
    authorize = commands.add_parser('authorize-benchmark', help='Approve and start one frozen Benchmark v4 Run')
    authorize.add_argument('bundle', type=Path)
    authorize.add_argument('--approve-plan-sha256', required=True)
    authorize.add_argument('--invocation', required=True)
    authorize.add_argument('--task-used', type=int, required=True)
    authorize.add_argument('--task-cap', type=int, required=True)
    run = commands.add_parser('run', help='Resume attempts; live execution requires --live')
    run.add_argument('bundle', type=Path)
    run.add_argument('--live', action='store_true')
    run.add_argument('--invocation', help='Previously authorized Benchmark v4 Workbench invocation ID')
    run.add_argument('--checkpoint', type=int, help='Maximum new attempts this invocation; does not reset task budget')
    inspect = commands.add_parser('inspect')
    inspect.add_argument('bundle', type=Path)
    inspect.add_argument('--include-proof-members', action='store_true',
                         help='Include private reference quotations for formal evidence inspection')
    commands.add_parser('summarize').add_argument('bundle', type=Path)
    cost_result = commands.add_parser('benchmark-cost-result', help='Export aggregate Graph F1 and cost for Workbench')
    cost_result.add_argument('bundle', type=Path)
    cost_result.add_argument('--substituted-provider', action='store_true', help='Label usage from a provider substitute')
    historical = commands.add_parser('inspect-v3-baseline', help='Inspect the verified v3 live baseline offline')
    historical.add_argument('archive', type=Path)
    historical.add_argument('admissions', type=Path)
    historical.add_argument('--include-proof-members', action='store_true',
                            help='Include private reference quotations for formal evidence inspection')
    export = commands.add_parser('export')
    export.add_argument('bundle', type=Path)
    export.add_argument('destination', type=Path)
    args = parser.parse_args(argv)
    if args.command == 'plan':
        _plan(args)
        return
    if args.command == 'plan-benchmark':
        _plan_benchmark(args)
        return
    if args.command == 'authorize-benchmark':
        _approve_benchmark(args)
        return
    if args.command == 'inspect-v3-baseline':
        _inspect_v3_baseline(args.archive, args.admissions, include_proof_members=args.include_proof_members)
        return
    if args.command == 'benchmark-cost-result':
        from private_client_graph.workbench.benchmark_cost import benchmark_cost_result

        path = args.bundle.resolve()
        print(benchmark_cost_result(path.parent, path.name, substituted=args.substituted_provider).model_dump_json())
        return
    bundle = Bundle.open(args.bundle)
    if isinstance(bundle.plan, RunPlan) and bundle.plan.benchmark_v5_sha256:
        raise ValueError('Benchmark v5 Runs require the v5 lifecycle and owner authorization interface')
    if args.command == 'run':
        _run(bundle, args)
    elif args.command == 'inspect' or (
        args.command == 'summarize' and isinstance(bundle.plan, RunPlan) and bundle.plan.benchmark_v4_sha256
    ):
        summary = summarize(bundle, include_proof_members=getattr(args, 'include_proof_members', False))
        if isinstance(bundle.plan, RunPlan) and bundle.plan.evaluation_mode and (
                summary['benchmark_v4']['state'] == 'complete'):
            from .semantic_evidence.reporting import report_run
            canonical = report_run(bundle.path.parent, bundle.path.name)
            summary['canonical_evaluation'] = {
                key: canonical[key] for key in ('state', 'graph_f1', 'evidence_adjusted_f1', 'target_summary',
                                                'score_bounds', 'warnings', 'evaluation_hold') if key in canonical}
        print(json.dumps(summary, indent=2))
    elif args.command == 'summarize':
        with bundle.execution_lock():
            (bundle.path / 'summary.json').write_text(json.dumps(summarize(bundle), indent=2) + '\n')
        print(bundle.path / 'summary.json')
    else:
        export_bundle(bundle, args.destination)
        verify_export(args.destination)
        print(args.destination)


def _plan(args: argparse.Namespace) -> None:
    inputs = load_inputs()
    if args.samples:
        wanted = args.samples.split(',')
        if len(set(wanted)) != len(wanted) or set(wanted) - {s.sample_id for s in inputs}:
            raise ValueError('Unknown or duplicate sample selection')
        inputs = [s for s in inputs if s.sample_id in wanted]
    load_dotenv(Path('.env'))
    settings = ModelSettings(model=args.model or os.getenv('DEEPSEEK_MODEL', 'deepseek-flash'))
    plan = ExperimentPlan(
        kind=args.kind, task_id='92' if args.kind == 'task_b_pilot' else '91', inputs=inputs,
        settings=settings, effective_model=args.effective_model, repetitions=args.repetitions,
        fresh_extractions=args.fresh if args.fresh is not None else (5 if args.kind == 'task_b_pilot' else 0),
        max_calls=args.max_calls if args.max_calls is not None else (5 if args.kind == 'task_a_diagnostic' else 38),
        pricing=Pricing.model_validate_json(args.pricing.read_text()) if args.pricing else None,
        authorization_reference=args.authorization_reference, reviewed_commit=args.reviewed_commit)
    Bundle.create(args.bundle, plan)
    print(args.bundle / 'manifest.json')


def _run(bundle: Bundle, args: argparse.Namespace) -> None:
    if args.checkpoint is not None and args.checkpoint < 0:
        raise ValueError('Checkpoint must be nonnegative')
    benchmark_live = ((isinstance(bundle.plan, RunPlan) and bundle.plan.benchmark_v4_sha256
                       and bundle.plan.execution_mode == 'live') or
                      (isinstance(bundle.plan, RetainedGraphPlan) and bundle.plan.evidence_stage is not None))
    if benchmark_live or args.invocation:
        if not benchmark_live or not args.live or not args.invocation or args.checkpoint is not None:
            raise ValueError('Live Benchmark v4 requires --live and an authorized --invocation with its frozen limits')
        _run_authorized_benchmark(bundle, args.invocation)
        return
    provider: Provider
    if args.live:
        if bundle.plan.kind == 'demonstration':
            raise ValueError('Demonstration manifests cannot make live calls')
        load_dotenv(Path('.env'))
        key = os.getenv('DEEPSEEK_API_KEY')
        if not key:
            raise ValueError('DEEPSEEK_API_KEY is not configured')
        provider = partial(invoke_deepseek, api_key=key)
    else:
        provider = recorded_response
    checkpoint = args.checkpoint
    if bundle.plan.kind == 'task_b_pilot' and checkpoint is None:
        checkpoint = 6  # inspect the first matched challenge repetitions before continuing
    result = execute(bundle, provider=provider, live=args.live, max_new_attempts=checkpoint)
    print(json.dumps(result, indent=2))


def _plan_benchmark(args: argparse.Namespace) -> None:
    from private_client_graph.workbench.run_planning import freeze_run
    from private_client_graph.workbench.workspace_contracts import DraftUpdate, FreezeRun, RunConfiguration
    from private_client_graph.workbench.workspaces import read_experiment, update_draft

    root = args.artifact_root.resolve()
    workspace = read_experiment(root, args.experiment_id)
    draft = workspace.draft
    revision = args.expected_revision
    updates: dict[str, str | int | None] = {}
    if not draft.configuration.benchmark_v4_sha256:
        if not args.agent_design:
            raise ValueError('Select Benchmark v4 in the draft or specify --agent-design')
        from private_client_graph.workbench.benchmark_v4 import default_benchmark_draft

        benchmark_draft = default_benchmark_draft(root)
        if benchmark_draft is None:
            raise ValueError('Benchmark v4 private custody is unavailable')
        draft = benchmark_draft
    if args.agent_design:
        updates['agent_design_id'] = args.agent_design
        updates['agent_design_version'] = None
        updates['completeness_mode'] = None
        updates['completeness_input_ids'] = None
        updates['retained_run_id'] = args.retained_run_id
        updates['retained_experiment_id'] = args.experiment_id if args.retained_run_id else None
    elif args.retained_run_id:
        updates.update(retained_run_id=args.retained_run_id, retained_experiment_id=args.experiment_id)
    if args.exact_only:
        updates.update(evaluation_mode='exact_only', judge_attempt_limit=None, judge_prompt_sha256=None)
    if args.judge_attempt_limit is not None:
        updates['judge_attempt_limit'] = args.judge_attempt_limit
    if args.judge_prompt_sha256 is not None:
        updates['judge_prompt_sha256'] = args.judge_prompt_sha256
    if updates:
        configuration = RunConfiguration.model_validate({**draft.configuration.model_dump(), **updates})
        changed = update_draft(root, args.experiment_id, DraftUpdate(
            request_id=args.request_id, expected_revision=revision, configuration=configuration))
        revision = changed.revision
    frozen = freeze_run(root, args.experiment_id, FreezeRun(request_id=args.request_id, expected_revision=revision))
    print(frozen.model_dump_json(indent=2))


def _approve_benchmark(args: argparse.Namespace) -> None:
    from private_client_graph.workbench.execution_contracts import Command, LiveApproval
    from private_client_graph.workbench.planning import open_executable
    from private_client_graph.workbench.supervisor import start

    path = args.bundle.resolve()
    _, frozen = open_executable(path.parent, path.name)
    if frozen.preview.total_call_maximum is None or args.approve_plan_sha256 != frozen.digest:
        raise ValueError('Approval requires the exact frozen Benchmark proposal digest')
    load_dotenv(Path('.env'))
    approval = LiveApproval(request_id=args.invocation, plan_digest=frozen.digest, approved=True,
        task_id=frozen.task_id, expected_task_usage=args.task_used, expected_task_cap=args.task_cap,
        task_cap=frozen.preview.proposal.task_call_cap)
    current = start(path.parent, path.name, Command(request_id=approval.request_id, plan_digest=frozen.digest),
                    approval=approval, origin='local-cli')
    _wait_for_run(path.parent, path.name, current)


def _run_authorized_benchmark(bundle: Bundle, invocation: str) -> None:
    # Use the Workbench's command, worker and lifecycle gates for the same frozen Run.
    from .live_accounting import read_run_authorization
    from private_client_graph.workbench.execution_contracts import Command
    from private_client_graph.workbench.workspace_execution import start_run

    authority = read_run_authorization(bundle, invocation)
    load_dotenv(Path('.env'))
    if not os.getenv('DEEPSEEK_API_KEY'):
        raise ValueError('DEEPSEEK_API_KEY is not configured')
    root, identity = bundle.path.parent, bundle.path.name
    command = Command(request_id=invocation, plan_digest=authority['plan_digest'])
    current = start_run(root, identity, command, continuation=authority['request']['continuation'],
                        origin=authority['origin'])
    _wait_for_run(root, identity, current)


def _wait_for_run(root, identity, current) -> None:
    from private_client_graph.workbench.supervisor import status

    while current.active_plan_id == identity:
        time.sleep(0.5)
        current = status(root, identity)
    print(current.model_dump_json(indent=2))


def _inspect_v3_baseline(archive: Path, admissions: Path, *, include_proof_members: bool) -> None:
    from dataclasses import asdict
    from benchmark_v3.retained_evaluation import verify_first_live_baseline
    from .evidence_quality import report_evidence_quality

    baseline = verify_first_live_baseline(archive, admissions)
    protocol = baseline.protocol
    report = report_evidence_quality(protocol, baseline.planned, baseline.original_results)
    print(json.dumps({
        'schema_version': 1, 'suite': 'pcg-benchmark-v3',
        'archive_inventory_sha256': protocol.run_artifact_sha256,
        'qualified_protocol': {'scope': asdict(protocol.scope), 'cohort': asdict(protocol.cohort)},
        'quality': report.quality.model_dump(mode='json'),
        **({'joint_only_targets': [target.report() for target in report.joint_targets]}
           if include_proof_members else {}),
    }, indent=2))
