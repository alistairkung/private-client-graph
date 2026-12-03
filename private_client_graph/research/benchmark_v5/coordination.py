"""Bounded documentary decisions before and after independent qualification."""
from typing import Annotated, Literal

from benchmark_v3.exploratory_consensus import Citation
from pydantic import Field, ValidationError

from private_client_graph.extraction.recovery_search import scan_recovery_sources
from private_client_graph.models.source import Source

from .artifact_tools import ArtifactTools, ReadSource, RejectedAction
from .contracts import (BenchmarkUtility, CaseRequest, Contract, CriterionResult, DisputeReview, Key, MatterPlan,
                        Reference, SourceBrief, Text)
from .qualification import criteria_results, exact
from .remediation import OutputContractFailure
from .storage import Journal, read_record
from .workflow import (EvidenceSearch, PhraseHint, State, _ask, _authored_documentary, _design_input,
                       _documentary_input, require_path_capacity)


class ConstructionFinding(Contract):
    source_id: Key
    reason: Text
    basis: tuple[Citation, ...] = Field(default=(), max_length=6)


class AssessmentRead(Contract):
    artifact: Literal['proofs', 'disputes']
    index: int = Field(ge=0)


class ConstructionDecision(Contract):
    action: Literal['inspect', 'inspect_assessment', 'investigate', 'verify', 'repair', 'reauthor', 'extend', 'accept', 'stop']
    rationale: Text
    terms: tuple[Annotated[str, Field(min_length=1, max_length=160, pattern=r'\S')], ...] = Field(
        default=(), max_length=4)
    read: ReadSource | None = None
    findings: tuple[ConstructionFinding, ...] = Field(default=(), max_length=5)
    briefs: tuple[SourceBrief, ...] = Field(default=(), max_length=5)
    targets: tuple[Key, ...] = Field(default=(), max_length=5)
    assessment_read: AssessmentRead | None = None


class VerifiedFinding(ConstructionFinding):
    decision: Literal['confirmed', 'not_confirmed']
    author_instruction: str | None = None


class ConstructionVerification(Contract):
    findings: tuple[VerifiedFinding, ...]


AuditArea = Literal['realism_and_purpose', 'chronology_and_coherence', 'participant_knowledge',
                    'completeness', 'documentary_expression', 'benchmark_utility']


class AuditObservation(Contract):
    area: AuditArea
    verdict: Literal['concern', 'no_concern_observed']
    observation: Annotated[str, Field(min_length=1, max_length=600)]


class DocumentaryAudit(Contract):
    inspected_sources: tuple[Key, ...]
    checks: tuple[AuditObservation, ...]
    findings: tuple[ConstructionFinding, ...] = Field(default=(), max_length=5)


def reflect_draft(request: CaseRequest, journal: Journal, state: State) -> State:
    assert request.coordination is not None
    policy = request.coordination.reflection
    assert policy is not None
    turn = state.get('draft_turn', 0) + 1
    if turn > policy.draft_turns:
        reason = 'Construction reflection reached its pre-freeze decision limit without accepting the draft'
        journal.retain('draft-reflection-stop.json', {'reason': reason})
        return {'draft_route': 'stop', 'draft_feedback': {'reason': reason}}
    slot = f'r0-reflect-{turn}'
    documentary: State = {**state, 'sources': _authored_documentary(state)}
    context = {**_construction_context(request, documentary), 'feedback': state.get('draft_feedback', {}),
               'turns_remaining': policy.draft_turns - turn,
               'repairs_remaining': policy.draft_repairs - state.get('draft_revision', 0)}
    decision = _decision(request, journal, slot, 'reflect', context)
    update: State = {'draft_route': 'reflect'}
    feedback = _rejected('The action does not apply to this draft')
    if decision:
        if decision.action in {'inspect', 'investigate'}:
            feedback = _observe(documentary, decision)
        elif decision.action == 'accept':
            feedback, update = {'status': 'accepted'}, {'draft_route': 'freeze'}
        elif decision.action == 'stop':
            feedback, update = {'status': 'stopped', 'reason': decision.rationale}, {'draft_route': 'stop'}
        elif decision.action == 'repair':
            if context['repairs_remaining'] and context['turns_remaining']:
                update, feedback = _draft_repair(documentary, decision)
            else:
                feedback = _rejected('A draft repair needs a remaining revision and a subsequent reflection turn')
    else:
        feedback = _rejected('The coordinator response did not meet its action contract')
    journal.retain(f'{slot}.decision.json', {'decision': decision.model_dump(mode='json') if decision else None,
                                             'feedback': feedback})
    return {'draft_turn': turn, 'draft_feedback': feedback, **update}


