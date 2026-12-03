"""LangGraph orchestration for one PCG documentary history."""
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, TypedDict, TypeVar

from benchmark_v3.exploratory_consensus import Citation, Position, Review
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from private_client_graph.extraction.recovery_search import scan_recovery_sources
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.models.source import Source
from private_client_graph.models.types import RelationshipType
from private_client_graph.research.retained_inputs import value_digest

from .contracts import (Adjudication, CaseRequest, Contract, Dispute, DisputeKind, DisputeReview, DocumentaryText, MatterPlan,
                        ModelRoute, Reference, Stage, Triage)
from .providers import Packet, ProviderResponse
from .qualification import adjudication_input, exact, qualify, votes
from .reviewer import ReviewerResponse, canonicalize_review
from .storage import DefinitiveConnectionFailure, Journal, put_record, read_record, retry_slot


PROMPTS = {
    'design': ('Design one entirely fictional, realistic private-client documentary history. Follow the brief '
               'without prescribing relationships or candidate performance. Give each Source a credible business '
               'purpose and dated participant-local knowledge. Order prior correspondence before use. Avoid '
               'artificial shortcuts, padding and copies of prior histories. Use documentary_independence to '
               'explain how this history differs from the supplied summaries, including documentary mechanisms '
               'rather than renamed parties. State when the inventory gives no basis for comparison.'),
    'author': ('Write this fictional Source in the participant’s voice using only the as-of knowledge and '
               'applicable received correspondence. Avoid answer-key cues. Return exactly one JSON object '
               'with two top-level string fields: title (the authentic document title) and text (the full body). '
               'Use escaped newlines inside JSON strings. Do not return the schema, a wrapper, code fences, or '
               'commentary. Generic example of the output format only: '
               '{"title":"Delivery confirmation","text":"I received the signed copy on Tuesday."}'),
    'review': ('Independently infer in-scope relationships at the cutoff from the documentary Sources. Use exact '
               'documentary person or trust labels consistently, including their spelling and punctuation. The '
               'source and target fields name the first and second entity. Use documentary Source IDs only in '
               'citation source_id fields. If a label is ambiguous, record the uncertainty instead of guessing '
               'which entity it identifies. For parent_of put parent first and child second. For settlor_of, trustee_of and '
               'beneficiary_of put the person first and the trust second. For symmetric spouse_of and sibling_of '
               'put the endpoint names in ascending order and treat the reverse order as the same proposition. '
               'Give exactly one opinion per canonical (source, predicate, target), including across documents, '
               'dates and evidence routes. Keep one timing assertion about the relationship at the cutoff and '
               'explain distinct dated events in the rationale. Decide one position at the cutoff: support, reject or uncertain. '
               'Explain evidence for and against a position in its reason or the unresolved/contradictions lists; '
               'omit propositions you did not assess. Cite exact Source body text and keep distinct routes as '
               'separate objects in the same opinion. Use empty lists when appropriate. Return exactly one JSON '
               'object with relationships, unresolved and contradictions. Do not include a wrapper, code fences '
               'or trailing commentary. Keep reasons concise. Generic example of the format only; use no example '
               'names, quotations or IDs in your review: '
               '{"relationships":[{"source":"Avery Park","predicate":"parent_of","target":"Casey Park",'
               '"position":"support","confidence":"high","timing":"Recorded before cutoff",'
               '"reason":"Signed record identifies the parent.","routes":[{"complete":true,"members":'
               '[{"source_id":"EXAMPLE","quote":"Avery Park is Casey Park’s parent."}]}]}],'
               '"unresolved":[],"contradictions":[]}'),
    'adjudicate': ('Decide what each specified majority proposition is established by, without inferring from '
                   'vote strength. Use only the complete frozen Sources at the cutoff. Require exact body '
                   'quotes. Distinguish support from sufficient proof. Give each essential member a material '
                   'role and keep distinct sufficient alternatives intact. Search for a simpler or single-Source '
                   'proof before declaring a target Multi-Source. Report inspected Sources and search limits.'),
    'search_plan': ('Suggest a bounded list of literal search terms to find other or simpler documentary '
                    'proofs for these propositions, especially a complete single-Source proof.'),
    'triage': ('Independently assess every issue from the frozen Sources at the cutoff. Return exactly one '
               'reasoned disposition per issue ID. Use resolved for an issue closed consistently with the '
               'reference, immaterial for an issue that cannot change it, and unresolved for a material '
               'issue that persists, including a credible relationship below the admission threshold. Distinguish '
               'ordinary documentary ambiguity from defects of construction. Mark a repair only for a specific '
               'independently evidenced construction defect. Cite the defect in exact body text. A disagreement '
               'about the reference is not itself a construction defect.'),
}

