"""Stage-only probes over retained V5 authoring and documentary inputs."""
import argparse
from collections import Counter
from decimal import Decimal
import json
import os
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter

from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.retained_inputs import value_digest

from .case import preflight_case
from .construction_tools import decode_tool, tool_definitions
from .contracts import AUTHOR_OUTPUT_LIMIT, REVIEW_OUTPUT_LIMIT, CaseRequest, Contract, DocumentaryText, Key, Limits, ModelRoute, RemediationPolicy
from .providers import OpenRouter, Packet, construction_route, resolve_route
from .reviewer import ReviewerContractError, ReviewerResponse, canonicalize_review
from .storage import (
    AttemptFailure, Journal, LiveAuthority, ProviderAuthorityFailure, RouteCommitmentFailure, bind_live_authority,
    case_dir, locked, private_root, put_record, read_record,
)
from .remediation import OutputContractFailure, RemediationFailure, execute_task
from .workflow import stage_packet, validate_stage_output


_KIND = 'v5-output-probe'
_EXPLORATORY = 'e443ddbdb4119d7913862495b8654520'
_HYPOTHESIS = '7feb4afaca9e5198a6739afc47275458'
_AUTHORS = ('r0-author-DURANT_1915_LOG', 'r0-author-THOMPSON_1989_CONSIGN')
_READERS = tuple(f'r0-review-r{index}' for index in range(1, 6))
_RETESTS = (
    ('exploratory', '42cc00556377ff6ed6511638c11ff3a4'),
    ('hypothesis', '20732a1fec2909283d1edbd5424d811f'),
)
_REFLECTION_STUDY: Literal['deepseek-reflection'] = 'deepseek-reflection'
_REFLECTION_SLOTS = ('typed-tool', 'retained-reflection')
_REFLECTION_TOOLS = ['inspect_source', 'search_sources', 'accept', 'stop', 'repair_draft']
Study = Literal['original-output', 'reviewer-canonicalisation', 'reviewer-remediation', 'deepseek-reflection']


class Trial(Contract):
    slot: Key
    original_case: Key
    original_request_receipt: str
    packet: Packet


class ProbePlan(Contract):
    version: Literal['pcg-v5-output-probe-v3'] = 'pcg-v5-output-probe-v3'
    study: Study = 'original-output'
    execution_contract: str
    frozen_sources: str | None = Field(default=None, exclude_if=lambda value: value is None)
    parent_commitment: str | None = Field(default=None, exclude_if=lambda value: value is None)
    trials: tuple[Trial, ...]

    @property
    def limits(self) -> Limits:
        remediation = (RemediationPolicy(stages=('review',), reviewer_reconsideration=True)
                       if self.study == 'reviewer-remediation' else None)
        multiplier = 2 if remediation else 1
        budget = multiplier * sum((trial.packet.route.reservation for trial in self.trials), Decimal(0))
        return Limits(attempts=len(self.trials) * multiplier, max_usd=budget, remediation=remediation,
                      output_retries=0, repairs=0, parallelism=1, seconds=1800 if remediation else 900)

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def prepare_probe(historical_root: Path, *, study: Study = 'original-output',
                  parent_case: str | None = None) -> ProbePlan:
    if study == _REFLECTION_STUDY:
        if not parent_case:
            raise ValueError('A retained reflection Case identity is required')
        return _prepare_reflection_probe(historical_root, parent_case)
    if parent_case is not None:
        raise ValueError('This study selects its own retained Case identities')
    if study != 'original-output':
        return _prepare_reviewer_retest(historical_root, study)
    exploratory = case_dir(historical_root, _EXPLORATORY)
    hypothesis = case_dir(historical_root, _HYPOTHESIS)
    frozen = read_record(hypothesis / 'sources-0.json')
    trials = tuple(_trial(exploratory, slot, 'author', output_limit=AUTHOR_OUTPUT_LIMIT) for slot in _AUTHORS) + tuple(
        _trial(hypothesis, slot, 'review', output_limit=REVIEW_OUTPUT_LIMIT) for slot in _READERS)
    _require_frozen_review_inputs(trials[len(_AUTHORS):], frozen)
    return ProbePlan(execution_contract=_execution_contract(), frozen_sources=value_digest(frozen), trials=trials)