def _construction_context(request: CaseRequest, state: State) -> dict:
    return {**_documentary_input(state), 'matter': state['matter'],
            'commissioning': _design_input(request, state['inventory'])}


def _decision(request: CaseRequest, journal: Journal, slot: str, stage: Literal['reflect', 'coordinate'],
              context: dict) -> ConstructionDecision | None:
    try:
        return _ask(journal, slot, stage, context, request.qualification.designer, ConstructionDecision)
    except (ValidationError, OutputContractFailure):
        return None


def _draft_repair(state: State, decision: ConstructionDecision) -> tuple[State, dict]:
    plan = MatterPlan.model_validate(state['matter'])
    targets = {row.source_id: row.reason for row in decision.findings}
    original = {brief.id: brief for brief in plan.sources}
    replacements = {brief.id: brief for brief in decision.briefs}
    if (not targets or len(targets) != len(decision.findings) or not targets.keys() <= original.keys()
            or len(replacements) != len(decision.briefs) or not replacements.keys() <= targets.keys()):
        return {'draft_route': 'reflect'}, _rejected('Name distinct existing Sources and revise only their briefs')
    try:
        changed = MatterPlan.model_validate({**plan.model_dump(), 'sources': [
            replacements.get(brief.id, brief) for brief in plan.sources]})
    except ValidationError as error:
        details = error.errors(include_url=False, include_input=False, include_context=False)
        return {'draft_route': 'reflect'}, {**_rejected('The revised brief violates the complete Matter plan'),
                                            'errors': [{'path': list(row['loc']), 'reason': row['msg']}
                                                       for row in details[:24]]}
    return {'matter': changed.model_dump(mode='json'), 'construction_repairs': targets,
            'draft_route': 'authors', 'draft_revision': state.get('draft_revision', 0) + 1}, {
                'status': 'authorized', 'targets': list(targets)}