T = TypeVar('T', bound=BaseModel)
Item = TypeVar('Item')
Result = TypeVar('Result')


class SearchTerms(Contract):
    terms: tuple[Annotated[str, Field(min_length=1, max_length=160, pattern=r'\S')], ...] = Field(max_length=8)


@dataclass(frozen=True)
class PhraseHint:
    id: str
    text: str
    kind: str = 'phrase'


@dataclass(frozen=True)
class EvidenceSearch:
    hints: tuple[PhraseHint, ...]
    flag_id: str = 'reference-adjudication'


class State(TypedDict, total=False):
    matter: dict[str, Any]
    inventory: list[dict]
    authored: dict[str, dict]
    sources: list[dict]
    reviews: dict[str, dict]
    revision: int
    reference: dict
    repair_source: str | None
    defect: str | None
    diagnostic: bool


def case_graph(request: CaseRequest, journal: Journal, checkpointer=None):
    builder = StateGraph(State)
    builder.add_node('design', lambda state: _design(request, journal, state))
    builder.add_node('authors', lambda state: _authors(request, journal, state))
    builder.add_node('freeze', lambda state: _freeze(journal, state))
    builder.add_node('review', lambda state: _review(request, journal, state))
    builder.add_node('adjudicate', lambda state: _adjudicate(request, journal, state))
    builder.add_node('triage', lambda state: _triage(request, journal, state))
    builder.add_edge(START, 'design')
    builder.add_edge('design', 'authors')
    builder.add_edge('authors', 'freeze')
    builder.add_edge('freeze', 'review')
    builder.add_edge('review', 'adjudicate')
    builder.add_edge('adjudicate', 'triage')
    builder.add_conditional_edges('triage', lambda state: (
        'authors' if state['repair_source'] and state['revision'] <= request.limits.repairs else END
    ))
    return builder.compile(checkpointer=checkpointer)


def _design(request: CaseRequest, journal: Journal, state: State) -> State:
    profile = request.qualification
    if not journal.has_attempt('design'):
        stage_routes = [*([profile.author] * profile.max_sources), *[seat.route for seat in profile.seats]]
        routes = [profile.designer, *(stage_routes * (1 + request.limits.output_retries)),
                  profile.adjudicator, profile.adjudicator]
        if profile.search_followup:
            routes.append(profile.adjudicator)
        journal.require_capacity(len(routes), sum((route.reservation for route in routes), Decimal(0)))
        journal.commit_qualification_path(len(routes))
    inputs = {'hypothesis': request.hypothesis.model_dump() if request.hypothesis else None,
              'documentary_brief': request.documentary_brief, 'preferences': request.preferences,
              'criteria': [criterion.model_dump() for criterion in request.criteria],
              'inventory': state['inventory'], 'max_sources': profile.max_sources}
    plan = _ask(journal, 'design', 'design', inputs, profile.designer, MatterPlan)
    if len(plan.sources) > profile.max_sources:
        raise ValueError('Matter plan exceeds the committed Source limit')
    return {'matter': plan.model_dump(mode='json'), 'authored': {}, 'revision': 0}


def _authors(request: CaseRequest, journal: Journal, state: State) -> State:
    plan = MatterPlan.model_validate(state['matter'])
    outputs = dict(state['authored'])
    revision = state['revision']
    changed = {state.get('repair_source')} if revision else set()
    if changed:
        for brief in plan.sources:
            if changed.intersection(brief.received):
                changed.add(brief.id)
        outputs = {key: document for key, document in outputs.items() if key not in changed}

    def author(brief):
        payload = {'participant': brief.participant, 'date': brief.date.isoformat(), 'purpose': brief.purpose,
                   'known_facts': brief.known_facts, 'received': [outputs[key] for key in brief.received]}
        if brief.id == state.get('repair_source'):
            payload['documentary_defect'] = state['defect']
        answer = _ask(journal, f'r{revision}-author-{brief.id}', 'author', payload,
                      request.qualification.author, DocumentaryText)
        return brief.id, answer.model_dump()

    while len(outputs) != len(plan.sources):
        ready = [brief for brief in plan.sources if brief.id not in outputs and set(brief.received) <= outputs.keys()]
        outputs.update(_parallel(ready, request.limits.parallelism, author))
    return {'authored': outputs}


