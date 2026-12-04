"""Bounded native adjudication of a previously completed development panel and search."""
import argparse
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.retained_inputs import value_digest

from . import diagnostic_continuation as diagnostic
from .case import preflight_case
from .contracts import Adjudication, CaseRequest, Contract, Key, Limits, ModelRoute
from .providers import CaseProvider, OpenRouter, Packet, ProviderResponse
from .qualification import adjudication_input, qualify, votes
from .remediation import OutputContractFailure
from .evidence_resources import (EVIDENCE_POLICY as _POLICY, MODEL as _MODEL, PROVIDER as _PROVIDER,
                                 EvidenceOpenRouter, EvidencePacket as EvidencePacket, EvidenceResourcePolicy,
                                 _truncated, attempt_evidence)
from .reviewer import ReviewerResponse, canonicalize_review
from .storage import AttemptFailure, Cancelled, Journal, LiveAuthority, bind_live_authority, locked, private_root
from .storage import put_record, read_record
from .workflow import State, _triage

_KIND = 'v5-evidence-continuation'
_LIMITS = Limits(attempts=4, max_usd=Decimal('1.302528'), seconds=2700, repairs=0, parallelism=1)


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


class _EvidenceJournal(Journal):
    def attempt(self, slot: str, packet: Packet) -> ProviderResponse:
        return attempt_evidence(slot, packet, super().attempt, self.retain)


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
