"""Continue one exhausted blind quotation task in separate development custody."""
import argparse
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
import json
import os
from pathlib import Path
from typing import Literal

from benchmark_v3.exploratory_consensus import Review
from pydantic import TypeAdapter, ValidationError

from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.retained_inputs import value_digest

from .agent_execution import _action_packet, _apply_turn, _diagnostic, _draft_state, _strict_action_literals, _time_exhausted
from .artifact_tools import (
    AgentTurn, ArtifactTools, CorrectQuotations, DeclareInability, Inspect, ReadSource, RejectedAction, SearchSources,
    Validate,
)
from .case import CasePlan, preflight_case, verify_case
from .contracts import CaseRequest, Contract, Key, Limits, ToolExecutionPolicy
from .providers import CaseProvider, OpenRouter, Packet, ProviderResponse, input_fits, packet_wire_input
from .qualification import votes
from .remediation import Diagnostic, RemediationFailure, portable_schema
from .reviewer import ReviewerResponse, canonicalize_review
from .storage import AttemptFailure, Cancelled, Journal, LiveAuthority, bind_live_authority, case_dir, locked, private_root
from .storage import put_record, read_record
from .workflow import State, _adjudicate, _triage, stage_packet

_KIND = 'v5-diagnostic-continuation'
_SHARED_CORRECTIONS = 6
_REVIEW_SECONDS = 720
_EVIDENCE_SECONDS = 540
_LIMITS = Limits(attempts=11, max_usd=Decimal('1.062912'), seconds=2700, repairs=0, parallelism=1,
                 tool_execution=ToolExecutionPolicy(stages=('review',), model_turns=6, tool_actions=6,
                                                     input_tokens=196_608, output_tokens=49_152,
                                                     seconds=_REVIEW_SECONDS))
_QUOTE_TOOLS = (Inspect, ReadSource, SearchSources, Validate, CorrectQuotations, DeclareInability)


class DiagnosticPlan(Contract):
    version: Literal['pcg-v5-diagnostic-continuation-v1'] = 'pcg-v5-diagnostic-continuation-v1'
    parent_case: Key
    reviewer: Key
    parent_commitment: str
    execution_contract: str
    limits: Limits = _LIMITS

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


class QuoteTurn(AgentTurn):
    action: Inspect | ReadSource | SearchSources | Validate | CorrectQuotations | DeclareInability


class _QuotationTools(ArtifactTools[ReviewerResponse]):
    def apply(self, action, draft, issue):
        if not isinstance(action, _QUOTE_TOOLS):
            raise RejectedAction('This diagnostic authorizes only observations and diagnosed quotation edits')
        return super().apply(action, draft, issue)


@dataclass(frozen=True)
class _Parent:
    plan: DiagnosticPlan
    request: CaseRequest
    packet: Packet
    draft: dict
    diagnostic: Diagnostic
    prior_actions: list[dict]
    feedback: dict
    sibling_reviews: dict[str, Review]


def prepare(history: Path, parent_case: str, reviewer: str) -> DiagnosticPlan:
    return _verified_parent(history, parent_case, reviewer).plan


def run(root: Path, history: Path, plan: DiagnosticPlan, request_key: str, provider: CaseProvider,
        *, authority: LiveAuthority | None = None) -> dict:
    _separate_custody(root, history)
    if isinstance(provider, OpenRouter) != (authority is not None):
        raise ValueError('Live diagnostic execution requires separate authority')
    _check_authority(plan, authority)
    parent = _verified_parent(history, plan.parent_case, plan.reviewer)
    if plan != parent.plan:
        raise ValueError('Diagnostic plan differs from its verified parent or execution contract')
    identity = value_digest([_KIND, TypeAdapter(Key).validate_python(request_key)])[:32]
    directory = _directory(root, identity)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    with locked(directory / '.diagnostic.lock'):
        put_record(directory / 'submission.json', {
            'plan': plan.model_dump(mode='json'), 'plan_digest': plan.digest,
            'authority': authority.model_dump(mode='json') if authority else None,
        })
        if authority:
            bind_live_authority(root, identity, authority, kind=_KIND)
        journal = Journal(directory, plan.limits, provider, kind=_KIND)
        journal.reconcile_live()
        if not (directory / 'result.json').exists():
            put_record(directory / 'result.json', _assess(parent, journal))
        return _verify(parent, directory)


