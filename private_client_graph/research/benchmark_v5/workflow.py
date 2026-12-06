"""LangGraph orchestration for one PCG documentary history."""
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, Any, Literal, TypedDict, TypeVar, cast

from benchmark_v3.exploratory_consensus import Citation, Position, Review
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, TypeAdapter

from private_client_graph.extraction.recovery_search import scan_recovery_sources
from private_client_graph.graph import ENDPOINT_TYPES, SYMMETRIC_TYPES
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import BudgetExceeded
from private_client_graph.models.types import RelationshipType
from private_client_graph.research.retained_inputs import value_digest

from .agent_execution import execute_tool_task
from .contracts import (Adjudication, CaseRequest, Contract, Dispute, DisputeKind, DisputeReview, DocumentaryText, Key, MatterPlan,
                        ModelRoute, PairedAdjudication, Qualification, Reference, Stage, Triage)
from .evidence_resources import EVIDENCE_POLICY, attempt_evidence, native_evidence_route
from .providers import Packet, construction_repair_route, supports_frontier_artifacts
from .qualification import adjudication_input, exact, qualify, votes
from .reviewer import ReviewerResponse, canonicalize_review
from .remediation import (ArtifactIssue, Diagnostic, OutputContractFailure, RemediationFailure,
                          execute_task, portable_schema, validate_stage_output as validate_stage_output)
from .vote_comparison import documentary_vote_reviews
from .storage import DefinitiveConnectionFailure, Journal, JournalIntegrityError, put_record, read_record, retry_slot


if TYPE_CHECKING:
    from private_client_graph.extraction.evidence_recovery import RecoverySearchPlan


