"""One-off reliability probe for the seven failed V5 pilot output contracts."""
import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
from typing import Literal

from benchmark_v3.exploratory_consensus import Review
from pydantic import TypeAdapter

from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.retained_inputs import value_digest

from .case import preflight_case
from .contracts import AUTHOR_OUTPUT_LIMIT, REVIEW_OUTPUT_LIMIT, CaseRequest, Contract, DocumentaryText, Key, Limits, ModelRoute
from .providers import OpenRouter, Packet, resolve_route
from .storage import (
    AttemptFailure, Journal, LiveAuthority, RouteCommitmentFailure, bind_live_authority,
    case_dir, locked, private_root, put_record, read_record,
)
from .workflow import OutputContractFailure, stage_packet, validate_stage_output


_KIND = 'v5-output-probe'
_EXPLORATORY = 'e443ddbdb4119d7913862495b8654520'
_HYPOTHESIS = '7feb4afaca9e5198a6739afc47275458'
_AUTHORS = ('r0-author-DURANT_1915_LOG', 'r0-author-THOMPSON_1989_CONSIGN')
_READERS = tuple(f'r0-review-r{index}' for index in range(1, 6))


class Trial(Contract):
    slot: Key
    original_case: Key
    original_request_receipt: str
    packet: Packet


class ProbePlan(Contract):
    version: Literal['pcg-v5-output-probe-v1'] = 'pcg-v5-output-probe-v1'
    execution_contract: str
    frozen_sources: str
    trials: tuple[Trial, ...]

    @property
    def limits(self) -> Limits:
        return Limits(attempts=len(self.trials), max_usd=sum(
            (trial.packet.route.reservation for trial in self.trials), Decimal(0)),
            output_retries=0, repairs=0, parallelism=1, seconds=900)

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def prepare_probe(historical_root: Path) -> ProbePlan:
    exploratory = case_dir(historical_root, _EXPLORATORY)
    hypothesis = case_dir(historical_root, _HYPOTHESIS)
    frozen = read_record(hypothesis / 'sources-0.json')
    trials = tuple(_trial(exploratory, slot, 'author') for slot in _AUTHORS) + tuple(
        _trial(hypothesis, slot, 'review') for slot in _READERS)
    for trial in trials[len(_AUTHORS):]:
        if any(trial.packet.payload.get(field) != frozen[field] for field in ('cutoff', 'sources')):
            raise ValueError('Review request differs from the retained frozen Sources')
    return ProbePlan(execution_contract=_execution_contract(), frozen_sources=value_digest(frozen), trials=trials)


def _trial(directory: Path, slot: str, stage: Literal['author', 'review']) -> Trial:
    receipt = f'{slot}.start.json'
    artifact = directory / 'attempts' / receipt
    digest = checksum(artifact.read_bytes())
    if read_record(directory / 'result.json')['receipt_digests'][receipt] != digest:
        raise ValueError('Probe input differs from the completed commission')
    original = read_record(artifact)
    request = original['request']
    if original['request_digest'] != value_digest(request) or request['stage'] != stage:
        raise ValueError('Invalid original stage request commitment')
    contract = DocumentaryText if stage == 'author' else Review
    output_limit = AUTHOR_OUTPUT_LIMIT if stage == 'author' else REVIEW_OUTPUT_LIMIT
    route = resolve_route(ModelRoute.model_validate(request['route']).model_copy(update={'output_limit': output_limit}))
    return Trial(slot=slot, original_case=directory.name, original_request_receipt=digest,
                 packet=stage_packet(stage, request['payload'], route, contract))


def _execution_contract() -> str:
    return value_digest([preflight_case(CaseRequest()).digest, checksum(Path(__file__).read_bytes())])


def _directory(root: Path, identity: str) -> Path:
    return private_root(root) / 'v5-output-probes' / TypeAdapter(Key).validate_python(identity)