def _prepare_reflection_probe(history: Path, parent_case: str) -> ProbePlan:
    directory = case_dir(history, parent_case)
    binding = read_record(directory / 'submission.json')
    result = read_record(directory / 'result.json')
    starts = directory / 'attempts'
    start = starts / 'r0-reflect-1.start.json'
    outcome = starts / 'r0-reflect-1.result.json'
    digests = {path.name: checksum(path.read_bytes()) for path in (start, outcome)}
    if (binding['plan_digest'] != value_digest(binding['plan'])
            or binding['plan']['request']['visibility'] != 'development'
            or result['case_id'] != parent_case or result['disposition'] != 'failed' or result.get('admission')
            or any(result['receipt_digests'].get(name) != digest for name, digest in digests.items())
            or read_record(outcome).get('failure') != 'Provider HTTP 404'):
        raise ValueError('Probe requires a retained development Case stopped by its first reflection 404')
    receipt = read_record(start)
    packet = Packet.model_validate(receipt['request'])
    if (receipt['request_digest'] != value_digest(receipt['request']) or packet.stage != 'reflect'
            or packet.route != construction_route('deepseek-v4-pro') or not packet.tools):
        raise ValueError('Retained reflection request differs from the committed DeepSeek tool route')
    provenance = {'original_case': parent_case, 'original_request_receipt': digests[start.name]}
    trials = (Trial(slot=_REFLECTION_SLOTS[0], packet=_minimal_reflection(packet), **provenance),
              Trial(slot=_REFLECTION_SLOTS[1], packet=packet, **provenance))
    lineage = value_digest([binding['plan_digest'], checksum((directory / 'result.json').read_bytes()), digests])
    plan = ProbePlan(study=_REFLECTION_STUDY, execution_contract=_execution_contract(),
                     parent_commitment=lineage, trials=trials)
    _check_plan(plan)
    return plan


def _minimal_reflection(packet: Packet) -> Packet:
    return Packet(stage='reflect', prompt='Call the supplied stop tool once. Give the rationale "Typed tool probe".',
                  payload={}, output_schema={}, tools=tool_definitions(['stop']),
                  route=packet.route.model_copy(update={'output_limit': 4096}))


def _prepare_reviewer_retest(historical_root: Path, study: Study) -> ProbePlan:
    trials: list[Trial] = []
    frozen_commitments: dict[str, str] = {}
    for label, identity in _RETESTS:
        directory = case_dir(historical_root, identity)
        frozen = read_record(directory / 'sources-0.json')
        seats = tuple(_trial(directory, slot, 'review', probe_slot=f'{label}-{slot}') for slot in _READERS)
        _require_frozen_review_inputs(seats, frozen)
        trials.extend(seats)
        frozen_commitments[identity] = value_digest(frozen)
    return ProbePlan(study=study, execution_contract=_execution_contract(),
                     frozen_sources=value_digest(frozen_commitments), trials=tuple(trials))


def _require_frozen_review_inputs(trials: tuple[Trial, ...], frozen: dict) -> None:
    for trial in trials:
        payload = trial.packet.payload
        if set(payload) != {'cutoff', 'sources', 'ontology'} or any(
                payload[field] != frozen[field] for field in ('cutoff', 'sources')):
            raise ValueError('Review request differs from the retained frozen Sources')


def _trial(directory: Path, slot: str, stage: Literal['author', 'review'], *,
           probe_slot: str | None = None, output_limit: int | None = None) -> Trial:
    receipt = f'{slot}.start.json'
    artifact = directory / 'attempts' / receipt
    digest = checksum(artifact.read_bytes())
    if read_record(directory / 'result.json')['receipt_digests'][receipt] != digest:
        raise ValueError('Probe input differs from the completed commission')
    original = read_record(artifact)
    request = original['request']
    if original['request_digest'] != value_digest(request) or request['stage'] != stage:
        raise ValueError('Invalid original stage request commitment')
    contract = DocumentaryText if stage == 'author' else ReviewerResponse
    route = ModelRoute.model_validate(request['route'])
    if output_limit is not None:
        route = route.model_copy(update={'output_limit': output_limit})
    if route != resolve_route(route):
        raise ValueError('Original stage price commitments differ from the approved route policy')
    return Trial(slot=probe_slot or slot, original_case=directory.name, original_request_receipt=digest,
                 packet=stage_packet(stage, request['payload'], route, contract))


def _execution_contract() -> str:
    return value_digest([preflight_case(CaseRequest()).digest, checksum(Path(__file__).read_bytes())])


def _directory(root: Path, identity: str) -> Path:
    return private_root(root) / 'v5-output-probes' / TypeAdapter(Key).validate_python(identity)


def run_probe(root: Path, plan: ProbePlan, request_key: str, authority: LiveAuthority, provider: OpenRouter) -> dict:
    if (authority.plan_digest != plan.digest or authority.task_cap != plan.limits.attempts
            or not authority.approval_reference.strip()):
        raise ValueError('Stage-only authorization must bind the exact plan and attempt cap')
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
    expected: tuple[str, ...]
    if plan.study == _REFLECTION_STUDY:
        expected = _REFLECTION_SLOTS
    elif plan.study == 'original-output':
        expected = (*_AUTHORS, *_READERS)
    else:
        expected = tuple(f'{label}-{slot}' for label, _ in _RETESTS for slot in _READERS)
    if plan.execution_contract != _execution_contract() or tuple(trial.slot for trial in plan.trials) != expected:
        raise ValueError('Probe execution contract differs from the committed protocol')
    if plan.study == _REFLECTION_STUDY:
        minimal, retained = plan.trials
        packet = retained.packet
        if (not plan.parent_commitment or plan.frozen_sources is not None
                or packet.stage != 'reflect' or packet.route != construction_route('deepseek-v4-pro')
                or packet.response_mode != 'json_object' or packet.output_schema
                or packet.tools != tool_definitions(_REFLECTION_TOOLS) or minimal.packet != _minimal_reflection(packet)
                or minimal.original_case != retained.original_case
                or minimal.original_request_receipt != retained.original_request_receipt):
            raise ValueError('Reflection probe packets differ from the approved contracts')


