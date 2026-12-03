"""Bounded native adjudication of a previously completed development panel and search."""
import argparse
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
from typing import Literal

import httpx2
from pydantic import TypeAdapter

from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.retained_inputs import value_digest

from . import diagnostic_continuation as diagnostic
from .case import preflight_case
from .contracts import Adjudication, CaseRequest, Contract, Key, Limits, ModelRoute, Triage
from .providers import (
    CaseProvider, OpenRouter, Packet, ProviderResponse, _parse_content, _verify_observation, input_fits,
    packet_wire_input, resolve_route,
)
from .qualification import adjudication_input, qualify, votes
from .remediation import OutputContractFailure, portable_schema, validate_stage_output
from .reviewer import ReviewerResponse, canonicalize_review
from .storage import AttemptFailure, Cancelled, Journal, LiveAuthority, bind_live_authority, locked, private_root
from .storage import put_record, read_record
from .workflow import State, _triage

_KIND = 'v5-evidence-continuation'
_MODEL = 'google/gemini-3.8-flash'
_PROVIDER = 'google-ai-studio'
_LIMITS = Limits(attempts=4, max_usd=Decimal('1.302528'), seconds=2700, repairs=0, parallelism=1)


class EvidenceResourcePolicy(Contract):
    version: Literal['pcg-v5-evidence-resources-v1'] = 'pcg-v5-evidence-resources-v1'
    reasoning_effort: Literal['low'] = 'low'
    adjudication: tuple[int, int] = (32_768, 65_536)
    triage: tuple[int, int] = (16_384, 32_768)


_POLICY = EvidenceResourcePolicy()


class Capability(Contract):
    model: Literal['google/gemini-3.8-flash']
    endpoint: Literal['google-ai-studio']
    max_completion_tokens: int
    context_length: int
    supported_parameters: tuple[str, ...]
    input_price_per_million: Decimal
    output_price_per_million: Decimal
    reasoning_price_per_million: Decimal


def load_capability(catalog: dict) -> Capability:
    data = catalog['data']
    matches = [row for row in data['endpoints'] if row['tag'] == _PROVIDER and row['service_tier'] is None]
    if data['id'] != _MODEL or len(matches) != 1:
        raise ValueError('The committed standard Google AI Studio endpoint was not resolved')
    row = matches[0]
    pricing = row['pricing']
    capability = Capability(
        model=data['id'], endpoint=row['tag'], max_completion_tokens=row['max_completion_tokens'],
        context_length=row['context_length'], supported_parameters=tuple(sorted(row['supported_parameters'])),
        input_price_per_million=Decimal(pricing['prompt']) * 1_000_000,
        output_price_per_million=Decimal(pricing['completion']) * 1_000_000,
        reasoning_price_per_million=Decimal(pricing['internal_reasoning']) * 1_000_000,
    )
    _check_capability(capability)
    return capability


def _check_capability(capability: Capability) -> None:
    required = {'reasoning', 'reasoning_effort', 'response_format', 'structured_outputs', 'max_tokens'}
    if (not required <= set(capability.supported_parameters) or capability.max_completion_tokens < 65_536
            or capability.context_length < 98_304 or capability.input_price_per_million > Decimal('1.5')
            or max(capability.output_price_per_million, capability.reasoning_price_per_million) > Decimal('7.5')):
        raise ValueError('The endpoint does not support the authorized capacity, parameters or price envelope')


class EvidencePacket(Packet):
    reasoning_effort: Literal['low']