def run_probe(root: Path, plan: ProbePlan, request_key: str, authority: LiveAuthority, provider: OpenRouter) -> dict:
    if (authority.plan_digest != plan.digest or authority.task_cap != len(_AUTHORS) + len(_READERS)
            or not authority.approval_reference.strip()):
        raise ValueError('Stage-only authorization must bind the exact plan and seven-attempt cap')
    _check_plan(plan)
    identity = value_digest([_KIND, TypeAdapter(Key).validate_python(request_key)])[:32]
    directory = _directory(root, identity)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    with locked(directory / '.probe.lock'):
        record = {'plan': plan.model_dump(mode='json'), 'plan_digest': plan.digest,
                  'authority': authority.model_dump(mode='json')}
        put_record(directory / 'submission.json', record)
        bind_live_authority(root, identity, authority, kind=_KIND)
        journal = Journal(directory, plan.limits, provider, kind=_KIND)
        journal.reconcile_live()
        if not (directory / 'result.json').exists():
            put_record(directory / 'result.json', _assess(plan, journal))
        return verify_probe(root, identity)


def _check_plan(plan: ProbePlan) -> None:
    if (plan.execution_contract != _execution_contract()
            or tuple(trial.slot for trial in plan.trials) != (*_AUTHORS, *_READERS)):
        raise ValueError('Probe execution contract differs from the committed protocol')


def _assess(plan: ProbePlan, journal: Journal) -> dict:
    dispositions: dict[str, str | dict[str, str]] = {}
    stop = None
    for trial in plan.trials:
        contract = DocumentaryText if trial.packet.stage == 'author' else Review
        try:
            validate_stage_output(journal.attempt(trial.slot, trial.packet), contract)
        except (BudgetExceeded, RouteCommitmentFailure) as error:
            stop = str(error)
            dispositions[trial.slot] = 'stopped'
            break
        except AttemptFailure:
            dispositions[trial.slot] = 'operational_failure'
        except OutputContractFailure as error:
            dispositions[trial.slot] = {'invalid_output': str(error)}
        else:
            dispositions[trial.slot] = 'valid'
    attempts, reserved, reported = journal.usage()
    return {'probe_id': journal.directory.name, 'plan_digest': plan.digest, 'dispositions': dispositions,
            'passed': stop is None and all(value == 'valid' for value in dispositions.values()), 'stop': stop,
            'attempts': attempts, 'reserved_usd': str(reserved),
            'reported_usd': None if reported is None else str(reported), 'receipt_digests': journal.digests()}


def verify_probe(root: Path, identity: str) -> dict:
    directory = _directory(root, identity)
    binding = read_record(directory / 'submission.json')
    plan = ProbePlan.model_validate(binding['plan'])
    if plan.digest != binding['plan_digest'] or plan.digest != binding['authority']['plan_digest']:
        raise ValueError('Retained probe plan integrity differs')
    _check_plan(plan)
    journal = Journal(directory, plan.limits, None, replay=True, kind=_KIND)
    journal.reconcile_live()
    recorded = read_record(directory / 'result.json')
    if recorded != _assess(plan, journal):
        raise ValueError('Retained probe result differs from offline replay')
    return recorded


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    prepare = commands.add_parser('prepare')
    prepare.add_argument('historical_root', type=Path)
    prepare.add_argument('plan', type=Path)
    run = commands.add_parser('run')
    run.add_argument('root', type=Path)
    run.add_argument('plan', type=Path)
    run.add_argument('request_key')
    run.add_argument('--approved-digest', required=True)
    run.add_argument('--approval-reference', required=True)
    verify = commands.add_parser('verify')
    verify.add_argument('root', type=Path)
    verify.add_argument('identity')
    args = parser.parse_args()
    if args.action == 'prepare':
        private_root(args.plan.parent)
        plan = prepare_probe(args.historical_root)
        put_record(args.plan, plan.model_dump(mode='json'))
        result = {'digest': plan.digest, 'attempts': plan.limits.attempts, 'max_usd': str(plan.limits.max_usd)}
    elif args.action == 'run':
        plan = ProbePlan.model_validate(read_record(args.plan))
        authority = LiveAuthority(plan_digest=args.approved_digest, approval_reference=args.approval_reference,
                                  task_cap=7)
        result = run_probe(args.root, plan, args.request_key, authority,
                           OpenRouter(os.environ.get('OPENROUTER_API_KEY', '')))
    else:
        result = verify_probe(args.root, args.identity)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