def verify(root: Path, history: Path, identity: str) -> dict:
    _separate_custody(root, history)
    directory = _directory(root, identity)
    binding = read_record(directory / 'submission.json')
    plan = DiagnosticPlan.model_validate(binding['plan'])
    parent = _verified_parent(history, plan.parent_case, plan.reviewer)
    return _verify(parent, directory)


def _verify(parent: _Parent, directory: Path) -> dict:
    binding = read_record(directory / 'submission.json')
    plan = parent.plan
    if binding['plan'] != plan.model_dump(mode='json') or binding['plan_digest'] != plan.digest:
        raise ValueError('Retained diagnostic commitment differs')
    authority = LiveAuthority.model_validate(binding['authority']) if binding['authority'] else None
    _check_authority(plan, authority)
    journal = Journal(directory, plan.limits, None, kind=_KIND, replay=True)
    journal.reconcile_live()
    recorded = read_record(directory / 'result.json')
    if recorded['receipt_digests'] != journal.digests() or recorded != _assess(parent, journal):
        raise ValueError('Diagnostic result or receipt integrity differs from replay')
    return recorded


def _check_authority(plan: DiagnosticPlan, authority: LiveAuthority | None) -> None:
    if authority and (authority.plan_digest != plan.digest or authority.task_cap != _LIMITS.attempts
                      or not authority.approval_reference.strip()):
        raise ValueError('Diagnostic authority must bind the exact plan and approved attempt cap')


def _directory(root: Path, identity: str) -> Path:
    return private_root(root) / 'v5-diagnostic-continuations' / TypeAdapter(Key).validate_python(identity)


def _separate_custody(root: Path, history: Path) -> None:
    left, right = root.resolve(), history.resolve()
    if left == right or left in right.parents or right in left.parents:
        raise ValueError('Diagnostic work requires separate custody from the historical Case')


def _verified_parent(history: Path, identity: str, reviewer: str) -> _Parent:
    directory = case_dir(history, identity)
    request = CasePlan.model_validate(read_record(directory / 'submission.json')['plan']).request
    profile = request.qualification
    if request.visibility != 'development':
        raise ValueError('Only a development Case is eligible for diagnostic continuation')
    if profile.adjudication_contract:
        raise ValueError('The legacy reviewer diagnostic continuation requires the original adjudication contract')
    result = verify_case(history, identity)
    panel = result.panels[0] if len(result.panels) == 1 else None
    routes = {seat.id: seat.route for seat in profile.seats}
    if (result.disposition != 'diagnostic_only' or result.admission or panel is None or panel.revision != 0
            or len(routes) != 5 or profile.threshold != 3 or not profile.search_followup or request.limits.repairs
            or reviewer not in routes or panel.seats != {seat: 'malformed' if seat == reviewer else 'valid'
                                                         for seat in routes}):
        raise ValueError('Diagnostic continuation requires one malformed seat and four valid retained reviews')
    if (routes[reviewer].reservation > Decimal('0.110592') or profile.adjudicator.reservation > Decimal('0.079872')
            or routes[reviewer].input_limit > 32_768 or routes[reviewer].output_limit > 8192
            or profile.adjudicator.input_limit > 32_768 or profile.adjudicator.output_limit > 4096
            or profile.adjudicator.family in {route.family for route in routes.values()}):
        raise ValueError('Parent routes exceed the diagnostic envelope or adjudicator independence')
    attempts = directory / 'attempts'
    frozen = directory / 'sources-0.json'
    original = read_record(attempts / f'r0-review-{reviewer}.start.json')
    packet = Packet.model_validate(original['request'])
    expected_payload = {**read_record(frozen), 'ontology': packet.payload.get('ontology')}
    if (set(packet.payload) != {'sources', 'cutoff', 'ontology'} or packet.payload != expected_payload
            or packet != stage_packet('review', expected_payload, routes[reviewer], ReviewerResponse)):
        raise ValueError('Retained reviewer packet differs from the frozen input or route')

    terminal = read_record(attempts / f'r0-review-{reviewer}.terminal.json')
    issue = Diagnostic.model_validate(terminal['diagnostic'])
    draft = terminal['draft']
    tools = _tools(packet)
    observed, _ = tools.assess(ProviderResponse(output=draft))
    if terminal['agent_outcome'] != 'individual_budget' or issue.kind != 'quotation' or observed != issue:
        raise ValueError('Only a verified exhausted quotation draft is eligible for recovery')
    for citation_path in issue.paths:
        citation = draft
        for part in citation_path:
            citation = citation[part]
        if citation['source_id'] not in tools.sources:
            raise ValueError('Each diagnosed citation must retain a known Source ID')
    prior_actions, feedback = _reviewer_history(attempts, reviewer)
    siblings = _read_siblings(attempts, reviewer, routes.keys(), tools)
    if votes(siblings) != panel.votes:
        raise ValueError('Retained sibling votes differ from the sealed result')
    commitments = [checksum(path.read_bytes()) for path in
                   (directory / 'submission.json', directory / 'result.json', frozen)]
    plan = DiagnosticPlan(parent_case=identity, reviewer=reviewer, parent_commitment=value_digest(commitments),
                          execution_contract=value_digest([preflight_case(CaseRequest()).digest,
                                                           checksum(Path(__file__).read_bytes())]))
    return _Parent(plan, request, packet, draft, issue, prior_actions, feedback, siblings)