class EvidenceOpenRouter(OpenRouter):
    """Use the versioned native wire format without changing archived Case packets."""

    def __call__(self, packet: Packet) -> ProviderResponse:
        if (not isinstance(packet, EvidencePacket) or packet.stage not in {'adjudicate', 'triage'}
                or packet.response_mode != 'json_schema' or packet.route.model != _MODEL
                or packet.route.provider != _PROVIDER or resolve_route(packet.route) != packet.route):
            raise ValueError('A native Evidence packet on the committed Gemini route is required')
        route = packet.route
        content, format_ = packet_wire_input(packet)
        if not input_fits(packet, content, format_):
            raise ValueError('Evidence request exceeds its committed input envelope')
        payload = {
            'model': route.model,
            'provider': {'only': [route.provider], 'allow_fallbacks': False, 'require_parameters': True,
                         'max_price': {'prompt': float(route.input_usd_per_million),
                                       'completion': float(route.output_usd_per_million), 'request': 0}},
            'messages': [{'role': 'system', 'content': packet.prompt}, {'role': 'user', 'content': content}],
            'response_format': format_, 'max_tokens': route.output_limit,
            'reasoning': {'effort': packet.reasoning_effort, 'exclude': True},
            'plugins': [{'id': 'response-healing', 'enabled': False}, {'id': 'web', 'enabled': False}],
        }
        if route.temperature is not None:
            payload['temperature'] = route.temperature
        response = httpx2.post('https://openrouter.ai/api/v1/chat/completions', json=payload,
                               headers={'Authorization': f'Bearer {self._api_key}'}, timeout=route.timeout_seconds)
        response.raise_for_status()
        result = response.json()
        usage = result.get('usage') or {}
        choice = (result.get('choices') or [{}])[0]
        raw = (choice.get('message') or {}).get('content')
        output, error = _parse_content(raw, unique_keys=True)
        observation = ProviderResponse(
            output=output, output_error=error, raw_content=raw if isinstance(raw, str) else None,
            model=result.get('model'), provider=result.get('provider'), generation_id=result.get('id'),
            prompt_tokens=usage.get('prompt_tokens'), completion_tokens=usage.get('completion_tokens'),
            reasoning_tokens=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
            usd=usage.get('cost'), finish_reason=choice.get('finish_reason'), native_finish_reason=choice.get('native_finish_reason'),
        )
        _verify_observation(route, observation)
        return observation


class EvidencePlan(Contract):
    version: Literal['pcg-v5-evidence-continuation-v1'] = 'pcg-v5-evidence-continuation-v1'
    donor_id: Key
    parent_case: Key
    retained_commitment: str
    execution_contract: str
    route: ModelRoute
    capability: Capability
    policy: EvidenceResourcePolicy = _POLICY
    limits: Limits = _LIMITS

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


@dataclass(frozen=True)
class _Donor:
    plan: EvidencePlan
    parent: diagnostic._Parent
    packet: Packet
    reviews: dict


def prepare(history: Path, assessment: Path, identity: str, capability: Capability) -> EvidencePlan:
    return _verified_donor(history, assessment, identity, capability).plan


def _verified_donor(history: Path, assessment: Path, identity: str, capability: Capability) -> _Donor:
    _check_capability(capability)
    retained = diagnostic.verify(assessment, history, identity)
    directory = diagnostic._directory(assessment, identity)
    binding = read_record(directory / 'submission.json')
    original = diagnostic.DiagnosticPlan.model_validate(binding['plan'])
    parent = diagnostic._verified_parent(history, original.parent_case, original.reviewer)
    qualification = parent.request.qualification
    route = qualification.adjudicator
    if (retained['disposition'] != 'assessment_failed' or retained['reference'] is not None
            or set(retained['validated_seats']) != {seat.id for seat in qualification.seats}
            or route.model != _MODEL or route.provider != _PROVIDER or route.input_limit != 32_768):
        raise ValueError('An exhausted Evidence diagnostic with a complete verified panel is required')
    reserved = sum((route.model_copy(update={'output_limit': cap}).reservation
                    for cap in (*_POLICY.adjudication, *_POLICY.triage)), Decimal(0))
    if reserved != _LIMITS.max_usd:
        raise ValueError('Original route prices differ from the committed Evidence reservation')
    attempts = directory / 'attempts'
    derivatives = [read_record(path) for path in attempts.glob('reviewer-correction-*.tool.json')]
    completed = [record['draft'] for record in derivatives if record['feedback'].get('automatic_completion')]
    if len(completed) != 1:
        raise ValueError('Exactly one verified recovered review is required')
    packet = Packet.model_validate(read_record(attempts / 'r0-adjudicate.start.json')['request'])
    if (packet.stage != 'adjudicate' or packet.route != route
            or set(packet.payload) != {'sources', 'cutoff', 'ontology', 'propositions', 'search'}
            or any(packet.payload[field] != parent.packet.payload[field] for field in ('sources', 'cutoff', 'ontology'))
            or not (attempts / 'r0-search.result.json').is_file()):
        raise ValueError('Verified frozen adjudication and search inputs are required')
    failures = [attempts / 'r0-adjudicate.result.json', *attempts.glob('agent-r0-adjudicate-*.result.json')]
    if any(not _truncated(ProviderResponse.model_validate(read_record(path)['response'])) for path in failures):
        raise ValueError('This continuation is limited to objective adjudication truncation')
    sources = tuple(Source.model_validate(row) for row in packet.payload['sources'])
    reviews = {**parent.sibling_reviews, original.reviewer: canonicalize_review(
        ReviewerResponse.model_validate(completed[0]), source_ids=tuple(source.id for source in sources),
    )}
    reviews = dict(sorted(reviews.items()))
    if ([vote.model_dump(mode='json') for vote in votes(reviews)] != retained['votes']
            or value_digest(adjudication_input(reviews, sources, qualification.threshold)) !=
            value_digest(packet.payload['propositions'])):
        raise ValueError('Retained majority propositions differ from the complete panel')
    plan = EvidencePlan(donor_id=identity, parent_case=original.parent_case, route=route, capability=capability,
                        retained_commitment=value_digest([binding, retained, packet.model_dump(mode='json')]),
                        execution_contract=value_digest([original.execution_contract,
                                                         preflight_case(CaseRequest()).digest,
                                                         checksum(Path(__file__).read_bytes())]))
    return _Donor(plan, parent, packet, reviews)


