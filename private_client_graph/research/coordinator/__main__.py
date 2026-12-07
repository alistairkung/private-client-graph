"""Private, local command line for the Benchmark v5 Research Coordinator."""

import argparse
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys

import httpx
from dotenv import dotenv_values
import yaml

from private_client_graph.research.benchmark_v5.__main__ import RequestLoader
from private_client_graph.research.benchmark_v5.evidence_resources import CaseOpenRouter
from private_client_graph.research.benchmark_v5.providers import OpenRouter
from private_client_graph.research.evidence_stage import AGENT_OUTPUT_LIMIT
from private_client_graph.research.provider import invoke_deepseek

from .agent import run_study
from ..provider_funding import FinancialCapacityExceeded, funding_status, rolling_funding
from .authority import (
    REPOSITORY, RSI_IMPLEMENTATION, CapacityError, StudyPlan, StudySpec, _require_dispatch, arh_operation_status,
    authorize_study, dispatch_deadline, open_grant, study_ledger,
    preview_study, verify_study_inputs,
)
from .deepseek_reasoning import DeepSeekReasoning
from .rsi_implementation import ImplementationTransport, coding_status
from .rsi_live_graphs import LiveGraphTransport
from .study import cancel_study, implementation_jobs, investigation_jobs, study_directory, study_status, verify_study


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('runs/coordinator'))
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('preflight').add_argument('spec', type=Path)
    authorize = commands.add_parser('authorize')
    authorize.add_argument('spec', type=Path)
    authorize.add_argument('--approve-digest', required=True)
    authorize.add_argument('--approval-reference', required=True)
    for name in ('run', 'resume'):
        commands.add_parser(name).add_argument('--env-file', type=Path, default=REPOSITORY / '.env')
    for name in ('status', 'verify', 'cancel'):
        commands.add_parser(name)
    args = parser.parse_args()
    try:
        result = _dispatch(args)
    except (OSError, ValueError) as error:
        parser.exit(2, f'Research Coordinator: {error}\n')
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _dispatch(args: argparse.Namespace) -> dict:
    if args.action in ('preflight', 'authorize'):
        spec = StudySpec.model_validate(yaml.load(args.spec.read_text(), Loader=RequestLoader))
        if args.action == 'preflight':
            plan = preview_study(spec)
            policy = plan.spec.rsi_study
            standalone = spec.standalone_execution
            if (spec.coding_only_root or spec.rolling_funding or (standalone and standalone.continuation)
                    or (policy and policy.live and (policy.live.confirmed_execution or policy.live.campaign))):
                verify_study_inputs(args.root, plan)
        else:
            _clean_checkout()
            plan = authorize_study(args.root, spec, approved_digest=args.approve_digest,
                                   approval_reference=args.approval_reference)
        return {'digest': plan.digest, **plan.model_dump(mode='json')}
    if args.action == 'status':
        return _operator_status(args.root, study_status(args.root))
    if args.action == 'verify':
        return verify_study(args.root)
    if args.action == 'cancel':
        cancel_study(args.root)
        return _operator_status(args.root, study_status(args.root))
    _clean_checkout()
    plan, _ = open_grant(args.root)
    resume = args.action == 'resume'
    if resume and not plan.spec.uses_langgraph:
        raise ValueError('Use run to continue a native study')
    env_file = getattr(args, 'env_file', REPOSITORY / '.env').expanduser().absolute()
    candidate_policy = plan.spec.rsi_study or plan.spec.rsi_implementation
    if candidate_policy is not None:
        repositories = [candidate_policy.repository.resolve()]
        policy = plan.spec.rsi_study
        if policy and policy.live and policy.live.retained_measurements:
            repositories.extend(item.repository for item in policy.live.retained_measurements.attempts)
        if any(path.is_relative_to(repository) for path in (env_file, env_file.resolve()) for repository in repositories):
            raise ValueError('Provider credentials must stay outside the candidate checkout')
    router_key, deepseek_key = _provider_keys(env_file)

    def check_dispatch() -> None:
        try:
            _require_dispatch(args.root, study_ledger(args.root), plan)
        except CapacityError as error:
            raise FinancialCapacityExceeded(str(error)) from error

    metadata_key = (dotenv_values(env_file, interpolate=False).get('OPENROUTER_MANAGEMENT_API_KEY') or ''
                    if plan.spec.rolling_funding else '')
    with rolling_funding(args.root, plan.spec.rolling_funding, openrouter=router_key, deepseek=deepseek_key,
                         management_key=metadata_key, check_dispatch=check_dispatch):
        return _run_authorized(args.root, plan, router_key, deepseek_key, resume)