def _observe(state: State, decision: ConstructionDecision) -> dict:
    if decision.action == 'investigate' and decision.terms:
        return {'status': 'investigated', 'result': _investigate(state, decision.terms)}
    if decision.action == 'inspect' and decision.read:
        documents = {source['id']: source['text'] for source in state['sources']}
        tools = ArtifactTools('reflect', MatterPlan, documents, False)
        try:
            return {'status': 'observed', **tools.apply(decision.read, {}, None).details}
        except RejectedAction as error:
            return _rejected(str(error))
    return _rejected('Supply a Source and offset or a non-empty list of literal search terms')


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
    retained = revision == 0 and state.get('retained_construction', False)
    utility = (BenchmarkUtility.model_validate(state['retained_utility']) if retained
               else _independent_utility(request, journal, state, prefix))
    ready = _ready(request, state, reference, criteria, utility)
    if ready and not policy.reflection:
        assert utility is not None
        return _stop(journal, prefix, utility, utility.rationale, ready=True)
    disputes_path = journal.directory / f'disputes-{revision}.json'
    disputes = DisputeReview.model_validate(read_record(disputes_path)) if disputes_path.exists() else None
    documentary = _construction_context(request, state) if policy.reflection else _documentary_input(state)
    assessments = _assessment_artifacts(reference, disputes)
    context = {**documentary, 'objective': request.objective,
        'criteria': [item.model_dump(mode='json') for item in criteria],
        'graph_relationships': len(reference.graph_edges) if reference else None,
        'formal_targets': len(reference.proofs) if reference else None,
        'diagnostic': state['diagnostic'], 'qualification_failure': state.get('qualification_failure'),
        'utility': utility.model_dump(mode='json') if utility else None,
        'revisions_remaining': request.limits.repairs - revision,
    }
    if policy.reflection:
        context['assessment_artifacts'] = {key: {'entry_count': len(rows)} for key, rows in assessments.items()}
        if disputes and disputes.assessment.defective_source:
            context['triage_repair_source'] = disputes.assessment.defective_source
    else:
        context.update(evidence_alternatives=assessments['proofs'], disputes=disputes.model_dump(mode='json') if disputes else None)
    feedback: dict = {}
    if retained:
        context['construction_audit'] = _audit_construction(request, journal, state)
    investigated = False
    attempted_extension = False
    verification_attempted = False
    verified_repairs: dict[str, str] = {}
    for turn in range(2 if retained else 1, policy.decisions_per_revision + 1):
        slot = f'{prefix}-coordinate-{turn}'
        view = {**context, 'verified_repair_sources': list(verified_repairs)} if policy.reflection else context
        decision = _decision(request, journal, slot, 'coordinate', {**view, 'feedback': feedback})
        if decision is None:
            feedback = _rejected('The coordinator response did not meet its action contract')
            journal.retain(f'{slot}.decision.json', feedback)
            continue
        if decision.action == 'stop':
            journal.retain(f'{slot}.decision.json', {'status': 'stopped', 'rationale': decision.rationale})
            return _stop(journal, prefix, utility, decision.rationale)
        if decision.action == 'accept':
            if policy.reflection and ready:
                journal.retain(f'{slot}.decision.json', {'status': 'accepted', 'rationale': decision.rationale})
                return _stop(journal, prefix, utility, decision.rationale, ready=True)
            feedback = _rejected('Completion requires a satisfactory independent reference, criteria and utility')
        elif decision.action == 'inspect' and policy.reflection:
            feedback = _observe(state, decision)
        elif decision.action == 'inspect_assessment' and policy.reflection:
            feedback = _assessment_entry(assessments, decision.assessment_read)
        elif decision.action == 'investigate' and not investigated and decision.terms:
            investigated = True
            feedback = _observe(state, decision)
        elif decision.action == 'verify' and policy.reflection:
            if verification_attempted:
                feedback = _rejected('The independent construction verification allowance for this revision is spent')
            else:
                feedback, verified_repairs, verification_attempted = _verify_construction(request, journal, state,
                                                                                          slot, decision)
        elif decision.action == 'repair' and verified_repairs:
            targets = set(decision.targets) if decision.targets else set(verified_repairs)
            if state['revision'] >= request.limits.repairs or not targets <= verified_repairs.keys():
                feedback = _rejected('Repair requires remaining revision authority for each independently confirmed Source')
            else:
                require_path_capacity(request, journal, revision_slot=slot)
                repairs = {key: note for key, note in verified_repairs.items() if key in targets}
                feedback = {'status': 'authorized', 'action': 'repair', 'targets': list(repairs)}
                journal.retain(f'{slot}.decision.json', {**feedback, 'rationale': decision.rationale})
                return {'revision': revision + 1, 'repair_source': None, 'construction_repairs': repairs,
                        'objective_route': 'authors'}
        elif decision.action in {'repair', 'reauthor', 'extend', 'investigate'}:
            revised, feedback, attempted_extension = _revision(
                request, journal, state, slot, decision, disputes, utility, attempted_extension)
            if revised:
                journal.retain(f'{slot}.decision.json', {**feedback, 'rationale': decision.rationale})
                return revised
        else:
            feedback = _rejected('This coordination action requires the construction reflection policy')
        journal.retain(f'{slot}.decision.json', {**feedback, 'rationale': decision.rationale})
    return _stop(journal, prefix, utility, 'Bounded construction decisions exhausted without a defensible revision')


