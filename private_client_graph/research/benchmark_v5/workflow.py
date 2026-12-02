"""LangGraph orchestration for one PCG documentary history."""
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
import re
from typing import Any, TypedDict, TypeVar

from benchmark_v3.exploratory_consensus import Review
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, TypeAdapter

from private_client_graph.models.source import Source
from private_client_graph.models.types import RelationshipType

from .contracts import (Adjudication, CaseRequest, Contract, DocumentaryText, MatterPlan,
                        ModelRoute, Reference, Stage, Text, Triage)
from .providers import Packet
from .qualification import adjudication_input, exact, qualify, votes
from .storage import Journal, put_record, read_record


PROMPTS = {
    'design': ('Design one entirely fictional, realistic private-client documentary history. Follow the brief '
               'without prescribing relationships or candidate performance. Give each Source a credible business '
               'purpose and dated participant-local knowledge. Order prior correspondence before use. Avoid '
               'artificial shortcuts, padding and copies of prior histories.'),
    'author': ('Write this fictional Source in the participant’s voice using only the as-of knowledge and '
               'applicable received correspondence. Write the authentic title and body without answer-key cues.'),
    'review': ('Independently infer in-scope canonical endpoint names and relationships at the cutoff from the '
               'documentary Sources. Distinguish support, rejection, uncertainty and omission. Cite exact body '
               'text and keep alternatives intact. Record contradictory evidence and unresolved issues.'),
    'adjudicate': ('Decide what each specified majority proposition is established by, without inferring from '
                   'vote strength. Use only the complete frozen Sources at the cutoff. Require exact body '
                   'quotes. Distinguish support from sufficient proof. Give each essential member a material '
                   'role and keep distinct sufficient alternatives intact. Search for a simpler or single-Source '
                   'proof before declaring a target Multi-Source. Report inspected Sources and search limits.'),
    'search_plan': ('Suggest a bounded list of literal search terms to find other or simpler documentary '
                    'proofs for these propositions, especially a complete single-Source proof.'),
    'triage': ('Independently assess material objections from the frozen Sources at the cutoff. Distinguish '
               'ordinary documentary ambiguity from defects of construction. Mark a repair only for a specific '
               'independently evidenced construction defect. Cite the defect in exact body text. A disagreement '
               'about the reference is not itself a construction defect.'),
}

T = TypeVar('T', bound=BaseModel)
Item = TypeVar('Item')
Result = TypeVar('Result')


class SearchTerms(Contract):
    terms: tuple[Text, ...] = Field(max_length=8)


class State(TypedDict, total=False):
    matter: dict[str, Any]
    inventory: list[dict]
    authored: dict[str, dict]
    sources: list[dict]
    reviews: dict[str, dict]
    revision: int
    reference: dict
    triage: dict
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
        routes = [profile.designer, *([profile.author] * profile.max_sources), *[r.route for r in profile.seats],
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
    def read(seat):
        response = _ask(journal, f'r{state["revision"]}-review-{seat.id}', 'review',
                        _documentary_input(state), seat.route, Review)
        return seat.id, response.model_dump(mode='json')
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
        inputs['search'] = _search(sources, terms)
    ruling = _ask(journal, f'{prefix}-adjudicate', 'adjudicate', inputs, profile.adjudicator, Adjudication)
    reference = qualify(sources, date.fromisoformat(state['matter']['cutoff']), reviews, profile.threshold, ruling)
    return {'reference': reference.model_dump(mode='json')}


def _triage(request: CaseRequest, journal: Journal, state: State) -> State:
    reference = Reference.model_validate(state['reference'])
    rows = {row.edge: row for row in reference.votes}
    sources = {source.id: source.text for source in reference.sources}
    cited_objections = []
    for review in reference.reviews.values():
        for opinion in review.relationships:
            row = rows[opinion.edge]
            majority = row.counts['support'] >= request.qualification.threshold
            if majority == (opinion.position == 'support'):
                continue
            routes = [[member.model_dump() for member in route.members] for route in opinion.routes
                      if all(exact(member, sources) for member in route.members)]
            if routes or opinion.position == 'reject':
                item = {'edge': opinion.edge, 'position': opinion.position,
                        'reason': opinion.reason, 'routes': routes}
                if item not in cited_objections:
                    cited_objections.append(item)
    open_rulings = [ruling.edge for ruling in reference.adjudication.rulings if ruling.decision == 'unresolved']
    contradictions = sorted({reason for review in reference.reviews.values() for reason in review.contradictions})
    open_questions = sorted({reason for review in reference.reviews.values() for reason in review.unresolved})
    if not (cited_objections or open_rulings or contradictions or open_questions):
        return {'repair_source': None, 'diagnostic': False}
    inputs = {**_documentary_input(state), 'objections': cited_objections,
              'unresolved_propositions': open_rulings, 'contradictions': contradictions, 'open_questions': open_questions}
    triage = _ask(journal, f'r{state["revision"]}-triage', 'triage', inputs,
                  request.qualification.adjudicator, Triage)
    if triage.defective_source:
        if (triage.defective_source not in sources or not triage.defect or not triage.documentary_basis
                or any(not exact(member, sources) for member in triage.documentary_basis)):
            raise ValueError('Construction repairs require exact defect evidence and an identified Source')
        if state['revision'] < request.limits.repairs:
            return {'repair_source': triage.defective_source, 'defect': triage.defect,
                    'revision': state['revision'] + 1, 'triage': triage.model_dump(), 'diagnostic': True}
    return {'repair_source': None, 'triage': triage.model_dump(),
            'diagnostic': bool(open_rulings or triage.unresolved_disagreement or triage.defective_source)}


def _ask(journal: Journal, slot: str, stage: Stage, payload: dict, route: ModelRoute, contract: type[T]) -> T:
    packet = Packet(stage=stage, route=route, prompt=PROMPTS[stage],
                    payload=payload, output_schema=contract.model_json_schema())
    return contract.model_validate(journal.attempt(slot, packet).output)


def _parallel(items: Iterable[Item], limit: int, call: Callable[[Item], Result]) -> list[Result]:
    with ThreadPoolExecutor(max_workers=limit) as executor:
        return list(executor.map(call, items))


def _search(sources: tuple[Source, ...], terms: SearchTerms) -> dict:
    passages = []
    for source in sources:
        spans = {match.span() for term in terms.terms for match in re.finditer(re.escape(term), source.text, re.I)}
        for start, end in sorted(spans)[:3]:
            left, right = max(0, start - 160), min(len(source.text), end + 160)
            passages.append({'source_id': source.id, 'start': left, 'end': right, 'text': source.text[left:right]})
    return {'terms': terms.terms, 'searched_sources': [source.id for source in sources],
            'passages': passages[:12], 'omitted_passages': max(0, len(passages) - 12)}