PROMPTS = {
    'design': ('Design one entirely fictional, realistic history in the supplied private-client documentary domain. '
               'Use the commissioning objective, brief, preferences and typed criteria to choose the situation. '
               'In exploratory mode, choose a plausible setting without a preset hypothesis. For relationship_coverage, '
               'plan Sources that plausibly let reviewers assess in-scope family or trust relationships at the cutoff. '
               'For negative_control, plan a credible contrast testing whether the specified relationship lacks '
               'sufficient documentary support. This objective must be explicitly commissioned. '
               'Use the ontology for scope and canonical meaning. Give each Source a credible business '
               'purpose and dated participant-local knowledge. Order prior correspondence before use. Avoid '
               'artificial shortcuts, padding and copies of prior histories. Use documentary_independence to '
               'explain how this history differs from the supplied summaries, including documentary mechanisms '
               'rather than renamed parties. State when the inventory gives no basis for comparison. '
               'Before returning the plan, check the proposed history against the documentary domain, objective '
               'and each requested criterion. Consider what Sources would realistically be available at the cutoff '
               'and what they could show. Formal proof targets need complete documentary support. Multi-Source targets '
               'need complementary information that no single Source supplies on its own. Revise the proposed history '
               'if its central facts fall outside the ontology or it lacks a plausible way to exercise the brief. '
               'Record the resulting fit and any remaining limitations concisely in coverage_reflection. '
               'Keep the commissioning objective, hypotheses and planning conclusions out of participant briefs '
               'and documents. Treat planned relationships as construction intent. Do not prescribe a reference '
               'answer, force support for a relationship, or predict candidate performance.'),
    'author': ('Write this fictional Source in the participant’s voice using only the as-of knowledge and '
               'applicable received correspondence. For an authorized documentary repair, preserve the unrelated '
               'content of any supplied prior version. Avoid answer-key cues. Return exactly one JSON object '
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
    'utility': ('Independently assess this frozen private-client documentary history for the declared objective. '
                'Assess documentary realism, natural evidence without artificial cues, fit to the PCG ontology, '
                'independence from the supplied portfolio and evaluation contribution. Use not_assessed for '
                'history independence only if the inventory is empty. A deliberately commissioned negative control '
                'can be useful if the absence of support is natural. Explain the basis and limits of your assessment. '
                'Propose an extension basis only for a genuine documentary construction gap grounded in exact '
                'quotations. Preserve ordinary uncertainty and never suggest adding proof merely to settle dissent or '
                'hit a coverage quota.'),
    'coordinate': ('Assess one independent qualification outcome within the committed commissioning objective. '
                   'Choose stop, investigate, repair, reauthor or extend and explain why. Investigate means supply '
                   'literal search terms to inspect existing frozen Sources. Repair and reauthor require an independently '
                   'evidenced construction defect. Extend requires a separately supported documentary reason. '
               'With a construction reflection packet you may inspect with read, submit exact-cited findings for '
               'independent verify, repair independently confirmed targets, or accept if the latest construction '
               'and independent qualification, criteria and utility are all adequate. The assessment_artifacts index '
               'lists retained entries. To read exact proof or dispute details use inspect_assessment with '
               'assessment_read containing artifact (proofs or disputes) and its zero-based index. An omitted '
               'record remains available for inspection and absence from the packet is not evidence that it is empty. '
                   'A missed criterion or unresolved judgment alone cannot justify changing the documentary history. '
                   'Preserve genuine uncertainty and stop if no defensible action remains.'),
    'extension': ('Propose one naturally available Source for this same fictional history based on the documentary '
                  'construction need. Keep the existing participants, facts and cutoff. Use only dated knowledge '
                  'available to the author. Add a plausible independent business purpose, with dependencies referring '
                  'only to applicable previous correspondence. Do not prescribe a reference answer.'),
    'reflect': ('Critically inspect your own documentary construction before independent review. Look for any '
                'credible documentary, chronology, authorship, completeness, presentation, independence or utility '
                'problem. Check the actual Sources against their dated participant briefs and intended purpose. '
                'Use inspect with read containing a Source ID and offset, or investigate with literal terms. '
                'Use repair with targeted findings naming each affected Source and a corrective reason. You may '
                'supply a revised brief for an affected Source. Accept only if this draft is fit for independent '
                'qualification. Stop with a reason if you cannot complete a suitable construction.'),
    'verify_construction': ('Independently verify each alleged construction problem against the frozen documents. '
                            'Confirm only a genuine documentary construction defect, with exact body quotations '
                            'including one from the affected Source. Preserve ordinary documentary ambiguity, '
                            'omissions, dissent and uncertainty. Return a finding for every requested Source. '
                            'For a confirmed finding, include a short author_instruction grounded in the affected '
                            'document and its own context. Do not transfer other authors’ private facts, propose '
                            'new substantive relationships, or improve formal proof coverage.'),
    'audit_construction': ('Audit the documentary construction before reviewing any independent findings. '
                           'Read every Source and compare it with the dated authoring brief. Check whether each '
                           'document could plausibly have been produced by its purported author and used for its '
                           'business purpose. Assess chronology, internal facts and each participant’s knowledge. '
                           'Look for unfinished material, unnatural construction signals, answer-key cues and '
                           'weak documentary usefulness, including unexpected forms of defect. '
                           'Return the IDs of all Sources inspected and one observation for each quality-check area. '
                           'For concrete findings name the affected Source and cite exact body text. Preserve authentic '
                           'uncertainty. This is a construction audit; do not assess reference correctness, formal '
                           'proof coverage, commissioning success or admission.'),
}

_REPAIR_AUTHOR_PROMPT = (
    'For the specific verified defect, first compare the prior version with the document date, intended '
    'author or speaker, local facts, and purpose. In the revised text resolve the underlying contradiction '
    'or omission. A paraphrase that preserves the defect is insufficient. Keep the original date, established '
    'facts, and unrelated content. When a prior instrument is quoted or recited, clearly distinguish the '
    'original speaker and time from the speaker and time of this document. Before returning, reread the '
    'revised text for the same defect and for new contradictions. Stay within the dated participant-local brief.'
)


_RELATIONSHIP_DEFINITIONS: dict[RelationshipType, str] = {
    'parent_of': 'From parent to child.',
    'sibling_of': 'Between two people who are siblings. Endpoint order is immaterial.',
    'spouse_of': 'Between two people who are spouses. Endpoint order is immaterial.',
    'settlor_of': 'From the person who settled the trust to that trust.',
    'trustee_of': 'From the person serving as trustee at the review cutoff to that trust.',
    'beneficiary_of': 'From the person who is a beneficiary at the review cutoff to that trust.',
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


def scan_case_sources(plan: EvidenceSearch, sources: tuple[Source, ...]) -> dict:
    # The shared scanner reads only the flag and phrase hints. V5 validates its own term inventory.
    return scan_recovery_sources(cast('RecoverySearchPlan', plan), sources).model_dump(mode='json')


class State(TypedDict, total=False):
    essential_sources: dict[str, str]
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
    native_evidence: bool
    qualification_failure: str | None
    objective_route: Literal['authors', 'stop']
    objective_decision: dict
    draft_turn: int
    draft_revision: int
    draft_route: Literal['authors', 'reflect', 'freeze', 'stop']
    draft_feedback: dict
    draft_findings: list[dict]
    construction_repairs: dict[str, str]
    retained_construction: bool
    retained_utility: dict


def case_graph(request: CaseRequest, journal: Journal, checkpointer=None, *, retained=False):
    reflection = request.coordination.reflection if request.coordination else None
    if reflection and reflection.progress and not retained:
        journal.completion_routes = tuple(journal.maximum_input_route(route)
                                          for route in _qualification_tail(request.qualification, journal, request))
        journal.draft_completion_routes = reflection_completion_routes(request, journal,
                                                                       reflection.progress.completion_turns)
    elif journal.staged_completion:
        journal.completion_routes = tuple(journal.maximum_input_route(route)
                                          for route in _completion_routes(request, journal))
    builder = StateGraph(State)
    builder.add_node('design', lambda state: _design(request, journal, state))
    builder.add_node('authors', lambda state: _authors(request, journal, state))
    builder.add_node('freeze', lambda state: _freeze(journal, state))
    builder.add_node('review', lambda state: _review_round(request, journal, state))
    builder.add_node('adjudicate', lambda state: _adjudicate(request, journal, state))
    builder.add_node('triage', lambda state: _triage(request, journal, state))
    if request.reflection_draft and not retained:
        builder.add_node('matched_draft', lambda state: _matched_draft(request, journal))
        builder.add_edge(START, 'matched_draft')
        builder.add_edge('matched_draft', 'reflect')
    else:
        builder.add_edge(START, 'coordinate' if retained else 'design')
    builder.add_edge('design', 'authors')
    if request.coordination:
        from .coordination import coordinate, reflect_draft

        builder.add_node('coordinate', lambda state: coordinate(request, journal, state))
        if request.coordination.reflection and not retained:
            builder.add_node('reflect', lambda state: reflect_draft(request, journal, state))
            builder.add_conditional_edges('authors', lambda state: 'reflect' if state['revision'] == 0 else 'freeze')
            builder.add_conditional_edges('reflect', lambda state: END if state['draft_route'] == 'stop'
                                          else state['draft_route'])
        else:
            builder.add_edge('authors', 'freeze')
        builder.add_conditional_edges('freeze', lambda state: END if state.get('objective_route') == 'stop' else 'review')
        builder.add_conditional_edges('review', lambda state: 'coordinate' if state.get('qualification_failure')
                                      else 'adjudicate')
        builder.add_edge('triage', 'coordinate')
        builder.add_conditional_edges('coordinate', lambda state: 'authors' if state['objective_route'] == 'authors'
                                      else END)
    else:
        builder.add_edge('authors', 'freeze')
        builder.add_edge('freeze', 'review')
        builder.add_edge('review', 'adjudicate')
        builder.add_conditional_edges('triage', lambda state: (
            'authors' if state['repair_source'] and state['revision'] <= request.limits.repairs else END
        ))
    builder.add_edge('adjudicate', 'triage')
    return builder.compile(checkpointer=checkpointer)


def _matched_draft(request: CaseRequest, journal: Journal) -> State:
    draft = request.reflection_draft
    assert draft is not None
    if not journal.has_attempt('r0-reflect-1'):
        require_path_capacity(request, journal)
    journal.retain('initial-reflection-draft.json', draft.model_dump(mode='json'))
    state: State = {'matter': draft.matter.model_dump(mode='json'), 'revision': 0,
                    'authored': {source.id: source.model_dump(exclude={'id'}) for source in draft.sources},
                    'native_evidence': native_evidence_route(request.qualification.adjudicator)}
    if draft.retained_findings:
        from .reflection_findings import PendingFinding

        texts = {source.id: source.text for source in draft.sources}
        findings = [PendingFinding.model_validate(row) for row in draft.retained_findings]
        if any(record.disposition is not None or record.finding.source_id not in texts for record in findings):
            raise JournalIntegrityError('Retained reflection findings must identify outstanding draft Sources')
        state['draft_findings'] = [record.model_copy(update={
            'first_seen': 'retained', 'attempts': [],
            'original_source_digest': value_digest(texts[record.finding.source_id]),
        }).model_dump(mode='json') for record in findings]
    return state


def _design(request: CaseRequest, journal: Journal, state: State) -> State:
    profile = request.qualification
    if not journal.has_attempt('design'):
        require_path_capacity(request, journal)
    inputs = _design_input(request, state['inventory'])
    requirements = inputs.get('essential_documents', {})

    def validate(plan: MatterPlan) -> None:
        if len(plan.sources) > profile.max_sources:
            raise ArtifactIssue(Diagnostic(kind='structural', paths=(('sources',),),
                                           reason=f'Matter plan has {len(plan.sources)} Sources. '
                                                  f'The committed maximum is {profile.max_sources}.'))
        if isinstance(plan, EssentialMatterPlan):
            sources = plan.essential_source_ids
            if (len(sources) != len(plan.essential_sources) or sources.keys() != requirements.keys()
                    or not set(sources.values()) <= {brief.id for brief in plan.sources}):
                raise ArtifactIssue(Diagnostic(kind='structural', paths=(('essential_sources',),),
                                               reason='Assign every essential requirement once to an existing Source ID.'))

    contract = EssentialMatterPlan if requirements else MatterPlan
    suffix = ('Assign each essential documentary requirement to the Source that will actually contain the '
              'document. A Source proposing or describing future execution is insufficient.') if requirements else None
    plan = _ask(journal, 'design', 'design', inputs, profile.designer, contract, validate=validate, prompt_suffix=suffix)
    result: State = {'matter': plan.model_dump(mode='json', exclude={'essential_sources'}), 'authored': {},
                     'revision': 0, 'native_evidence': native_evidence_route(profile.adjudicator)}
    if isinstance(plan, EssentialMatterPlan):
        result['essential_sources'] = plan.essential_source_ids
    return result


class EssentialSource(Contract):
    requirement: Key
    source_id: Key


class EssentialMatterPlan(MatterPlan):
    essential_sources: tuple[EssentialSource, ...] = Field(min_length=1, max_length=6)

    @property
    def essential_source_ids(self) -> dict[str, str]:
        return {row.requirement: row.source_id for row in self.essential_sources}


def _design_input(request: CaseRequest, inventory: list[dict]) -> dict:
    mode = 'briefed' if request.documentary_brief else 'exploratory'
    if request.hypothesis:
        mode = 'hypothesis_driven'
    ontology = {
        predicate: {'source_type': source_type, 'target_type': target_type,
                    'symmetric': predicate in SYMMETRIC_TYPES, 'definition': _RELATIONSHIP_DEFINITIONS[predicate]}
        for predicate, (source_type, target_type) in ENDPOINT_TYPES.items()
    }
    reflection = request.coordination.reflection if request.coordination else None
    requirements = ({'essential_documents': reflection.essential_documents}
                    if reflection and reflection.proportionate else {})
    return {
        'documentary_domain': ('Synthetic private-client legal and advisory files concerning family circumstances, '
                               'succession or estate planning, and the establishment or administration of trusts.'),
        'ontology': ontology, 'generation_mode': mode, 'objective': request.objective,
        'hypothesis': request.hypothesis.model_dump() if request.hypothesis else None,
        'documentary_brief': request.documentary_brief, 'preferences': request.preferences,
        'criteria': [criterion.model_dump() for criterion in request.criteria],
        'inventory': inventory, 'max_sources': request.qualification.max_sources, **requirements,
    }


def _qualification_routes(profile: Qualification, journal: Journal, *, native_evidence: bool) -> list[ModelRoute]:
    stages: list[tuple[Stage, ModelRoute]] = [
        *(('review', seat.route) for seat in profile.seats),
        ('adjudicate', profile.adjudicator), ('triage', profile.adjudicator),
    ]
    if profile.search_followup:
        stages.append(('search_plan', profile.adjudicator))
    routes: list[ModelRoute] = []
    for stage, route in stages:
        if native_evidence and stage in {'adjudicate', 'triage'}:
            caps = EVIDENCE_POLICY.adjudication if stage == 'adjudicate' else EVIDENCE_POLICY.triage
            routes.extend(route.model_copy(update={'output_limit': cap}) for cap in caps)
        else:
            routes.extend(_task_routes(stage, route, journal))
    return routes


def _completion_routes(request: CaseRequest, journal: Journal) -> list[ModelRoute]:
    profile = request.qualification
    routes = _qualification_routes(profile, journal, native_evidence=native_evidence_route(profile.adjudicator))
    if request.coordination:
        routes.append(profile.adjudicator.model_copy(update={'output_limit': 8192}))
        if request.coordination.reflection:
            routes.append(profile.designer)
    return routes


def _author_capacity(profile: Qualification, journal: Journal) -> list[ModelRoute]:
    route = profile.author
    normal = _task_routes('author', route, journal)
    if not journal.limits.construction_handoff:
        return normal
    repair_route = construction_repair_route(profile.designer)
    direct = _task_routes('author', repair_route, journal)
    # At preflight the coordinator has not verified any targets. Reserve both possible paths per slot.
    shared_slots = min(len(normal), len(direct))
    shared_bound = repair_route.model_copy(update={
        'input_limit': max(route.input_limit, repair_route.input_limit),
        'output_limit': max(route.output_limit, repair_route.output_limit),
        'input_usd_per_million': max(route.input_usd_per_million, repair_route.input_usd_per_million),
        'output_usd_per_million': max(route.output_usd_per_million, repair_route.output_usd_per_million),
    })
    return [shared_bound] * shared_slots + normal[shared_slots:] + direct[shared_slots:]


def _task_routes(stage: Stage, route: ModelRoute, journal: Journal) -> list[ModelRoute]:
    limits = journal.limits
    if limits.tool_execution and stage in limits.tool_execution.stages:
        turns = limits.tool_execution.limits_for(stage).payable_turns(journal.maximum_input_route(route))
        return [route] * (1 + turns)
    if limits.remediation and stage in limits.remediation.stages:
        return [route, route]
    return [route] * (1 + int(bool(limits.output_retries and stage in {'author', 'review'})))


def _qualification_tail(profile: Qualification, journal: Journal, request: CaseRequest | None) -> list[ModelRoute]:
    routes = _qualification_routes(profile, journal, native_evidence=bool(
        request and native_evidence_route(profile.adjudicator)))
    if request and request.coordination:
        routes += [profile.adjudicator.model_copy(update={'output_limit': 8192}),
                   *([profile.designer] * request.coordination.decisions_per_revision)]
        if request.coordination.reflection:
            routes.append(profile.adjudicator)
    return routes


def reflection_completion_routes(request: CaseRequest, journal: Journal, turns: int) -> tuple[ModelRoute, ...]:
    return (journal.maximum_input_route(request.qualification.designer),) * turns


def planned_capacity(profile: Qualification, journal: Journal, request: CaseRequest | None = None,
                     *, revision=False, extension=False) -> list[ModelRoute]:
    reflection = request.coordination.reflection if request and request.coordination else None
    matched = bool(request and request.reflection_draft)
    if journal.staged_completion and not matched and not (reflection and reflection.progress):
        assert request is not None
        routes = _staged_path(request, journal, revision=revision, extension=extension)
        return [journal.maximum_input_route(route) for route in routes]
    qualification = _qualification_tail(profile, journal, request)
    round_routes = [*(_author_capacity(profile, journal) * profile.max_sources), *qualification]
    if revision:
        return [journal.maximum_input_route(route) for route in [*round_routes, *([profile.designer] if extension else [])]]
    routes = list(qualification) if matched else [*_task_routes('design', profile.designer, journal), *round_routes]
    if journal.limits.repairs and (request is None or request.coordination or
                                  journal.limits.tool_execution or journal.limits.remediation):
        routes += round_routes
        if request and request.coordination and request.coordination.allow_source_extension:
            routes.append(profile.designer)
    if reflection:
        routes += [profile.designer] * reflection.draft_turns
        routes += _task_routes('author', profile.author, journal) * profile.max_sources * reflection.draft_repairs
    return [journal.maximum_input_route(route) for route in routes]


def _staged_path(request: CaseRequest, journal: Journal, *, revision: bool, extension: bool) -> list[ModelRoute]:
    profile = request.qualification
    authors = _author_capacity(profile, journal) * profile.max_sources
    routes = [*authors, *_completion_routes(request, journal)]
    if revision:
        return [profile.designer, *routes] if extension else routes
    design = _task_routes('design', profile.designer, journal)
    reflection = [profile.designer] if request.coordination and request.coordination.reflection else []
    return [*design, *routes, *reflection]


def require_path_capacity(request: CaseRequest, journal: Journal, *,
                          revision_slot: str | None = None, extension=False) -> None:
    routes = planned_capacity(request.qualification, journal, request, revision=bool(revision_slot), extension=extension)
    amount = sum((route.reservation for route in routes), Decimal(0))
    inputs = sum(route.input_limit for route in routes)
    outputs = sum(route.output_limit for route in routes)
    if revision_slot:
        record = f'{revision_slot}.revision-capacity.json'
        if not journal.replay and not (journal.directory / 'attempts' / record).exists():
            journal.require_capacity(len(routes), amount, input_tokens=inputs, output_tokens=outputs)
        journal.retain(record, {'attempts': len(routes), 'reserved_usd': str(amount),
                                'input_tokens': inputs, 'output_tokens': outputs})
        return
    journal.require_capacity(len(routes), amount, input_tokens=inputs, output_tokens=outputs)
    journal.commit_qualification_path(len(routes))


def _affected_sources(plan: MatterPlan, targets: set[str]) -> set[str]:
    changed = targets.copy()
    for brief in plan.sources:
        if changed.intersection(brief.received):
            changed.add(brief.id)
    return changed


def require_draft_repair_capacity(request: CaseRequest, journal: Journal, slot: str, update: State, *,
                                  turns_remaining: int) -> str | None:
    """Bind a rewrite path and the continuation turn before commissioning any author."""
    affected = _affected_sources(MatterPlan.model_validate(update['matter']), set(update['construction_repairs']))
    reflection = request.coordination.reflection if request.coordination else None
    progress = reflection.progress if reflection else None
    finish = (_qualification_tail(request.qualification, journal, request) if progress
              else _completion_routes(request, journal))
    follow_up = min(turns_remaining, progress.completion_turns) if progress else 1
    routes = [*_task_routes('author', request.qualification.author, journal) * len(affected),
              *reflection_completion_routes(request, journal, follow_up), *finish]
    sized = [journal.maximum_input_route(route) for route in routes]
    amount = sum((route.reservation for route in sized), Decimal(0))
    inputs = sum(route.input_limit for route in sized)
    outputs = sum(route.output_limit for route in sized)
    bound = {'attempts': len(sized), 'usd': str(amount), 'input_tokens': inputs, 'output_tokens': outputs}
    seconds = sum(route.timeout_seconds for route in sized) if progress else None
    if seconds is not None:
        bound['seconds'] = seconds
    name = f'{slot}.draft-repair-capacity.json'
    path = journal.directory / 'attempts' / name
    if path.exists():
        refusal = read_record(path)['refusal']
    else:
        if journal.replay:
            raise JournalIntegrityError('Missing retained draft repair capacity decision')
        refusal = None
        try:
            journal.require_capacity(len(sized), amount, input_tokens=inputs, output_tokens=outputs)
            if seconds is not None:
                journal.require_time(seconds)
        except BudgetExceeded as error:
            refusal = str(error)
    journal.retain(name, {**bound, 'refusal': refusal})
    return refusal


def _authors(request: CaseRequest, journal: Journal, state: State) -> State:
    plan = MatterPlan.model_validate(state['matter'])
    outputs = dict(state['authored'])
    revision = state['revision']
    repairs = state.get('construction_repairs', {})
    changes = set(repairs)
    if revision and (repair_source := state.get('repair_source')):
        changes.add(repair_source)
    changed = _affected_sources(plan, changes)
    if changed:
        outputs = {key: document for key, document in outputs.items() if key not in changed}

    def author(brief):
        payload = {'participant': brief.participant, 'date': brief.date.isoformat(), 'purpose': brief.purpose,
                   'known_facts': brief.known_facts, 'received': [outputs[key] for key in brief.received]}
        if state.get('essential_sources'):
            assert request.coordination and request.coordination.reflection
            requirements = request.coordination.reflection.essential_documents
            assigned = [requirements[key] for key, source in state['essential_sources'].items() if source == brief.id]
            if assigned:
                payload['essential_document_contents'] = assigned
        defect = repairs.get(brief.id)
        if not defect and brief.id == state.get('repair_source'):
            defect = state.get('defect')
        if defect:
            payload['documentary_defect'] = defect
            if request.coordination and brief.id in state['authored']:
                payload['prior_version'] = state['authored'][brief.id]
        draft = state.get('draft_revision', 0)
        prefix = f'r{revision}-draft-{draft}' if not revision and draft else f'r{revision}'
        direct_repair = bool(request.limits.construction_handoff and revision and defect)
        profile = request.qualification
        route = construction_repair_route(profile.designer) if direct_repair else profile.author
        answer = _ask(journal, f'{prefix}-author-{brief.id}', 'author', payload, route, DocumentaryText,
                      prompt_suffix=_REPAIR_AUTHOR_PROMPT if direct_repair else None)
        return brief.id, answer.model_dump()

    while len(outputs) != len(plan.sources):
        ready = [brief for brief in plan.sources if brief.id not in outputs and set(brief.received) <= outputs.keys()]
        outputs.update(_parallel(ready, request.limits.parallelism, author,
                                 stop_new_work=bool(request.limits.remediation or request.limits.tool_execution)))
    return {'authored': outputs, 'construction_repairs': {}}


def _authored_documentary(state: State) -> list[dict]:
    plan = MatterPlan.model_validate(state['matter'])
    return [Source(id=brief.id, **state['authored'][brief.id]).model_dump() for brief in plan.sources]


def _freeze(journal: Journal, state: State) -> State:
    plan = MatterPlan.model_validate(state['matter'])
    sources = _authored_documentary(state)
    path = journal.directory / f'sources-{state["revision"]}.json'
    record = {'sources': sources, 'cutoff': plan.cutoff.isoformat()}
    if journal.replay:
        if read_record(path) != record:
            raise ValueError('Frozen Sources differ from the author receipts')
    else:
        put_record(path, record)
    if state.get('objective_route') == 'authors':
        previous = read_record(journal.directory / f'sources-{state["revision"] - 1}.json')
        journal.retain(f'r{state["revision"]}.freeze.json',
                       {'previous': value_digest(previous), 'current': value_digest(record)})
        if record == previous:
            decision = {'ready': False, 'reason': 'The proposed revision left the frozen record unchanged',
                        'utility': None}
            return {'sources': sources, 'revision': state['revision'] - 1,
                    'objective_route': 'stop', 'objective_decision': decision}
    return {'sources': sources}


def _documentary_input(state: State) -> dict:
    return {'sources': state['sources'], 'cutoff': state['matter']['cutoff'],
            'ontology': TypeAdapter(RelationshipType).json_schema()['enum']}


def _review_round(request: CaseRequest, journal: Journal, state: State) -> State:
    try:
        return {**_review(request, journal, state), 'qualification_failure': None}
    except RemediationFailure as error:
        if not request.coordination or error.hard_stop or not error.diagnostic:
            raise
        return {'reference': {}, 'diagnostic': True, 'qualification_failure': str(error)}


def _review(request: CaseRequest, journal: Journal, state: State) -> State:
    documentary = _documentary_input(state)
    source_ids = tuple(source['id'] for source in documentary['sources'])

    def validate(response: ReviewerResponse) -> None:
        canonicalize_review(response, source_ids=source_ids)

    errors = []

    def read(seat):
        try:
            response = _ask(journal, f'r{state["revision"]}-review-{seat.id}', 'review',
                            documentary, seat.route, ReviewerResponse, validate=validate,
                            citation_selection=request.qualification.citation_selection is not None)
        except RemediationFailure as error:
            if error.hard_stop:
                raise
            errors.append(error)
            return seat.id, {}
        review = canonicalize_review(response, source_ids=source_ids)
        return seat.id, review.model_dump(mode='json')

    results = _parallel(request.qualification.seats, request.limits.parallelism, read,
                        stop_new_work=bool(request.limits.remediation or request.limits.tool_execution))
    if errors:
        raise errors[0]
    return {'reviews': dict(results)}


def _adjudicate(request: CaseRequest, journal: Journal, state: State) -> State:
    sources = tuple(Source.model_validate(row) for row in state['sources'])
    reviews = {key: Review.model_validate(row) for key, row in state['reviews'].items()}
    profile = request.qualification
    families = {seat.id: seat.route.family for seat in profile.seats} if profile.vote_comparison else None
    comparison = documentary_vote_reviews(reviews, sources) if families is not None else reviews
    inputs = {**_documentary_input(state),
              'propositions': adjudication_input(comparison, sources, profile.threshold, families=families)}
    prefix = f'r{state["revision"]}'
    if profile.search_followup:
        terms = _ask(journal, f'{prefix}-search', 'search_plan', inputs, profile.adjudicator, SearchTerms)
        search = EvidenceSearch(tuple(PhraseHint(f'h{index}', term) for index, term in enumerate(terms.terms, 1)))
        inputs['search'] = scan_case_sources(search, sources)
    cutoff = date.fromisoformat(state['matter']['cutoff'])

    # Retained construction keeps its original disposition and uses the separate projection continuation.
    derive_single_source = bool(request.limits.construction_handoff and not state.get('retained_construction'))

    def validated_reference(ruling: Adjudication) -> Reference:
        return qualify(sources, cutoff, reviews, profile.threshold, ruling, derive_single_source=derive_single_source,
                       families=families)

    def validate(ruling: Adjudication) -> None:
        validated_reference(ruling)

    if profile.adjudication_contract:
        paired = _ask(journal, f'{prefix}-adjudicate', 'adjudicate', inputs, profile.adjudicator, PairedAdjudication,
                      native_evidence=True)
        ruling = paired.canonical_adjudication()
    else:
        ruling = _ask(journal, f'{prefix}-adjudicate', 'adjudicate', inputs, profile.adjudicator, Adjudication,
                      validate=validate, native_evidence=state.get('native_evidence', False))
    reference = validated_reference(ruling)
    if reference.adjudication != ruling:
        journal.retain(f'{prefix}-adjudication.projection.json', {
            'policy': 'pcg-v5-approved-single-source-v1',
            'original_adjudication': value_digest(ruling.model_dump(mode='json')),
            'adjudication': reference.adjudication.model_dump(mode='json'),
        })
    if request.terminal_diagnostics:
        journal.retain(f'{prefix}-adjudication.qualification.json',
                       {'majority_propositions': len(inputs['propositions'])})
    return {'reference': reference.model_dump(mode='json')}


def _triage(request: CaseRequest, journal: Journal, state: State, *, allow_escalation: bool = True) -> State:
    reference = Reference.model_validate(state['reference'])
    issues = _disputes(reference, request.qualification.threshold,
                       documentary_casing=request.qualification.vote_comparison is not None)
    if not issues:
        return {'repair_source': None, 'diagnostic': False}
    inputs = {**_documentary_input(state), 'issues': [issue.model_dump(mode='json') for issue in issues]}
    def validate(triage: Triage) -> None:
        if (len(triage.dispositions) != len(issues)
                or {row.issue_id for row in triage.dispositions} != {issue.id for issue in issues}):
            raise ValueError('Qualification requires exactly one disposition per issue')
        sources = {source.id: source.text for source in reference.sources}
        marks_defect = any(row.decision == 'construction_defect' for row in triage.dispositions)
        if marks_defect != bool(triage.defective_source) or (marks_defect and (
                triage.defective_source not in sources or not triage.defect or not triage.documentary_basis
                or any(not exact(member, sources) for member in triage.documentary_basis))):
            raise ValueError('Construction repairs require exact defect evidence and an identified Source')
    triage = _ask(journal, f'r{state["revision"]}-triage', 'triage', inputs,
                  request.qualification.adjudicator, Triage, validate=validate,
                  native_evidence=state.get('native_evidence', False), allow_evidence_escalation=allow_escalation)
    marks_defect = any(row.decision == 'construction_defect' for row in triage.dispositions)

    report = DisputeReview(revision=state['revision'], issues=issues, assessment=triage)
    path = journal.directory / f'disputes-{state["revision"]}.json'
    record = report.model_dump(mode='json')
    if journal.replay:
        if read_record(path) != record:
            raise ValueError('Retained dispute dispositions differ from replay')
    else:
        put_record(path, record)
    if not request.coordination and triage.defective_source and state['revision'] < request.limits.repairs:
        return {'repair_source': triage.defective_source, 'defect': triage.defect,
                'revision': state['revision'] + 1, 'diagnostic': True}
    diagnostic = (marks_defect or any(issue.kind == 'unresolved_ruling' for issue in issues)
                  or any(row.decision == 'unresolved' for row in triage.dispositions))
    return {'repair_source': None, 'diagnostic': diagnostic}


def _disputes(reference: Reference, threshold: int, *, documentary_casing: bool = False) -> tuple[Dispute, ...]:
    reviews = (documentary_vote_reviews(reference.reviews, reference.sources)
               if documentary_casing else reference.reviews)
    majority_edges = ({ruling.edge for ruling in reference.adjudication.rulings} if documentary_casing
                      else {row.edge for row in reference.votes if row.counts['support'] >= threshold})
    sources = {source.id: source.text for source in reference.sources}
    issues: dict[str, Dispute] = {}

    def add(kind: DisputeKind, reason: str, *, edge: SemanticEdge | None = None,
            position: Position | None = None, routes: tuple[tuple[Citation, ...], ...] = ()) -> None:
        route_identity = [[member.model_dump() for member in route] for route in routes]
        identity = value_digest([kind, edge, position, reason, route_identity])[:24]
        issues[identity] = Dispute(id=identity, kind=kind, edge=edge, position=position, reason=reason, routes=routes)

    for review in reviews.values():
        for opinion in review.relationships:
            majority = opinion.edge in majority_edges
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


def stage_packet(stage: Stage, payload: dict, route: ModelRoute, contract: type[BaseModel],
                 *, structured: bool = False) -> Packet:
    schema = contract.model_json_schema()
    frontier_schema = (supports_frontier_artifacts(route)
                       and stage in {'design', 'audit_construction', 'extension'})
    native = stage in {'author', 'review'} or frontier_schema or structured
    if native:
        portable_schema(schema, explicit_fields=frontier_schema or structured)
    return Packet(stage=stage, route=route, prompt=PROMPTS[stage], payload=payload, output_schema=schema,
                  response_mode='json_schema' if native else 'json_object')


def _ask(journal: Journal, slot: str, stage: Stage, payload: dict, route: ModelRoute, contract: type[T],
         *, validate: Callable[[T], None] | None = None, native_evidence=False,
         prompt_suffix: str | None = None, allow_evidence_escalation: bool = True,
         citation_selection: bool = False) -> T:
    packet = stage_packet(stage, payload, route, contract)
    if prompt_suffix:
        packet = packet.model_copy(update={'prompt': f'{packet.prompt}\n{prompt_suffix}'})
    if native_evidence:
        response = attempt_evidence(slot, packet, journal.attempt, journal.retain, managed_context=True,
                                    allow_escalation=allow_evidence_escalation, contract=contract)
        result = contract.model_validate(response.output)
        if validate:
            validate(result)
        return result
    if stage in {'utility', 'coordinate', 'extension', 'reflect', 'verify_construction', 'audit_construction'}:
        return validate_stage_output(journal.attempt(slot, packet), contract)
    tool_policy = journal.limits.tool_execution
    if tool_policy and stage in tool_policy.stages:
        return execute_tool_task(journal, slot, packet, contract, validate=validate,
                                 citation_selection=citation_selection)
    policy = journal.limits.remediation
    if policy and stage in policy.stages:
        return execute_task(journal, slot, packet, contract, validate=validate)
    if packet.response_mode == 'json_schema':
        try:
            result = validate_stage_output(journal.attempt(slot, packet), contract)
        except (DefinitiveConnectionFailure, OutputContractFailure) as error:
            if not journal.limits.output_retries or (isinstance(error, OutputContractFailure) and not error.retryable):
                raise
            result = validate_stage_output(journal.attempt(retry_slot(slot), packet), contract)
    else:
        result = contract.model_validate(journal.attempt(slot, packet).output)
    if validate:
        validate(result)
    return result



def _parallel(items: Iterable[Item], limit: int, call: Callable[[Item], Result], *,
              stop_new_work: bool = False) -> list[Result]:
    # Remediation observes hard stops before starting work for the next isolated worker.
    if stop_new_work:
        return [call(item) for item in items]
    with ThreadPoolExecutor(max_workers=limit) as executor:
        return list(executor.map(call, items))