def _run_authorized(root: Path, plan: StudyPlan, router_key: str, deepseek_key: str, resume: bool) -> dict:
    if plan.spec.precommitment:
        if not router_key:
            raise ValueError('The precommitment checkpoint requires its authorized OpenRouter credential')
        status = run_study(root, reason=OpenRouter(router_key), case_provider=_disabled_checkpoint_dispatch,
                           candidate=_disabled_checkpoint_dispatch, resume=resume)
        return _operator_status(root, status) if plan.spec.uses_langgraph else status
    fixed = plan.spec.rsi_study is not None and plan.spec.rsi_study.live is not None
    retained = bool(fixed and plan.spec.rsi_study and plan.spec.rsi_study.live
                    and plan.spec.rsi_study.live.retained_measurements)
    direct_reasoning = plan.reasoning_provider == 'deepseek' or plan.spec.coding_only_root
    coding = plan.spec.rsi_study
    frontier_coding = coding is not None and coding.uses_frontier_coding
    if not deepseek_key or (not router_key and (
            frontier_coding or not (plan.spec.coding_only_root or direct_reasoning and fixed))):
        raise ValueError('Authorized execution requires credentials for each enabled provider')
    with httpx.Client(transport=httpx.HTTPTransport(retries=0, trust_env=False), trust_env=False) as client:
        transport = (ImplementationTransport(client, deepseek_key, openrouter_key=router_key)
                     if (fixed and not retained) or plan.spec.rsi_implementation else None)
        live_graphs = LiveGraphTransport(client, deepseek_key) if fixed else None
        reason = DeepSeekReasoning(client, deepseek_key) if direct_reasoning else OpenRouter(router_key)
        status = run_study(root, reason=reason,
                         case_provider=_disabled_case_generation if fixed or plan.spec.coding_only_root else CaseOpenRouter(router_key),
                         candidate=partial(invoke_deepseek, api_key=deepseek_key, max_output_tokens=AGENT_OUTPUT_LIMIT),
                         api_key=deepseek_key, rsi_transport=transport, rsi_graphs=live_graphs,
                         candidate_diff_review=_review_admitted_diff if sys.stdin.isatty() else None,
                         resume=resume)
    return _operator_status(root, status)


def _operator_status(root: Path, status: dict) -> dict:
    plan, _ = open_grant(root)
    if plan.spec.rolling_funding:
        status['funding'] = funding_status(plan.spec.rolling_funding, root)
    if plan.spec.coding_only_root:
        status['coding'] = coding_status(root, study_directory(root), plan, RSI_IMPLEMENTATION)
        status['dispatch_deadline'] = dispatch_deadline(root, plan).isoformat()
    elif plan.spec.arh_runner == 'langgraph':
        from .arh_workflow import workflow_status as arh_status

        status['workflow'] = arh_status(study_directory(root), plan, status['terminal'])
        status['workflow']['dispatch_deadline'] = dispatch_deadline(root, plan).isoformat()
        status['workflow']['round_id'] = next(iter(status['rounds']), None)
        status['workflow']['operations'] = arh_operation_status(root)
    elif plan.spec.rsi_runner == 'langgraph':
        from .rsi_workflow import workflow_status

        directory = study_directory(root)
        workflow = workflow_status(root, plan.digest, plan.spec.attempts)
        workflow['dispatch_deadline'] = dispatch_deadline(root, plan).isoformat()
        workflow['coding'] = [coding_status(root, directory, plan, key) for key in implementation_jobs(directory)
                              if (directory / key / 'authority.json').exists()]
        policy = plan.spec.rsi_study
        if policy and policy.collaboration:
            workflow['architecture_inquiries'] = [
                coding_status(root, directory, plan, key) for key in investigation_jobs(directory)
                if (directory / key / 'authority.json').exists()
            ]
        status['workflow'] = workflow
    return status


def _review_admitted_diff(repository: Path, parent: str, candidate: str) -> bool:
    patch = subprocess.check_output(['git', '-C', str(repository), 'diff', '--no-ext-diff', '--no-textconv',
                                     '--no-color', parent, candidate, '--'], encoding='utf-8', errors='backslashreplace')
    visible = ''.join(char if char.isprintable() or char in '\n\t' else ascii(char)[1:-1] for char in patch)
    print(visible, file=sys.stderr)
    print(f'Enter {candidate} to approve this independently admitted diff for paired Evaluation.', file=sys.stderr, flush=True)
    return bool(patch) and sys.stdin.readline().strip() == candidate


def _provider_keys(env_file: Path) -> tuple[str, str]:
    """Load credentials into the trusted launcher without changing the process environment."""
    values = dotenv_values(env_file, interpolate=False)
    router_key = (os.environ.get('OPENROUTER_API_KEY') or values.get('OPENROUTER_API_KEY')
                  or values.get('OPENROUTER_SECRET_KEY') or values.get('OPEN_ROUTER_SECRET_KEY') or '')
    deepseek_key = os.environ.get('DEEPSEEK_API_KEY') or values.get('DEEPSEEK_API_KEY') or ''
    return router_key.strip(), deepseek_key.strip()


def _disabled_case_generation(_):
    raise ValueError('The live fixed-benchmark grant has no Case Generation authority')


def _disabled_checkpoint_dispatch(_):
    raise ValueError('The precommitment checkpoint has no native dispatch authority')


def _clean_checkout() -> None:
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=REPOSITORY, text=True).strip():
        raise ValueError('Live Coordinator execution requires a clean reviewed checkout')


if __name__ == '__main__':
    main()