def _audit_construction(request: CaseRequest, journal: Journal, state: State) -> dict:
    slot = 'r0-construction-audit'
    plan = MatterPlan.model_validate(state['matter'])
    packet = {**_documentary_input(state), 'matter': plan.model_dump(mode='json', include={'setting', 'sources'})}
    sources = {row['id']: row['text'] for row in state['sources']}
    try:
        audit = _ask(journal, slot, 'audit_construction', packet, request.qualification.designer, DocumentaryAudit)
        expected_checks = {'realism_and_purpose', 'chronology_and_coherence', 'participant_knowledge',
                           'completeness', 'documentary_expression', 'benchmark_utility'}
        if (len(audit.inspected_sources) != len(sources) or set(audit.inspected_sources) != set(sources)
                or len(audit.checks) != len(expected_checks) or {row.area for row in audit.checks} != expected_checks
                or any(not _exact_basis(row, sources) for row in audit.findings)):
            result = _rejected('The audit must account for all Sources and quality checks and cite exact findings')
        else:
            result = {'status': 'inspected', 'findings': [row.model_dump(mode='json') for row in audit.findings],
                      'checks': {row.area: row.verdict for row in audit.checks}}
    except (ValidationError, OutputContractFailure):
        result = _rejected('The construction audit did not meet its response contract')
    journal.retain(f'{slot}.audit.json', result)
    return result


def _assessment_artifacts(reference: Reference | None, disputes: DisputeReview | None) -> dict[str, list[dict]]:
    proofs = [proof.model_dump(mode='json') for proof in reference.proofs] if reference else []
    rows = []
    if disputes:
        judgments = {row.issue_id: row for row in disputes.assessment.dispositions}
        rows = [{'issue': issue.model_dump(mode='json'), 'disposition': judgments[issue.id].model_dump(mode='json')}
                for issue in disputes.issues]
    return {'proofs': proofs, 'disputes': rows}


def _assessment_entry(artifacts: dict[str, list[dict]], selection: AssessmentRead | None) -> dict:
    if selection is None or selection.index >= len(artifacts[selection.artifact]):
        return _rejected('Supply an assessment artifact and a zero-based index within its entry count')
    rows = artifacts[selection.artifact]
    return {'status': 'observed', **selection.model_dump(mode='json'), 'entry_count': len(rows),
            'entry': rows[selection.index]}


def _verify_construction(request: CaseRequest, journal: Journal, state: State, slot: str,
                         decision: ConstructionDecision) -> tuple[dict, dict[str, str], bool]:
    sources = {source['id']: source['text'] for source in state['sources']}
    ids = {row.source_id for row in decision.findings}
    if not ids or len(ids) != len(decision.findings) or any(
            not _exact_basis(row, sources) for row in decision.findings):
        return _rejected('Verification requires a distinct affected Source and exact documentary citations'), {}, False
    packet = {**_documentary_input(state), 'findings': [row.model_dump(mode='json') for row in decision.findings]}
    try:
        result = _ask(journal, f'{slot}-verify', 'verify_construction', packet, request.qualification.adjudicator,
                      ConstructionVerification)
    except (ValidationError, OutputContractFailure):
        return _rejected('Independent construction verification did not return valid findings'), {}, True
    if len(result.findings) != len(ids) or {row.source_id for row in result.findings} != ids or any(
            (row.basis and not _exact_basis(row, sources)) or
            (row.decision == 'confirmed' and (not row.author_instruction or not _exact_basis(row, sources)))
            for row in result.findings):
        return _rejected('Independent verification must account for each issue and ground every confirmed defect'), {}, True
    approved = {row.source_id: row.author_instruction for row in result.findings
                if row.decision == 'confirmed' and row.author_instruction}
    return {'status': 'verified', 'findings': result.model_dump(mode='json')['findings']}, approved, True


def _exact_basis(finding: ConstructionFinding, sources: dict[str, str]) -> bool:
    return (any(item.source_id == finding.source_id for item in finding.basis)
            and all(exact(item, sources) for item in finding.basis))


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
        if decision.targets and set(decision.targets) != {defect.defective_source}:
            return None, _rejected('The proposed targets differ from the independently verified repair scope'), attempted_extension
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