def _freeze(journal: Journal, state: State) -> State:
    plan = MatterPlan.model_validate(state['matter'])
    sources = [Source(id=brief.id, **state['authored'][brief.id]).model_dump() for brief in plan.sources]
    path = journal.directory / f'sources-{state["revision"]}.json'
    record = {'sources': sources, 'cutoff': plan.cutoff.isoformat()}
    if journal.replay:
        if read_record(path) != record:
            raise ValueError('Frozen Sources differ from the author receipts')
    else:
        put_record(path, record)
    return {'sources': sources}


def _documentary_input(state: State) -> dict:
    return {'sources': state['sources'], 'cutoff': state['matter']['cutoff'],
            'ontology': TypeAdapter(RelationshipType).json_schema()['enum']}


def _review(request: CaseRequest, journal: Journal, state: State) -> State:
    documentary = _documentary_input(state)
    source_ids = tuple(source['id'] for source in documentary['sources'])

    def read(seat):
        response = _ask(journal, f'r{state["revision"]}-review-{seat.id}', 'review',
                        documentary, seat.route, ReviewerResponse)
        review = canonicalize_review(response, source_ids=source_ids)
        return seat.id, review.model_dump(mode='json')
    results = _parallel(request.qualification.seats, request.limits.parallelism, read)
    return {'reviews': dict(results)}


def _adjudicate(request: CaseRequest, journal: Journal, state: State) -> State:
    sources = tuple(Source.model_validate(row) for row in state['sources'])
    reviews = {key: Review.model_validate(row) for key, row in state['reviews'].items()}
    profile = request.qualification
    inputs = {**_documentary_input(state), 'propositions': adjudication_input(reviews, sources, profile.threshold)}
    prefix = f'r{state["revision"]}'
    if profile.search_followup:
        terms = _ask(journal, f'{prefix}-search', 'search_plan', inputs, profile.adjudicator, SearchTerms)
        search = EvidenceSearch(tuple(PhraseHint(f'h{index}', term) for index, term in enumerate(terms.terms, 1)))
        inputs['search'] = scan_recovery_sources(search, sources).model_dump(mode='json')
    ruling = _ask(journal, f'{prefix}-adjudicate', 'adjudicate', inputs, profile.adjudicator, Adjudication)
    reference = qualify(sources, date.fromisoformat(state['matter']['cutoff']), reviews, profile.threshold, ruling)
    return {'reference': reference.model_dump(mode='json')}


def _triage(request: CaseRequest, journal: Journal, state: State) -> State:
    reference = Reference.model_validate(state['reference'])
    issues = _disputes(reference, request.qualification.threshold)
    if not issues:
        return {'repair_source': None, 'diagnostic': False}
    inputs = {**_documentary_input(state), 'issues': [issue.model_dump(mode='json') for issue in issues]}
    triage = _ask(journal, f'r{state["revision"]}-triage', 'triage', inputs,
                  request.qualification.adjudicator, Triage)
    if (len(triage.dispositions) != len(issues)
            or {row.issue_id for row in triage.dispositions} != {issue.id for issue in issues}):
        raise ValueError('Qualification requires exactly one disposition per issue')
    sources = {source.id: source.text for source in reference.sources}
    marks_defect = any(row.decision == 'construction_defect' for row in triage.dispositions)
    if marks_defect != bool(triage.defective_source) or (marks_defect and (
            triage.defective_source not in sources or not triage.defect or not triage.documentary_basis
            or any(not exact(member, sources) for member in triage.documentary_basis))):
        raise ValueError('Construction repairs require exact defect evidence and an identified Source')

    report = DisputeReview(revision=state['revision'], issues=issues, assessment=triage)
    path = journal.directory / f'disputes-{state["revision"]}.json'
    record = report.model_dump(mode='json')
    if journal.replay:
        if read_record(path) != record:
            raise ValueError('Retained dispute dispositions differ from replay')
    else:
        put_record(path, record)
    if triage.defective_source and state['revision'] < request.limits.repairs:
        return {'repair_source': triage.defective_source, 'defect': triage.defect,
                'revision': state['revision'] + 1, 'diagnostic': True}
    diagnostic = (marks_defect or any(issue.kind == 'unresolved_ruling' for issue in issues)
                  or any(row.decision == 'unresolved' for row in triage.dispositions))
    return {'repair_source': None, 'diagnostic': diagnostic}


