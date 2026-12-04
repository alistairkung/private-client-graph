"""Private, local command line for the Benchmark v5 Research Coordinator."""

import argparse
from functools import partial
import json
import os
from pathlib import Path
import subprocess

import httpx
import yaml

from private_client_graph.research.benchmark_v5.__main__ import RequestLoader
from private_client_graph.research.benchmark_v5.evidence_resources import CaseOpenRouter
from private_client_graph.research.benchmark_v5.providers import OpenRouter
from private_client_graph.research.evidence_stage import AGENT_OUTPUT_LIMIT
from private_client_graph.research.provider import invoke_deepseek

from .agent import run_study
from .authority import REPOSITORY, StudySpec, authorize_study, open_grant, preview_study
from .rsi_implementation import ImplementationTransport
from .rsi_live_graphs import LiveGraphTransport
from .study import cancel_study, study_status, verify_study


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('runs/coordinator'))
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('preflight').add_argument('spec', type=Path)
    authorize = commands.add_parser('authorize')
    authorize.add_argument('spec', type=Path)
    authorize.add_argument('--approve-digest', required=True)
    authorize.add_argument('--approval-reference', required=True)
    for name in ('run', 'status', 'verify', 'cancel'):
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
        else:
            _clean_checkout()
            plan = authorize_study(args.root, spec, approved_digest=args.approve_digest,
                                   approval_reference=args.approval_reference)
        return {'digest': plan.digest, **plan.model_dump(mode='json')}
    if args.action == 'status':
        return study_status(args.root)
    if args.action == 'verify':
        return verify_study(args.root)
    if args.action == 'cancel':
        cancel_study(args.root)
        return study_status(args.root)
    _clean_checkout()
    plan, _ = open_grant(args.root)
    router_key = os.environ.get('OPENROUTER_API_KEY', '')
    deepseek_key = os.environ.get('DEEPSEEK_API_KEY', '')
    if not router_key or not deepseek_key:
        raise ValueError('Authorized execution requires OpenRouter and DeepSeek credentials')
    fixed = plan.spec.rsi_study is not None and plan.spec.rsi_study.live is not None
    with httpx.Client(transport=httpx.HTTPTransport(retries=0, trust_env=False), trust_env=False) as client:
        transport = ImplementationTransport(client, deepseek_key) if fixed or plan.spec.rsi_implementation else None
        live_graphs = LiveGraphTransport(client, deepseek_key) if fixed else None
        return run_study(args.root, reason=OpenRouter(router_key),
                         case_provider=_disabled_case_generation if fixed else CaseOpenRouter(router_key),
                         candidate=partial(invoke_deepseek, api_key=deepseek_key, max_output_tokens=AGENT_OUTPUT_LIMIT),
                         api_key=deepseek_key, rsi_transport=transport, rsi_graphs=live_graphs)


def _disabled_case_generation(_):
    raise ValueError('The live fixed-benchmark grant has no Case Generation authority')


def _clean_checkout() -> None:
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=REPOSITORY, text=True).strip():
        raise ValueError('Live Coordinator execution requires a clean reviewed checkout')


if __name__ == '__main__':
    main()