def _truncated(response: ProviderResponse) -> bool:
    return (response.finish_reason == 'length'
            or response.finish_reason in {None, 'stop'} and response.native_finish_reason == 'MAX_TOKENS')


class _EvidenceJournal(Journal):
    def attempt(self, slot: str, packet: Packet) -> ProviderResponse:
        contract: type[Adjudication | Triage]
        if packet.stage == 'adjudicate':
            contract, caps = Adjudication, _POLICY.adjudication
        elif packet.stage == 'triage':
            contract, caps = Triage, _POLICY.triage
        else:
            raise ValueError('Only adjudication and triage may dispatch in Evidence continuation')
        schema = deepcopy(contract.model_json_schema())
        portable_schema(schema, explicit_fields=True)
        prompt = packet.prompt + '\nReturn the required JSON object directly. Use concise reasons and preserve all required judgments and evidence.'
        for index, output_limit in enumerate(caps, 1):
            route = packet.route.model_copy(update={'output_limit': output_limit})
            native = EvidencePacket(stage=packet.stage, prompt=prompt, payload=packet.payload,
                                    output_schema=schema, route=route, response_mode='json_schema',
                                    reasoning_effort=_POLICY.reasoning_effort)
            if not input_fits(native, *packet_wire_input(native)):
                raise OutputContractFailure('Evidence packet exceeds the committed input envelope', retryable=False)
            attempt = f'{slot}-tier-{index}'
            response = super().attempt(attempt, native)
            truncated = _truncated(response)
            self.retain(f'{attempt}.resource-decision.json', {
                'output_limit': output_limit, 'finish_reason': response.finish_reason,
                'native_finish_reason': response.native_finish_reason, 'truncated': truncated,
                'next_output_limit': caps[index] if truncated and index < len(caps) else None,
            })
            if not truncated:
                validate_stage_output(response, contract)
                return response
        raise OutputContractFailure(f'{packet.stage} exceeded the final committed output tier', retryable=False)


def _assess(donor: _Donor, journal: Journal) -> dict:
    payload = donor.packet.payload
    request = donor.parent.request
    sources = tuple(Source.model_validate(row) for row in payload['sources'])
    cutoff = date.fromisoformat(payload['cutoff'])
    reference = None
    disposition, reason = 'assessment_failed', ''
    try:
        response = journal.attempt('adjudicate', donor.packet)
        ruling = Adjudication.model_validate(response.output)
        try:
            reference = qualify(sources, cutoff, donor.reviews, request.qualification.threshold, ruling)
        except ValueError as error:
            raise OutputContractFailure(str(error), retryable=False) from error
        disposition = 'triage_failed'
        state: State = {'matter': {'cutoff': cutoff.isoformat()}, 'sources': payload['sources'],
                        'reference': reference.model_dump(mode='json'), 'revision': 0}
        triage = _triage(request, journal, state)
        if triage['diagnostic']:
            disposition, reason = 'unresolved_diagnostic', 'Material documentary issues remain'
        else:
            disposition, reason = 'qualified_diagnostic', 'Independent Evidence assessment completed'
    except (AttemptFailure, OutputContractFailure, BudgetExceeded, Cancelled) as error:
        reason = str(error)
    except ValueError as error:
        # Triage distinguishes documentary contract failures from receipt integrity errors.
        if str(error) not in {
            'Qualification requires exactly one disposition per issue',
            'Construction repairs require exact defect evidence and an identified Source',
        }:
            raise
        reason = str(error)
    attempts, reserved, reported = journal.usage()
    return {'id': journal.directory.name, 'donor_id': donor.plan.donor_id, 'parent_case': donor.plan.parent_case,
            'plan_digest': donor.plan.digest, 'disposition': disposition, 'reason': reason,
            'reference': reference.model_dump(mode='json') if reference else None,
            'disputes': [read_record(path) for path in sorted(journal.directory.glob('disputes-*.json'))],
            'attempts': attempts, 'reserved_usd': str(reserved),
            'reported_usd': str(reported) if reported is not None else None, 'receipt_digests': journal.digests()}