def _assess(plan: ProbePlan, journal: Journal) -> dict:
    dispositions: dict[str, str | dict[str, str]] = {}
    stop = None
    for trial in plan.trials:
        try:
            _run_trial(journal, trial)
        except (BudgetExceeded, RouteCommitmentFailure, ProviderAuthorityFailure) as error:
            stop = str(error)
            dispositions[trial.slot] = 'stopped'
            break
        except AttemptFailure:
            dispositions[trial.slot] = 'operational_failure'
        except RemediationFailure as error:
            dispositions[trial.slot] = {'invalid_output': str(error)}
            if error.hard_stop:
                stop = str(error)
                break
        except (OutputContractFailure, ReviewerContractError) as error:
            dispositions[trial.slot] = {'invalid_output': str(error)}
        else:
            dispositions[trial.slot] = 'valid'
        if plan.study == _REFLECTION_STUDY and trial.slot == _REFLECTION_SLOTS[0] and dispositions[trial.slot] != 'valid':
            stop = 'Minimal typed tool call did not pass'
            break
    attempts, reserved, reported = journal.usage()
    result = {'probe_id': journal.directory.name, 'plan_digest': plan.digest, 'dispositions': dispositions,
            'passed': stop is None and all(value == 'valid' for value in dispositions.values()), 'stop': stop,
            'attempts': attempts, 'reserved_usd': str(reserved),
            'reported_usd': None if reported is None else str(reported), 'receipt_digests': journal.digests()}

    if journal.limits.remediation:
        result['remediation_summary'] = _remediation_summary(journal, dispositions)
    return result


def _run_trial(journal: Journal, trial: Trial) -> None:
    if trial.packet.stage == 'reflect':
        observation = journal.attempt(trial.slot, trial.packet)
        names = [tool['function']['name'] for tool in trial.packet.tools]
        decision, rejection = decode_tool(observation, names)
        if decision is None:
            raise OutputContractFailure(rejection['reason'], retryable=False)
        if (not observation.generation_id or observation.usd is None
                or observation.prompt_tokens is None or observation.completion_tokens is None
                or not observation.reasoning_tokens):
            raise OutputContractFailure('Typed tool call lacks verifiable usage, cost or reasoning', retryable=False)
        return
    if trial.packet.stage == 'author':
        validate_stage_output(journal.attempt(trial.slot, trial.packet), DocumentaryText)
        return
    source_ids = tuple(source['id'] for source in trial.packet.payload['sources'])

    def validate(observations: ReviewerResponse) -> None:
        canonicalize_review(observations, source_ids=source_ids)

    if journal.limits.remediation:
        execute_task(journal, trial.slot, trial.packet, ReviewerResponse, validate=validate)
    else:
        validate(validate_stage_output(journal.attempt(trial.slot, trial.packet), ReviewerResponse))


def _remediation_summary(journal: Journal, dispositions: dict) -> dict:
    directory = journal.directory / 'attempts'
    actions = {path.name.removesuffix('.remediation.json'): read_record(path)['action']
               for path in directory.glob('*.remediation.json')}
    corrections = list(directory.glob('correct-*.start.json'))
    reported = []
    latency = []
    for start in corrections:
        result = start.with_name(start.name.replace('.start.json', '.result.json'))
        retained = read_record(result) if result.exists() else {}
        reported.append((retained.get('response') or {}).get('usd'))
        if 'latency_seconds' in retained:
            latency.append(retained['latency_seconds'])
    return {
        'initial_valid': sum(status == 'valid' and slot not in actions for slot, status in dispositions.items()),
        'successful_remediations': sum(status == 'valid' and slot in actions for slot, status in dispositions.items()),
        'action_counts': dict(Counter(actions.values())),
        'incremental_attempts': len(corrections),
        'incremental_reported_usd': (str(sum((Decimal(price) for price in reported if price is not None), Decimal(0)))
                                     if all(price is not None for price in reported) else None),
        'incremental_provider_latency_seconds': sum(sorted(latency)),
    }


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
    prepare.add_argument('--study', choices=('original-output', 'reviewer-canonicalisation',
                                            'reviewer-remediation', _REFLECTION_STUDY), default='original-output')
    prepare.add_argument('--parent-case')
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
        plan = prepare_probe(args.historical_root, study=args.study, parent_case=args.parent_case)
        put_record(args.plan, plan.model_dump(mode='json'))
        result = {'digest': plan.digest, 'attempts': plan.limits.attempts, 'max_usd': str(plan.limits.max_usd)}
    elif args.action == 'run':
        plan = ProbePlan.model_validate(read_record(args.plan))
        authority = LiveAuthority(plan_digest=args.approved_digest, approval_reference=args.approval_reference,
                                  task_cap=plan.limits.attempts)
        result = run_probe(args.root, plan, args.request_key, authority,
                           OpenRouter(os.environ.get('OPENROUTER_API_KEY', '')))
    else:
        result = verify_probe(args.root, args.identity)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
