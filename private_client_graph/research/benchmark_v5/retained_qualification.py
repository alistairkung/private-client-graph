"""Complete a development revision from independently adjudicated retained Sources."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from benchmark_v3.exploratory_consensus import Review
from pydantic import TypeAdapter, ValidationError

from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.retained_inputs import value_digest

from .case import preflight_case
from .construction_continuation import ContinuationPlan, _directory as construction_directory, _parent
from .contracts import (Adjudication, CaseRequest, Contract, Key, Limits, MatterPlan, PairedAdjudication,
                        Qualification, Reference)
from .coordination import _independent_utility, _ready
from .diagnostic_continuation import _separate_custody
from .evidence_resources import CaseOpenRouter, EVIDENCE_POLICY, EvidencePacket, native_evidence_route
from .providers import CaseProvider, OpenRouter, _verify_observation, input_fits, packet_wire_input, resolve_route
from .qualification import adjudication_input, criteria_results, qualify, votes
from .remediation import OutputContractFailure, validate_stage_output
from .reviewer import ReviewerResponse, canonicalize_review
from .storage import (AttemptFailure, Cancelled, Journal, JournalIntegrityError, LiveAuthority, bind_live_authority,
                      locked, private_root, put_record, read_record)
from .workflow import State, _documentary_input, _triage


_KIND = 'v5-retained-qualification'
_PRIOR_FAILURE = 'A found single-Source proof must appear as an approved alternative'


class RetainedQualificationPlan(Contract):
    version: Literal['pcg-v5-retained-qualification-v1'] = 'pcg-v5-retained-qualification-v1'
    donor_id: Key
    parent_case: Key
    donor_commitment: str
    execution_commitment: str
    projection_commitment: str
    limits: Limits

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


@dataclass(frozen=True)
class _Donor:
    plan: RetainedQualificationPlan
    request: CaseRequest
    state: State
    reference: Reference
    projection: dict


def prepare(history: Path, assessment: Path, donor_id: str, verified_result: dict) -> RetainedQualificationPlan:
    """Bind an archived provider-free replay before preparing further assessment work."""
    if read_record(construction_directory(assessment, donor_id) / 'result.json') != verified_result:
        raise ValueError('Historical provider-free verification differs from its retained outcome')
    return _donor(history, assessment, donor_id).plan


def _donor(history: Path, assessment: Path, identity: str) -> _Donor:
    _separate_custody(assessment, history)
    directory = construction_directory(assessment, identity)
    binding = read_record(directory / 'submission.json')
    historical = ContinuationPlan.model_validate(binding['plan'])
    request = historical.case.request
    original = _parent(history, historical.parent_case)
    profile = request.qualification
    result = read_record(directory / 'result.json')
    if (historical.digest != binding['plan_digest'] or historical.parent_commitment != original.commitment
            or result['plan_digest'] != historical.digest or result['id'] != identity
            or result['parent_case'] != historical.parent_case or request.visibility != 'development'
            or (result['disposition'], result['reason'], result['reference']) != ('failed', _PRIOR_FAILURE, None)
            or len(profile.seats) != 5 or profile.threshold != 3 or not native_evidence_route(profile.adjudicator)):
        raise ValueError('A retained development revision stopped at the single-Source consistency check is required')
    journal = Journal(directory, request.limits, None, replay=True)
    journal.reconcile_live()
    receipts = journal.digests()
    if receipts != result['receipt_digests']:
        raise JournalIntegrityError('Retained construction receipts differ from their committed inventory')
    frozen = _repaired_sources(directory, original.frozen, original.matter)
    state: State = {'sources': frozen['sources'], 'matter': {'cutoff': frozen['cutoff']},
                    'revision': 1, 'inventory': original.inventory, 'native_evidence': True}
    sources = tuple(Source.model_validate(row) for row in frozen['sources'])
    reviews = _retained_panel(directory, result['panels'], profile, tuple(source.id for source in sources))
    threshold = profile.threshold
    packet, raw, receipt = _adjudication(directory, receipts, request, state,
                                         adjudication_input(reviews, sources, threshold))
    reference = qualify(sources, date.fromisoformat(frozen['cutoff']), reviews, threshold, raw, derive_single_source=True)
    if raw == reference.adjudication:
        raise ValueError('The retained adjudication does not need a single-Source projection')
    projection = {'policy': 'pcg-v5-approved-single-source-v1', 'original_packet': value_digest(packet),
                  'original_receipt': receipt, 'original_adjudication': value_digest(raw.model_dump(mode='json')),
                  'adjudication': reference.adjudication.model_dump(mode='json')}
    route = profile.adjudicator
    capacity = (EVIDENCE_POLICY.triage[0], 8192)
    limits = Limits(attempts=2, repairs=0, seconds=600, parallelism=1, total_input_tokens=2*route.input_limit,
                    total_output_tokens=sum(capacity),
                    max_usd=sum((route.model_copy(update={'output_limit': cap}).reservation
                                 for cap in capacity), Decimal(0)))
    plan = RetainedQualificationPlan(
        donor_id=identity, parent_case=historical.parent_case, limits=limits,
        donor_commitment=value_digest([binding, result, frozen, original.commitment]),
        projection_commitment=value_digest(projection),
        execution_commitment=value_digest([preflight_case(request).digest, checksum(Path(__file__).read_bytes())]))
    state['reference'] = reference.model_dump(mode='json')
    return _Donor(plan, request, state, reference, projection)


def _repaired_sources(directory: Path, original: dict, matter: MatterPlan) -> dict:
    frozen = read_record(directory / 'sources-1.json')
    freeze = read_record(directory / 'attempts' / 'r1.freeze.json')
    if (freeze != {'previous': value_digest(original), 'current': value_digest(frozen)}
            or read_record(directory / 'sources-0.json') != original
            or tuple(row['id'] for row in frozen['sources']) != tuple(brief.id for brief in matter.sources)
            or frozen['cutoff'] != matter.cutoff.isoformat()):
        raise JournalIntegrityError('Repaired Sources differ from the committed documentary revision')
    return frozen


def _retained_panel(directory: Path, panels: list[dict], profile: Qualification,
                    source_ids: tuple[str, ...]) -> dict[str, Review]:
    seat_ids = [seat.id for seat in profile.seats]
    if len(panels) != 1 or panels[0]['revision'] != 1 or panels[0]['seats'] != dict.fromkeys(seat_ids, 'valid'):
        raise ValueError('Retained qualification requires the full validated independent panel')
    reviews = {}
    for seat in seat_ids:
        terminal = read_record(directory / 'attempts' / f'r1-review-{seat}.terminal.json')
        reviews[seat] = canonicalize_review(ReviewerResponse.model_validate(terminal['artifact']), source_ids=source_ids)
    if [vote.model_dump(mode='json') for vote in votes(reviews)] != panels[0]['votes']:
        raise JournalIntegrityError('Retained independent reviews differ from their committed vote matrix')
    return reviews


def _adjudication(directory: Path, receipts: dict[str, str], request: CaseRequest, state: State,
                  propositions: list[dict]) -> tuple[dict, Adjudication, str]:
    attempts = directory / 'attempts'
    decisions = sorted(attempts.glob('r1-adjudicate-tier-*.resource-decision.json'))
    if not decisions or 'r1-search.result.json' not in receipts:
        raise ValueError('Retained adjudication and Source search receipts are required')
    slot = decisions[-1].name.removesuffix('.resource-decision.json')
    name = f'{slot}.result.json'
    packet = EvidencePacket.model_validate(read_record(attempts / f'{slot}.start.json')['request'])
    context = read_record(attempts / f'{slot}.context.json')
    route = packet.route
    expected = {**_documentary_input(state), 'propositions': propositions}
    response = Journal._response(read_record(attempts / name))
    _verify_observation(route, response)
    decision = read_record(decisions[-1])
    if (packet.stage != 'adjudicate' or packet.response_mode != 'json_schema'
            or resolve_route(route) != route or not native_evidence_route(route)
            or route != request.qualification.adjudicator.model_copy(update={
                'input_limit': route.input_limit, 'wire_byte_limit': route.wire_byte_limit,
                'output_limit': route.output_limit})
            or context['selected'] != route.model_dump(mode='json')
            or not input_fits(packet, *packet_wire_input(packet))
            or not packet.payload.get('search') or decision['truncated'] or decision['finish_reason'] != 'stop'
            or value_digest({key: value for key, value in packet.payload.items() if key != 'search'})
            != value_digest(expected)):
        raise JournalIntegrityError('Retained adjudication differs from the frozen blind panel or its completed search')
    if request.qualification.adjudication_contract:
        ruling = validate_stage_output(response, PairedAdjudication).canonical_adjudication()
    else:
        ruling = validate_stage_output(response, Adjudication)
    return packet.model_dump(mode='json'), ruling, receipts[name]


def _assess(donor: _Donor, journal: Journal) -> dict:
    journal.retain('retained-adjudication.projection.json', donor.projection)
    request, state, reference = donor.request, donor.state, donor.reference
    criteria = criteria_results(request.criteria, reference)
    utility = None
    triage_status = 'failed'
    reason = ''
    completed = False
    try:
        result = _triage(request, journal, state, allow_escalation=False)
        state = {**state, **result}
        triage_status = 'diagnostic' if state['diagnostic'] else 'qualified'
        utility = _independent_utility(request, journal, state, 'r1')
        completed = _ready(request, state, reference, criteria, utility)
        reason = ('Independent qualification, commissioning criteria and utility satisfied' if completed else
                  'The revision did not satisfy all independent qualification, commissioning and utility requirements')
    except (AttemptFailure, OutputContractFailure, ValidationError, BudgetExceeded, Cancelled) as error:
        reason = str(error)
    except ValueError as error:
        if str(error) not in {'Qualification requires exactly one disposition per issue',
                              'Construction repairs require exact defect evidence and an identified Source'}:
            raise
        reason = str(error)
    attempts, reserved, reported = journal.usage()
    return {'id': journal.directory.name, 'parent_case': donor.plan.parent_case, 'donor_id': donor.plan.donor_id,
            'plan_digest': donor.plan.digest, 'completed': completed, 'reason': reason, 'triage': triage_status,
            'criteria': [criterion.model_dump(mode='json') for criterion in criteria],
            'utility': utility.model_dump(mode='json') if utility else None,
            'reference': reference.model_dump(mode='json'), 'attempts': attempts,
            'reserved_usd': str(reserved), 'reported_usd': str(reported) if reported is not None else None,
            'disputes': [read_record(path) for path in sorted(journal.directory.glob('disputes-*.json'))],
            'projection_commitment': donor.plan.projection_commitment, 'receipt_digests': journal.digests()}


def run(root: Path, history: Path, assessment: Path, plan: RetainedQualificationPlan, key: str,
        provider: CaseProvider, *, authority: LiveAuthority | None = None) -> dict:
    donor = _committed_donor(root, history, assessment, plan)
    if (isinstance(provider, OpenRouter) != bool(authority)
            or isinstance(provider, OpenRouter) and not isinstance(provider, CaseOpenRouter)):
        raise ValueError('Retained qualification requires the native Case adapter and separate live authorization')
    _check_authority(plan, authority)
    identity = value_digest([_KIND, TypeAdapter(Key).validate_python(key)])[:32]
    directory = _directory(root, identity)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    with locked(directory / '.qualification.lock'):
        put_record(directory / 'submission.json', {'plan': plan.model_dump(mode='json'), 'plan_digest': plan.digest,
                                                   'authority': authority.model_dump(mode='json') if authority else None})
        if authority:
            bind_live_authority(root, identity, authority, kind=_KIND)
        journal = Journal(directory, plan.limits, provider, kind=_KIND)
        journal.reconcile_live()
        if not (directory / 'result.json').exists():
            put_record(directory / 'result.json', _assess(donor, journal))
        return _verify(donor, directory)


def verify(root: Path, history: Path, assessment: Path, identity: str) -> dict:
    directory = _directory(root, identity)
    plan = RetainedQualificationPlan.model_validate(read_record(directory / 'submission.json')['plan'])
    return _verify(_committed_donor(root, history, assessment, plan), directory)


def _directory(root: Path, identity: str) -> Path:
    return private_root(root) / _KIND / TypeAdapter(Key).validate_python(identity)


def _committed_donor(root: Path, history: Path, assessment: Path, plan: RetainedQualificationPlan) -> _Donor:
    _separate_custody(root, history)
    _separate_custody(root, assessment)
    donor = _donor(history, assessment, plan.donor_id)
    if donor.plan != plan:
        raise JournalIntegrityError('Retained qualification plan or donor commitment differs')
    return donor


def _check_authority(plan: RetainedQualificationPlan, authority: LiveAuthority | None) -> None:
    if authority and (authority.plan_digest != plan.digest or authority.task_cap != plan.limits.attempts
                      or not authority.approval_reference.strip()):
        raise ValueError('Retained qualification authorization must bind the exact plan and attempt cap')


def _verify(donor: _Donor, directory: Path) -> dict:
    binding = read_record(directory / 'submission.json')
    plan = donor.plan
    if binding['plan'] != plan.model_dump(mode='json') or binding['plan_digest'] != plan.digest:
        raise JournalIntegrityError('Retained qualification submission differs')
    _check_authority(plan, LiveAuthority.model_validate(binding['authority']) if binding['authority'] else None)
    journal = Journal(directory, plan.limits, None, replay=True, kind=_KIND)
    journal.reconcile_live()
    result = read_record(directory / 'result.json')
    if result['receipt_digests'] != journal.digests() or _assess(donor, journal) != result:
        raise JournalIntegrityError('Retained qualification differs from provider-free replay')
    return result