def _directory(root: Path, identity: str) -> Path:
    return private_root(root) / 'v5-evidence-continuations' / TypeAdapter(Key).validate_python(identity)


def _check_authority(plan: EvidencePlan, authority: LiveAuthority | None) -> None:
    if authority and (authority.plan_digest != plan.digest or authority.task_cap != plan.limits.attempts
                      or not authority.approval_reference.strip()):
        raise ValueError('Evidence authorization must bind the exact plan and attempt cap')


def run(root: Path, history: Path, assessment: Path, plan: EvidencePlan, key: str,
        provider: CaseProvider, *, authority: LiveAuthority | None = None) -> dict:
    diagnostic._separate_custody(root, history)
    diagnostic._separate_custody(root, assessment)
    if (isinstance(provider, OpenRouter) != (authority is not None)
            or isinstance(provider, OpenRouter) and not isinstance(provider, EvidenceOpenRouter)):
        raise ValueError('Live Evidence continuation requires a native route and separate authorization')
    _check_authority(plan, authority)
    donor = _verified_donor(history, assessment, plan.donor_id, plan.capability)
    if donor.plan != plan:
        raise ValueError('Evidence continuation differs from the retained commitments')
    identity = value_digest([_KIND, TypeAdapter(Key).validate_python(key)])[:32]
    directory = _directory(root, identity)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    with locked(directory / '.evidence.lock'):
        put_record(directory / 'submission.json', {'plan': plan.model_dump(mode='json'), 'plan_digest': plan.digest,
                                                   'authority': authority.model_dump(mode='json') if authority else None})
        if authority:
            bind_live_authority(root, identity, authority, kind=_KIND)
        journal = _EvidenceJournal(directory, plan.limits, provider, kind=_KIND)
        journal.reconcile_live()
        if not (directory / 'result.json').exists():
            put_record(directory / 'result.json', _assess(donor, journal))
        return _verify(donor, directory)


def verify(root: Path, history: Path, assessment: Path, identity: str) -> dict:
    diagnostic._separate_custody(root, history)
    diagnostic._separate_custody(root, assessment)
    directory = _directory(root, identity)
    plan = EvidencePlan.model_validate(read_record(directory / 'submission.json')['plan'])
    return _verify(_verified_donor(history, assessment, plan.donor_id, plan.capability), directory)


def _verify(donor: _Donor, directory: Path) -> dict:
    binding = read_record(directory / 'submission.json')
    plan = donor.plan
    if binding['plan'] != plan.model_dump(mode='json') or binding['plan_digest'] != plan.digest:
        raise ValueError('Retained Evidence continuation commitment differs')
    _check_authority(plan, LiveAuthority.model_validate(binding['authority']) if binding['authority'] else None)
    journal = _EvidenceJournal(directory, plan.limits, None, replay=True, kind=_KIND)
    journal.reconcile_live()
    result = read_record(directory / 'result.json')
    if result['receipt_digests'] != journal.digests() or result != _assess(donor, journal):
        raise ValueError('Retained Evidence outcome differs from provider-free replay')
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', required=True, type=Path)
    parser.add_argument('--assessment', required=True, type=Path)
    commands = parser.add_subparsers(dest='action', required=True)
    preview = commands.add_parser('prepare')
    preview.add_argument('donor_id')
    preview.add_argument('catalog', type=Path)
    execute = commands.add_parser('run')
    execute.add_argument('root', type=Path)
    execute.add_argument('plan', type=Path)
    execute.add_argument('request_key')
    execute.add_argument('--approved-digest', required=True)
    execute.add_argument('--approval-reference', required=True)
    replay = commands.add_parser('verify')
    replay.add_argument('root', type=Path)
    replay.add_argument('identity')
    args = parser.parse_args()
    if args.action == 'prepare':
        plan = prepare(args.history, args.assessment, args.donor_id, load_capability(read_record(args.catalog)))
        result = {'digest': plan.digest, **plan.model_dump(mode='json')}
    elif args.action == 'run':
        binding = read_record(args.plan)
        binding.pop('digest', None)
        plan = EvidencePlan.model_validate(binding)
        authority = LiveAuthority(plan_digest=args.approved_digest, approval_reference=args.approval_reference,
                                  task_cap=_LIMITS.attempts)
        result = run(args.root, args.history, args.assessment, plan, args.request_key,
                     EvidenceOpenRouter(os.environ.get('OPENROUTER_API_KEY', '')), authority=authority)
    else:
        result = verify(args.root, args.history, args.assessment, args.identity)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
