"""Owner-only CLI for the first live implementation and exact evaluation pilot."""
import argparse
from pathlib import Path
import json

from dotenv import dotenv_values
import httpx

from private_client_graph.research.provider_funding import WalletPolicy, funds_for, rolling_funding
from private_client_graph.research.artifacts import write_json_once
from private_client_graph.research.retained_inputs import value_digest

from .contracts import ImplementationRequest, Resources
from .deepseek_relay import DeepSeekRelay, constrained_request
from .execution import Admission, EvaluationRequest
from .git_store import git
from .implementation import implement, private_root
from .live_authority import Approval, BASELINE, IMAGE, LiveLedger, LivePlan, Phase, maximum_usd, runtime_commitments
from .live_contract import check_retry_contract
from .registry import register_baseline, register_implementation
from .sandbox import resolve_image

_TREE = '96bde442f17f70f80d7b0a51cdc36da071cbcf81'


def _request(intervention: str) -> ImplementationRequest:
    return ImplementationRequest(
        parent=BASELINE, intervention=intervention, allowed_paths=('private_client_graph/candidate.py',),
        acceptance=('Retry exactly once after a valid empty first result over the same ordered Sources.',
                    'Keep the nonempty first result and use one call when it is available.',
                    'Keep original parse failures and the canonical output contract.',
                    'Use the offline tests and summarize the change.'),
        model='rsi/deepseek-v4-pro', resources=Resources(seconds=600, substituted_calls=0),
    )


def prepare(repository: Path, custody: Path, snapshot: str, request: ImplementationRequest) -> LivePlan:
    from private_client_graph.research.benchmark_v5.snapshot import load_cases, verify_snapshot
    from .evaluation_v5 import _verify_evaluator_revision

    _verify_evaluator_revision()
    if resolve_image(f'sha256:{IMAGE}') != f'sha256:{IMAGE}':
        raise ValueError('The immutable OpenCode 1.19.6 image must be available locally')
    if git(repository, 'rev-list', '--parents', '-n', '1', 'HEAD').decode().strip() != BASELINE:
        raise ValueError('Start from a fresh isolated baseline checkout')
    if git(repository, 'rev-parse', 'HEAD^{tree}').decode().strip() != _TREE:
        raise ValueError('Baseline tree differs from the sealed root')
    if git(repository, 'remote') or git(repository, 'for-each-ref') or git(repository, 'status', '--porcelain'):
        raise ValueError('Start from a detached clean checkout with no remotes or refs')
    objects = git(repository, 'cat-file', '--batch-all-objects', '--batch-check=%(objecttype)').splitlines()
    if objects.count(b'commit') != 1:
        raise ValueError('The development repository must contain exactly one commit object')
    scope = verify_snapshot(custody, snapshot)
    if scope.selection.purpose == 'untouched':
        raise ValueError('The feasibility pilot uses synthetic development Cases only')
    cases = load_cases(custody, scope)
    if len(cases) != 3:
        raise ValueError('The live pilot needs exactly three frozen synthetic Cases')
    first, second, third = (case.case_id for case in cases)
    for case in cases:
        corpus = [source.model_dump() for source in case.reference.sources]
        constrained_request('parent', {'model': 'deepseek-flash', 'messages': [
            {'role': 'system', 'content': 'x' * 4096},
            {'role': 'user', 'content': json.dumps(corpus, ensure_ascii=False)},
        ]})
    contract, runner = runtime_commitments()
    return LivePlan(snapshot=snapshot, synthetic_cases=(first, second, third),
                    implementation_sha256=value_digest(request.model_dump(mode='json')),
                    independent_contract_sha256=contract, run_code_sha256=runner)


