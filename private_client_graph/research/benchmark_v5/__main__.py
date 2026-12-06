"""Private local Benchmark v5 commissioning, discovery, and verification commands."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import yaml

from ..provider_funding import WalletPolicy, funds_for, rolling_funding
from .batch import (BatchRequest, batch_result, batch_status, cancel_batch, continue_batch,
                    preflight_batch, submit_batch, verify_batch)
from .case import (cancel_case, case_result, case_status, continue_case, preflight_case,
                   submit_case, verify_case)
from .contracts import CaseCriterion, CaseRequest, Qualification, preferred_qualification
from .comparison import ComparisonPlan, compare_runs, freeze_comparison
from .evaluation import (
    EvaluationRequest, cancel_evaluation, continue_evaluation, discover_designs, evaluation_result,
    evaluation_status, preflight_evaluation, run_authorized_evaluation, submit_evaluation, _open_verified,
)
from .evaluation_interface import V4Plan, preflight_benchmark, submit_v4, verify_benchmark_evaluation
from .providers import OpenRouter, ProviderResponse
from .snapshot import (
    SnapshotSelection, discover_snapshots, inspect_snapshot, pin_portfolio, publish_snapshot, release_snapshot, verify_snapshot,
)
from .storage import LiveAuthority, private_root


class RequestLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = {}
        for key, value in node.value:
            name = self.construct_object(key, deep=deep)
            if name in mapping:
                raise ValueError(f'Duplicate YAML key: {name}')
            mapping[name] = self.construct_object(value, deep=deep)
        return mapping


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(os.environ.get('PCG_RESEARCH_ARTIFACTS', 'runs/research')))
    parser.add_argument('--rolling-funding', type=Path)
    subs = parser.add_subparsers(dest='action', required=True)
    subs.add_parser('discover')
    subs.add_parser('designs')
    snapshots = subs.add_parser('snapshots')
    snapshots.add_argument('--owner-reference')
    portfolio = subs.add_parser('pin-portfolio')
    portfolio.add_argument('--owner-reference')
    for action in ('preflight', 'submit', 'interactive', 'continue', '_worker'):
        command = subs.add_parser(action)
        command.add_argument('--kind', choices=('case', 'batch'), default='case')
        if action in ('preflight', 'submit'):
            command.add_argument('request', type=Path)
        if action == 'interactive':
            command.add_argument('--save', type=Path)
        if action in ('submit', 'interactive'):
            command.add_argument('--request-key', default=None)
            command.add_argument('--approve-digest')
            command.add_argument('--approval-reference')
            command.add_argument('--task-cap', type=int)
        if action in ('continue', '_worker'):
            command.add_argument('identity')
        if action != 'preflight':
            command.add_argument('--owner-reference')
            command.add_argument('--recorded', type=Path)
            command.add_argument('--wait', action='store_true')
    for action in ('status', 'result', 'cancel', 'verify'):
        command = subs.add_parser(action)
        command.add_argument('identity')
        command.add_argument('--kind', choices=('case', 'batch', 'snapshot', 'evaluation'), default='case')
        command.add_argument('--owner-reference')
    command = subs.add_parser('publish')
    command.add_argument('selection', type=Path)
    command.add_argument('--owner-reference')
    command.add_argument('--v4-custody', type=Path)
    for action in ('evaluation-preflight', 'evaluation-submit'):
        command = subs.add_parser(action)
        command.add_argument('request', type=Path)
        command.add_argument('--request-key')
        command.add_argument('--approve-digest')
        command.add_argument('--approval-reference')
        command.add_argument('--task-cap', type=int)
        command.add_argument('--comparison')
        command.add_argument('--owner-reference')
    command = subs.add_parser('evaluation-continue')
    command.add_argument('identity')
    command.add_argument('--owner-reference')
    command.add_argument('--recorded', type=Path)
    command.add_argument('--max-new-graph-attempts', type=int)
    command = subs.add_parser('comparison-plan')
    command.add_argument('request', type=Path)
    command.add_argument('--owner-reference')
    command = subs.add_parser('compare')
    command.add_argument('incumbent')
    command.add_argument('candidate')
    command.add_argument('--owner-reference')
    command = subs.add_parser('inspect')
    command.add_argument('identity')
    command.add_argument('--owner-reference')
    command = subs.add_parser('release')
    command.add_argument('identity')
    command.add_argument('--owner-reference', required=True)
    args = parser.parse_args(argv)
    try:
        path = args.rolling_funding
        policy = WalletPolicy.model_validate(_yaml(path)) if path else None
        with rolling_funding(args.root, policy, openrouter=os.environ.get('OPENROUTER_API_KEY', ''),
                             deepseek=os.environ.get('DEEPSEEK_API_KEY', '')):
            if policy and args.action in ('submit', 'interactive', 'evaluation-submit'):
                funds_for(args.root)
            answer = _dispatch(args)
    except (OSError, ValueError) as error:
        parser.exit(2, f'Benchmark v5: {error}\n')
    if answer is not None:
        _print(answer)


def _dispatch(args):
    root = args.root
    if args.action == 'discover':
        return {'case': CaseRequest.model_json_schema(), 'batch': BatchRequest.model_json_schema(),
                'qualification': {'single_family': Qualification().model_dump(mode='json'),
                                  'heterogeneous': preferred_qualification().model_dump(mode='json')}}
    if args.action == 'designs':
        return discover_designs()
    if args.action == 'snapshots':
        return [{'digest': snapshot.digest, 'selection': snapshot.selection.model_dump(mode='json'),
                 'cases': len(snapshot.roster)}
                for snapshot in discover_snapshots(root, owner_reference=args.owner_reference)]
    if args.action == 'pin-portfolio':
        portfolio = pin_portfolio(root, owner_reference=args.owner_reference)
        return {'digest': portfolio.digest, **portfolio.model_dump(mode='json')}
    if args.action == 'publish':
        snapshot = publish_snapshot(root, SnapshotSelection.model_validate(_yaml(args.selection)),
                                    owner_reference=args.owner_reference, v4_custody=getattr(args, 'v4_custody', None))
        return {'digest': snapshot.digest, **snapshot.model_dump(mode='json')}
    if args.action in ('evaluation-preflight', 'evaluation-submit', 'evaluation-continue'):
        return _evaluation(args)
    if args.action == 'comparison-plan':
        plan = ComparisonPlan.model_validate(_yaml(args.request))
        return {'comparison_digest': freeze_comparison(root, plan, owner_reference=args.owner_reference)}
    if args.action == 'compare':
        return compare_runs(root, args.incumbent, args.candidate, owner_reference=args.owner_reference)
    if args.action == 'inspect':
        return inspect_snapshot(root, args.identity, owner_reference=args.owner_reference)
    if args.action == 'release':
        return release_snapshot(root, args.identity, owner_reference=args.owner_reference)
    if args.action in ('status', 'result', 'cancel', 'verify'):
        return _retained(args)
    if args.action in ('continue', '_worker'):
        return _launch(args, args.identity, in_worker=args.action == '_worker')

    batch = args.kind == 'batch'
    request = _interactive(batch) if args.action == 'interactive' else _yaml(args.request)
    plan = (preflight_batch(BatchRequest.model_validate(request)) if batch else
            preflight_case(CaseRequest.model_validate(request)))
    preview = {'digest': plan.digest, **plan.model_dump(mode='json')}
    if args.action == 'preflight':
        return preview
    if args.action == 'interactive':
        if args.save:
            with args.save.open('x') as stream:
                yaml.safe_dump(request, stream, sort_keys=False)
        _print(preview)
        if input('Authorize and submit this plan? [y/N] ').strip().lower() != 'y':
            return None
        if not args.recorded:
            args.approve_digest = plan.digest
            args.approval_reference = input('Owner approval reference: ').strip()
            args.task_cap = int(input('Shared task attempt cap: '))
    authority = _authority(args, plan.digest)
    submit = submit_batch if batch else submit_case
    identity = submit(root, plan, request_key=args.request_key or uuid4().hex, authority=authority)
    if authority and (request['template'].get('visibility') if batch else request.get('visibility')) == 'untouched':
        args.owner_reference = authority.approval_reference
    return _launch(args, identity)


def _evaluation(args):
    if args.action == 'evaluation-continue':
        _, plan, _ = _open_verified(args.root, args.identity, owner_reference=args.owner_reference)
        if plan.run.protected_rsi_graph is not None:
            raise ValueError('Protected RSI Evaluation requires the trusted substituted judge entry point')
        if args.recorded:
            from private_client_graph.research.provider import ModelResponse
            if plan.request.execution_mode != 'recorded':
                raise ValueError('Recorded CLI transport requires a recorded evaluation Run')
            data = json.loads(args.recorded.read_text())
            return continue_evaluation(args.root, args.identity,
                                       lambda packet: ModelResponse.model_validate(data[packet.stage]),
                                       owner_reference=args.owner_reference,
                                       max_new_graph_attempts=args.max_new_graph_attempts)
        return run_authorized_evaluation(args.root, args.identity, os.environ.get('DEEPSEEK_API_KEY', ''),
                                         owner_reference=args.owner_reference,
                                         max_new_graph_attempts=args.max_new_graph_attempts)
    data = _yaml(args.request)
    if isinstance(data, dict) and 'benchmark' in data:
        from pydantic import TypeAdapter
        from .evaluation_interface import BenchmarkRequest
        plan = preflight_benchmark(args.root, TypeAdapter(BenchmarkRequest).validate_python(data),
                                   owner_reference=args.owner_reference)
    else:
        plan = preflight_evaluation(args.root, EvaluationRequest.model_validate(data),
                                    owner_reference=args.owner_reference)
    if args.action == 'evaluation-preflight':
        return {'digest': plan.digest, **plan.model_dump(mode='json')}
    if isinstance(plan, V4Plan):
        native = submit_v4(args.root, plan, request_key=args.request_key or uuid4().hex)
        return {'run_id': native.id, 'native_plan_digest': native.digest}
    if plan.request.execution_mode == 'live':
        if (args.approve_digest != plan.digest or not args.approval_reference
                or args.task_cap != plan.request.task_cap):
            raise ValueError('Live evaluation requires the exact approved plan and shared task cap')
        authority = LiveAuthority(plan_digest=plan.digest, task_cap=args.task_cap,
                                  approval_reference=args.approval_reference)
    else:
        authority = None
    return {'run_id': submit_evaluation(args.root, plan, request_key=args.request_key or uuid4().hex,
                                       comparison=args.comparison, authority=authority,
                                       owner_reference=args.owner_reference)}


def _authority(args, digest):
    if args.recorded:
        if args.approve_digest or args.approval_reference or args.task_cap:
            raise ValueError('Recorded execution cannot receive live authority')
        return None
    if args.approve_digest != digest or not args.approval_reference or not args.task_cap:
        raise ValueError('Live submission requires the exact approved digest, owner reference and task cap')
    return LiveAuthority(plan_digest=digest, task_cap=args.task_cap, approval_reference=args.approval_reference)


def _launch(args, identity, *, in_worker=False):
    root = private_root(args.root)
    run = continue_batch if args.kind == 'batch' else continue_case
    if in_worker or args.wait:
        return run(root, identity, _provider(args.recorded), owner_reference=args.owner_reference)
    directory = root / 'v5-worker-logs'
    directory.mkdir(mode=0o700, exist_ok=True)
    command = [sys.executable, '-m', __package__, '--root', str(root)]
    if args.rolling_funding:
        command += ['--rolling-funding', str(args.rolling_funding.resolve())]
    command += ['_worker', '--kind', args.kind, identity]
    if args.recorded:
        command += ['--recorded', str(args.recorded.resolve())]
    if args.owner_reference:
        command += ['--owner-reference', args.owner_reference]
    from pydantic import TypeAdapter
    from .contracts import Key
    identity = TypeAdapter(Key).validate_python(identity)
    with (directory / f'{identity}.log').open('ab') as log:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    return {'execution_id': identity, 'kind': args.kind, 'worker_pid': process.pid}


def _retained(args):
    operations = {
        'case': {'status': case_status, 'result': case_result, 'cancel': cancel_case, 'verify': verify_case},
        'batch': {'status': batch_status, 'result': batch_result, 'cancel': cancel_batch, 'verify': verify_batch},
        'snapshot': {'verify': verify_snapshot},
        'evaluation': {'status': evaluation_status, 'result': evaluation_result,
                       'cancel': cancel_evaluation, 'verify': verify_benchmark_evaluation},
    }
    operation = operations[args.kind].get(args.action)
    if not operation:
        raise ValueError('Operation is unavailable for this artifact')
    return operation(args.root, args.identity, owner_reference=args.owner_reference)


def _provider(path):
    if path is None:
        return OpenRouter(os.environ.get('OPENROUTER_API_KEY', ''))
    data = json.loads(path.read_text())

    def recorded(packet):
        if packet.stage not in data:
            raise ValueError('No recorded response for stage')
        return ProviderResponse.model_validate(data[packet.stage])

    return recorded


def _interactive(batch):
    schema = CaseCriterion.model_json_schema()
    units = ', '.join(schema['properties']['unit']['enum'])
    objective_schema = CaseRequest.model_json_schema()['properties']['objective']
    objectives = ', '.join(objective_schema['enum'])
    default_objective = objective_schema['default']
    objective = input(f'Commissioning objective ({objectives}) [{default_objective}]: ').strip() or default_objective
    brief = input('Documentary brief (blank for exploratory): ').strip()
    preferences = input('Generation preferences (optional): ').strip()
    question = input('Research question (optional): ').strip()
    case = {'objective': objective, 'documentary_brief': brief or None,
            'preferences': [preferences] if preferences else []}
    if question:
        case['hypothesis'] = {'question': question, 'capability': input('Capability: ').strip()}
    criteria = input(f'Case criteria as JSON array ({units}) [none]: ').strip()
    profile = input('Qualification profile [heterogeneous, single-family or YAML path]: ').strip()
    limits = input('Resource limits as a JSON object [defaults]: ').strip()
    if criteria:
        case['criteria'] = json.loads(criteria)
    if profile in ('', 'heterogeneous'):
        case['qualification'] = preferred_qualification().model_dump(mode='json')
    elif profile != 'single-family':
        case['qualification'] = _yaml(Path(profile))
    if limits:
        case['limits'] = json.loads(limits)
    if batch:
        return {'template': case, 'max_cases': int(input('Maximum Matter attempts: ')),
                'goals': json.loads(input('Typed batch goals as JSON array: '))}
    return case


def _yaml(path):
    return yaml.load(path.read_text(), Loader=RequestLoader)


def _print(value):
    print(json.dumps(value.model_dump(mode='json') if hasattr(value, 'model_dump') else value,
                     ensure_ascii=False, indent=2, default=str))


if __name__ == '__main__':
    main()