def _reviewer_history(attempts: Path, reviewer: str) -> tuple[list[dict], dict]:
    history = []
    feedback: dict = {}
    for path in sorted(attempts.glob(f'agent-r0-review-{reviewer}-*.start.json')):
        turn = path.name.removesuffix('.start.json')
        if not (attempts / f'{turn}.result.json').exists():
            raise ValueError('A prior reviewer attempt is uncertain')
        record = read_record(attempts / f'{turn}.tool.json')
        proposal = record.get('proposal') or {}
        feedback = record['feedback']
        history.append({'tool': (proposal.get('action') or {}).get('tool'), 'status': feedback['status'],
                        'reason': feedback.get('reason'), 'reflection': proposal.get('reflection')})
    return history, feedback


def _read_siblings(attempts: Path, reviewer: str, seats: Iterable[str],
                   tools: ArtifactTools[ReviewerResponse]) -> dict[str, Review]:
    retained = {}
    for seat in seats:
        if seat != reviewer:
            value = read_record(attempts / f'r0-review-{seat}.terminal.json')['artifact']
            issue, validated = tools.assess(ProviderResponse(output=value))
            if issue or validated is None:
                raise ValueError('A retained sibling review fails the original validator')
            retained[seat] = canonicalize_review(validated, source_ids=tuple(tools.sources))
    return retained


def _tools(packet: Packet) -> _QuotationTools:
    sources = {source['id']: source['text'] for source in packet.payload['sources']}

    def validate(value: ReviewerResponse) -> None:
        canonicalize_review(value, source_ids=tuple(sources))

    return _QuotationTools('review', ReviewerResponse, sources, False, validate)


def _recover(parent: _Parent, journal: Journal) -> Review | None:
    tools = _tools(parent.packet)
    policy = journal.limits.tool_execution
    assert policy
    schema = QuoteTurn.model_json_schema()
    portable_schema(schema, explicit_fields=True)
    _strict_action_literals(schema)
    state = _draft_state(parent.draft, parent.diagnostic)
    state['feedback'] = parent.feedback
    for turn in range(1, _SHARED_CORRECTIONS + 1):
        slot = f'reviewer-correction-{turn}'
        if _time_exhausted(journal, 'seeded-reviewer', slot, _REVIEW_SECONDS):
            break
        packet = _action_packet(parent.packet, state, _SHARED_CORRECTIONS, policy)
        packet.payload['task']['prior_actions'] = parent.prior_actions
        packet = packet.model_copy(update={
            'output_schema': schema,
            'prompt': parent.packet.prompt + '\nContinue your own retained quotation repair. Return a short '
            'reflection and one typed action. Use your diagnostic and previous tool feedback to replan. '
            'Keep every citation Source ID and substantive judgment. Select exact spans only for diagnosed paths. '
            'Use a passage ID from a tool result or absolute zero-based character offsets with an exclusive end. '
            'The frozen text is already in your packet. Read or search it with the tools if needed. '
            'A corrected draft completes automatically when validation passes.',
        })
        if not input_fits(packet, *packet_wire_input(packet)):
            raise RemediationFailure('Seeded reviewer packet exceeds the committed input envelope', diagnostic=True)
        state = _apply_turn(journal, slot, tools, state, turn, journal.attempt(slot, packet))
        if state.get('accepted'):
            return canonicalize_review(ReviewerResponse.model_validate(state['draft']), source_ids=tuple(tools.sources))
        if 'terminal' in state:
            break
    journal.retain('reviewer-terminal.json', {'draft': state['draft'], 'feedback': state['feedback'],
                                             'diagnostic': _diagnostic(state.get('issue')),
                                             'terminal': state.get('terminal', 'Review allowance exhausted')})
    return None


