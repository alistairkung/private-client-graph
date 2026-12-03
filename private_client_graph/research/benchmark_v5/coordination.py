"""Bounded construction decisions after independent qualification of one Matter."""
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from private_client_graph.extraction.recovery_search import scan_recovery_sources
from private_client_graph.models.source import Source

from .contracts import (BenchmarkUtility, CaseRequest, Contract, CriterionResult, DisputeReview, MatterPlan, Reference,
                        SourceBrief, Text)
from .qualification import criteria_results, exact
from .remediation import OutputContractFailure
from .storage import Journal, read_record
from .workflow import EvidenceSearch, PhraseHint, State, _ask, _documentary_input, require_path_capacity


class ConstructionDecision(Contract):
    action: Literal['investigate', 'repair', 'reauthor', 'extend', 'stop']
    rationale: Text
    terms: tuple[Annotated[str, Field(min_length=1, max_length=160, pattern=r'\S')], ...] = Field(
        default=(), max_length=4)


def coordinate(request: CaseRequest, journal: Journal, state: State) -> State:
    policy = request.coordination
    assert policy is not None
    revision = state['revision']
    prefix = f'r{revision}'
    reference = Reference.model_validate(state['reference']) if state.get('reference') else None
    qualification = {'diagnostic': state['diagnostic'], 'reference': state.get('reference'),
                     'failure': state.get('qualification_failure')}
    journal.retain(f'{prefix}.qualification.json', qualification)
    criteria = criteria_results(request.criteria, reference)
    utility = _independent_utility(request, journal, state, prefix)
    if _ready(request, state, reference, criteria, utility):
        assert utility is not None
        return _stop(journal, prefix, utility, utility.rationale, ready=True)
    disputes_path = journal.directory / f'disputes-{revision}.json'
    disputes = DisputeReview.model_validate(read_record(disputes_path)) if disputes_path.exists() else None
    context = {
        **_documentary_input(state), 'objective': request.objective,
        'criteria': [item.model_dump(mode='json') for item in criteria],
        'graph_relationships': len(reference.graph_edges) if reference else None,
        'formal_targets': len(reference.proofs) if reference else None,
        'evidence_alternatives': [proof.model_dump(mode='json') for proof in reference.proofs] if reference else [],
        'diagnostic': state['diagnostic'], 'qualification_failure': state.get('qualification_failure'),
        'disputes': disputes.model_dump(mode='json') if disputes else None,
        'utility': utility.model_dump(mode='json') if utility else None,
        'revisions_remaining': request.limits.repairs - revision,
    }
    feedback: dict = {}
    investigated = False
    attempted_extension = False
    for turn in range(1, policy.decisions_per_revision + 1):
        slot = f'{prefix}-coordinate-{turn}'
        try:
            decision = _ask(journal, slot, 'coordinate', {**context, 'feedback': feedback},
                            request.qualification.designer, ConstructionDecision)
        except (ValidationError, OutputContractFailure):
            feedback = {'status': 'rejected', 'reason': 'The coordinator response did not meet its action contract'}
            journal.retain(f'{slot}.decision.json', feedback)
            continue
        if decision.action == 'stop':
            journal.retain(f'{slot}.decision.json', {'status': 'stopped', 'rationale': decision.rationale})
            return _stop(journal, prefix, utility, decision.rationale)
        if decision.action == 'investigate' and not investigated and decision.terms:
            investigated = True
            feedback = {'status': 'investigated', 'result': _investigate(state, decision.terms)}
        else:
            revised, feedback, attempted_extension = _revision(
                request, journal, state, slot, decision, disputes, utility, attempted_extension)
            if revised:
                journal.retain(f'{slot}.decision.json', {**feedback, 'rationale': decision.rationale})
                return revised
        journal.retain(f'{slot}.decision.json', {**feedback, 'rationale': decision.rationale})
    return _stop(journal, prefix, utility, 'Bounded construction decisions exhausted without a defensible revision')


def _independent_utility(request: CaseRequest, journal: Journal, state: State, prefix: str) -> BenchmarkUtility | None:
    route = request.qualification.adjudicator.model_copy(update={'output_limit': 8192})
    try:
        return _ask(journal, f'{prefix}-utility', 'utility',
                    {**_documentary_input(state), 'objective': request.objective, 'inventory': state['inventory']},
                    route, BenchmarkUtility)
    except (ValidationError, OutputContractFailure) as error:
        journal.retain(f'{prefix}.utility-failure.json', {'reason': str(error)})
        return None