def _disputes(reference: Reference, threshold: int) -> tuple[Dispute, ...]:
    rows = {row.edge: row for row in reference.votes}
    sources = {source.id: source.text for source in reference.sources}
    issues: dict[str, Dispute] = {}

    def add(kind: DisputeKind, reason: str, *, edge: SemanticEdge | None = None,
            position: Position | None = None, routes: tuple[tuple[Citation, ...], ...] = ()) -> None:
        route_identity = [[member.model_dump() for member in route] for route in routes]
        identity = value_digest([kind, edge, position, reason, route_identity])[:24]
        issues[identity] = Dispute(id=identity, kind=kind, edge=edge, position=position, reason=reason, routes=routes)

    for review in reference.reviews.values():
        for opinion in review.relationships:
            majority = rows[opinion.edge].counts['support'] >= threshold
            if majority == (opinion.position == 'support'):
                continue
            routes = tuple(tuple(route.members) for route in opinion.routes
                           if all(exact(member, sources) for member in route.members))
            kind: DisputeKind = 'majority_objection' if majority else 'minority_proposition'
            add(kind, opinion.reason, edge=opinion.edge, position=opinion.position, routes=routes)
        for reason in review.contradictions:
            add('documentary_contradiction', reason)
        for reason in review.unresolved:
            add('open_question', reason)
    for ruling in reference.adjudication.rulings:
        if ruling.decision == 'unresolved':
            add('unresolved_ruling', ruling.reason, edge=ruling.edge)
    return tuple(issue for _, issue in sorted(issues.items()))


class OutputContractFailure(ValueError):
    def __init__(self, reason: str, *, retryable: bool):
        super().__init__(reason)
        self.retryable = retryable


def stage_packet(stage: Stage, payload: dict, route: ModelRoute, contract: type[BaseModel]) -> Packet:
    schema = contract.model_json_schema()
    native = stage in {'author', 'review'}
    if native:
        _portable_schema(schema)
    return Packet(stage=stage, route=route, prompt=PROMPTS[stage], payload=payload, output_schema=schema,
                  response_mode='json_schema' if native else 'json_object')


def _portable_schema(schema: dict) -> None:
    # Use the structural common subset on the wire. Full constraints still apply locally.
    for keyword in ('title', 'minLength', 'minItems', 'pattern'):
        schema.pop(keyword, None)
    for children in (schema.get('properties', {}), schema.get('$defs', {})):
        for child in children.values():
            _portable_schema(child)
    if 'items' in schema:
        _portable_schema(schema['items'])


def validate_stage_output(response: ProviderResponse, contract: type[T]) -> T:
    if response.finish_reason not in {None, 'stop'}:
        raise OutputContractFailure(f'Provider completion ended with {response.finish_reason}',
                                    retryable=response.finish_reason == 'length')
    if response.output_error:
        raise OutputContractFailure(f'Provider response violates JSON output contract: {response.output_error}',
                                    retryable=response.output_error != 'duplicate_json_key')
    try:
        return contract.model_validate(response.output)
    except ValidationError as error:
        # Model validators reject invalid identities or conflicting/duplicate canonical positions.
        # Re-sampling those replies could select a different substantive judgment.
        retryable = all(item['type'] != 'value_error' for item in error.errors(include_url=False))
        raise OutputContractFailure(str(error), retryable=retryable) from error


def _ask(journal: Journal, slot: str, stage: Stage, payload: dict, route: ModelRoute, contract: type[T]) -> T:
    packet = stage_packet(stage, payload, route, contract)
    if packet.response_mode != 'json_schema':
        return contract.model_validate(journal.attempt(slot, packet).output)
    try:
        return validate_stage_output(journal.attempt(slot, packet), contract)
    except (DefinitiveConnectionFailure, OutputContractFailure) as error:
        if not journal.limits.output_retries or (isinstance(error, OutputContractFailure) and not error.retryable):
            raise
    return validate_stage_output(journal.attempt(retry_slot(slot), packet), contract)


def _parallel(items: Iterable[Item], limit: int, call: Callable[[Item], Result]) -> list[Result]:
    with ThreadPoolExecutor(max_workers=limit) as executor:
        return list(executor.map(call, items))