def _spent(directory: Path, prefix: str) -> int:
    return len(list((directory / 'attempts').glob(f'{prefix}-*.start.json')))


def _assessment_journal(journal: Journal, stage: Literal['adjudicate', 'triage'], flex: int) -> Journal:
    count = min(3, 1 + flex)
    journal.retain(f'{stage}.allocation.json', {'flex_remaining': flex, 'corrective_turns': count})
    policy = ToolExecutionPolicy(stages=(stage,), model_turns=count, tool_actions=count, seconds=_EVIDENCE_SECONDS)
    limits = journal.limits.model_copy(update={'tool_execution': policy})
    return Journal(journal.directory, limits, journal.provider, replay=journal.replay, kind=_KIND)


def _assess(parent: _Parent, journal: Journal) -> dict:
    reviews = dict(parent.sibling_reviews)
    state: State = {}
    disposition, reason = 'incomplete_panel', 'The exhausted seat remains invalid'
    try:
        corrected = _recover(parent, journal)
        if corrected is not None:
            reviews[parent.plan.reviewer] = corrected
            if reviews.keys() != {seat.id for seat in parent.request.qualification.seats}:
                raise ValueError('The original complete five-seat panel is required')
            disposition, reason = 'assessment_failed', 'Assessment did not complete'
            state = {'sources': parent.packet.payload['sources'], 'matter': {'cutoff': parent.packet.payload['cutoff']},
                     'reviews': {seat: review.model_dump(mode='json') for seat, review in sorted(reviews.items())},
                     'revision': 0}
            flex = _SHARED_CORRECTIONS - _spent(journal.directory, 'reviewer-correction')
            state.update(_adjudicate(parent.request, _assessment_journal(journal, 'adjudicate', flex), state))
            flex -= max(0, _spent(journal.directory, 'agent-r0-adjudicate') - 1)
            triage = _triage(parent.request, _assessment_journal(journal, 'triage', flex), state)
            disposition, reason = ('unresolved_diagnostic', 'Material documentary issues remain') if triage['diagnostic'] else (
                'qualified_diagnostic', 'The frozen panel and independent assessment completed')
    except (AttemptFailure, RemediationFailure, BudgetExceeded, Cancelled, ValidationError) as error:
        reason = str(error)
    attempts, reserved, reported = journal.usage()
    return {
        'id': journal.directory.name, 'parent_case': parent.plan.parent_case, 'plan_digest': parent.plan.digest,
        'disposition': disposition, 'reason': reason, 'validated_seats': sorted(reviews),
        'votes': [row.model_dump(mode='json') for row in votes(reviews)], 'reference': state.get('reference'),
        'disputes': [read_record(path) for path in sorted(journal.directory.glob('disputes-*.json'))],
        'attempts': attempts, 'reserved_usd': str(reserved), 'reported_usd': str(reported) if reported is not None else None,
        'receipt_digests': journal.digests(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', required=True, type=Path)
    actions = parser.add_subparsers(dest='action', required=True)
    plan = actions.add_parser('prepare')
    plan.add_argument('case_id')
    plan.add_argument('reviewer')
    execute = actions.add_parser('run')
    execute.add_argument('root', type=Path)
    execute.add_argument('plan', type=Path)
    execute.add_argument('request_key')
    execute.add_argument('--approved-digest', required=True)
    execute.add_argument('--approval-reference', required=True)
    replay = actions.add_parser('verify')
    replay.add_argument('root', type=Path)
    replay.add_argument('identity')
    args = parser.parse_args()
    if args.action == 'prepare':
        resolved = prepare(args.history, args.case_id, args.reviewer)
        result = {'digest': resolved.digest, **resolved.model_dump(mode='json')}
    elif args.action == 'run':
        binding = read_record(args.plan)
        binding.pop('digest', None)
        resolved = DiagnosticPlan.model_validate(binding)
        authority = LiveAuthority(plan_digest=args.approved_digest, approval_reference=args.approval_reference,
                                  task_cap=_LIMITS.attempts)
        result = run(args.root, args.history, resolved, args.request_key,
                     OpenRouter(os.environ.get('OPENROUTER_API_KEY', '')), authority=authority)
    else:
        result = verify(args.root, args.history, args.identity)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