def run(repository: Path, custody: Path, root: Path, plan: LivePlan, request: ImplementationRequest,
        approval: Approval, credential_file: Path, funding: WalletPolicy | None = None) -> None:
    from .evaluation_v5 import LiveArm, compare, evaluate, verify

    root = private_root(root)
    if not credential_file.is_file() or credential_file.is_symlink() or credential_file.stat().st_mode & 0o077:
        raise ValueError('Use an owner-only regular file for the trusted credential')
    client_path = credential_file.resolve()
    if client_path.is_relative_to(repository.resolve()):
        raise ValueError('The DeepSeek credential must stay outside the candidate checkout')
    key = dotenv_values(client_path, interpolate=False).get('DEEPSEEK_API_KEY') or ''
    if not key.strip():
        raise ValueError('The owner credential file must supply DEEPSEEK_API_KEY')
    ledger = LiveLedger.authorize(root / 'authority', plan, approval)
    ledger.verify_runtime()
    registry = root / 'registry'
    artifacts = root / 'evaluation'
    baseline = register_baseline(repository, registry, BASELINE, _TREE, f'sha256:{IMAGE}')
    with (rolling_funding(ledger.root, funding, openrouter='', deepseek=key),
          httpx.Client(transport=httpx.HTTPTransport(retries=0, trust_env=False), trust_env=False) as client):
        relay = DeepSeekRelay(client, key, ledger, funds=funds_for(ledger.root))
        ledger.begin('coding')

        def coding(body, deadline):
            response = relay.send('coding', body, deadline=deadline)
            return response.attempt, response.payload

        try:
            receipts = root / 'implementation'
            result = implement(repository, receipts, f'sha256:{IMAGE}', request, [], live=coding)
            completed_tools = [event for event in result.events if event.get('type') == 'tool_use'
                               and event.get('part', {}).get('state', {}).get('status') == 'completed']
            if (result.disposition != 'passed' or len(result.sessions) != 1
                    or not result.changed_files or not completed_tools):
                raise ValueError(f'Implementation gate failed for {result.attempt}')
            candidate = register_implementation(repository, registry, receipts, result.attempt)
            ledger.verify_runtime()
            contract = check_retry_contract(repository, candidate)
            write_json_once(root / 'independent-contract.json', contract)
            if not contract['passed']:
                raise ValueError('The sealed candidate failed the independent retry contract')
            runs = {}
            arms: tuple[tuple[Phase, Admission], ...] = (('parent', baseline), ('candidate', candidate))
            for phase, admission in arms:
                evaluation = EvaluationRequest(candidate=admission.candidate, snapshot=plan.snapshot,
                                               resources=Resources(seconds=300, substituted_calls=0))
                identity = evaluate(repository, registry, custody, artifacts, evaluation, None,
                                    live=LiveArm(relay, phase))
                runs[phase] = verify(repository, registry, custody, artifacts, identity, live_ledger=ledger)
            coding_receipt = json.loads((receipts / result.attempt / 'coding.json').read_bytes())
            ledger.verify_deliveries({
                'coding': [entry['attempt'] for entry in coding_receipt['requests'] if 'attempt' in entry],
                'parent': runs['parent']['provider_attempts'], 'candidate': runs['candidate']['provider_attempts'],
            })
            paired = compare(runs['parent'], runs['candidate'])
            operation = ledger.summary()
            if (root / 'authority' / 'stop.json').exists() or not operation['usage_reconciled']:
                raise ValueError('Provider usage did not reconcile')
            if any(report['assessment']['graph_f1']['valid_graphs'] != 3 for report in runs.values()):
                raise ValueError('Protected Evaluation did not deliver all paired graphs')
            write_json_once(root / 'comparison.json', paired)
        finally:
            write_json_once(root / 'accounting.json', ledger.summary())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', required=True, type=Path)
    parser.add_argument('--custody', required=True, type=Path)
    parser.add_argument('--snapshot', required=True)
    parser.add_argument('--intervention-file', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--approval', type=Path)
    parser.add_argument('--credential-file', type=Path)
    parser.add_argument('--rolling-funding', type=Path)
    args = parser.parse_args()
    request = _request(args.intervention_file.read_text())
    plan = prepare(args.repository, args.custody, args.snapshot, request)
    if args.approval is None:
        print(json.dumps({'plan': plan.model_dump(mode='json'), 'digest': plan.digest,
                          'worst_case_usd': str(maximum_usd())}, indent=2))
        return
    if args.credential_file is None:
        parser.error('--credential-file is required for an authorized run')
    approval = Approval.model_validate_json(args.approval.read_bytes())
    if approval.plan_sha256 != plan.digest:
        raise ValueError('The approval does not match the freshly verified plan')
    funding = WalletPolicy.model_validate_json(args.rolling_funding.read_bytes()) if args.rolling_funding else None
    if funding and funding.directory.is_relative_to(args.repository.resolve()):
        raise ValueError('Provider funding custody must stay outside the candidate checkout')
    run(args.repository, args.custody, args.output, plan, request, approval, args.credential_file, funding)


if __name__ == '__main__':
    main()