def _ready(request: CaseRequest, state: State, reference: Reference | None,
           criteria: tuple[CriterionResult, ...], utility: BenchmarkUtility | None) -> bool:
    if not reference or state['diagnostic'] or not all(row.met for row in criteria) or utility is None:
        return False
    if request.objective == 'relationship_coverage' and not reference.graph_edges:
        return False
    allowed_independence = {'adequate'} if state['inventory'] else {'adequate', 'not_assessed'}
    return (utility.history_independence in allowed_independence
            and all(verdict == 'adequate' for verdict in (
                utility.documentary_realism, utility.natural_evidence, utility.ontology_fit,
                utility.portfolio_contribution)))


def _stop(journal: Journal, prefix: str, utility: BenchmarkUtility | None, reason: str, *, ready=False) -> State:
    decision = {'ready': ready, 'reason': reason, 'utility': utility.model_dump(mode='json') if utility else None}
    journal.retain(f'{prefix}.objective.json', decision)
    return {'objective_route': 'stop', 'objective_decision': decision}


def _investigate(state: State, terms: tuple[str, ...]) -> dict:
    hints = tuple(PhraseHint(f'construction-{index}', term) for index, term in enumerate(terms, 1))
    sources = tuple(Source.model_validate(row) for row in state['sources'])
    return scan_recovery_sources(EvidenceSearch(hints, 'construction-investigation'), sources).model_dump(mode='json')


def _revision(request: CaseRequest, journal: Journal, state: State, slot: str, decision: ConstructionDecision,
              disputes: DisputeReview | None, utility: BenchmarkUtility | None,
              attempted_extension: bool) -> tuple[State | None, dict, bool]:
    policy = request.coordination
    assert policy is not None
    if decision.action == 'investigate':
        return None, _rejected('One non-empty bounded investigation is permitted per revision'), attempted_extension
    if state['revision'] >= request.limits.repairs:
        return None, _rejected('The documentary revision allowance is exhausted'), attempted_extension
    defect = disputes.assessment if disputes and disputes.assessment.defective_source else None
    if decision.action in {'repair', 'reauthor'}:
        if defect is None:
            return None, _rejected('Repair requires an independently evidenced construction defect'), attempted_extension
        if decision.action == 'reauthor' and not (
                policy.allow_documentary_reauthoring and utility and utility.documentary_realism == 'concern'):
            return None, _rejected('Reauthoring requires explicit authority and independent realism concerns'), attempted_extension
        require_path_capacity(request, journal, revision_slot=slot)
        update: State = {'revision': state['revision'] + 1, 'repair_source': defect.defective_source,
                         'defect': defect.defect, 'objective_route': 'authors'}
        if decision.action == 'reauthor':
            update['authored'] = {}
        return update, {'status': 'authorized', 'action': decision.action}, attempted_extension
    if not policy.allow_source_extension or attempted_extension or not _extension_is_justified(state, utility):
        return None, _rejected('Extension requires an exact independent documentary construction rationale'), attempted_extension
    matter = MatterPlan.model_validate(state['matter'])
    if len(matter.sources) >= request.qualification.max_sources:
        return None, _rejected('No Source slot remains for an extension'), attempted_extension
    require_path_capacity(request, journal, revision_slot=slot, extension=True)
    try:
        assert utility is not None
        brief = _ask(journal, f'r{state["revision"]}-extension', 'extension', {
            'matter': matter.model_dump(mode='json'), 'documentary_need': utility.extension_reason,
            'basis': [member.model_dump(mode='json') for member in utility.extension_basis],
        }, request.qualification.designer, SourceBrief)
        revised = MatterPlan.model_validate({**matter.model_dump(), 'sources': (*matter.sources, brief)})
    except (ValidationError, OutputContractFailure):
        return None, _rejected('The proposed extension violates the frozen history or dependency contract'), True
    return {'matter': revised.model_dump(mode='json'), 'revision': state['revision'] + 1,
            'repair_source': None, 'defect': None, 'objective_route': 'authors'}, {
                'status': 'authorized', 'action': 'extend'}, True


def _extension_is_justified(state: State, utility: BenchmarkUtility | None) -> bool:
    if not utility or not utility.extension_reason or not utility.extension_basis:
        return False
    if not any(verdict == 'concern' for verdict in (
            utility.documentary_realism, utility.natural_evidence, utility.ontology_fit)):
        return False
    sources = {row['id']: row['text'] for row in state['sources']}
    return all(exact(member, sources) for member in utility.extension_basis)


def _rejected(reason: str) -> dict:
    return {'status': 'rejected', 'reason': reason}
