"""Bounded documentary decisions before and after independent qualification."""
from typing import Annotated, Literal, get_args

from pydantic import Field, ValidationError

from private_client_graph.models.source import Source
from private_client_graph.research.retained_inputs import value_digest

from .artifact_tools import ArtifactTools, ReadSource, RejectedAction
from .construction_tools import (ConstructionFinding, EssentialDocument, FindingDisposition, MaterialityFinding,
                                 decode_tool, issue, rejected_submission, submission, tool_definitions, tool_prompt,
                                 unwrap_object, validation_errors)
from .contracts import (BenchmarkUtility, CaseRequest, Contract, CriterionResult, DisputeReview, Key, MatterPlan,
                        Reference, ReflectionExecution, SourceBrief, Text)
from .qualification import criteria_results, exact
from .providers import ModelRoute, Packet, ProviderResponse
from .reflection_execution import decode_reflection, inspect_sources, reflection_rejection
from .remediation import OutputContractFailure, validate_stage_output
from .reflection_findings import PendingFinding, RepairAttempt, disposition_findings, record_findings, record_repair
from .reflection_progress import ReflectionProgress, reflection_menu
from .storage import Cancelled, Journal, JournalIntegrityError, locked, read_record
from .workflow import (EvidenceSearch, PhraseHint, State, _ask, _authored_documentary, _design_input,
                       _documentary_input, reflection_completion_routes, require_draft_repair_capacity,
                       require_path_capacity, scan_case_sources, stage_packet)


class AssessmentRead(Contract):
    artifact: Literal['proofs', 'disputes']
    index: int = Field(ge=0)


class ConstructionDecision(Contract):
    action: Literal['inspect', 'inspect_assessment', 'investigate', 'verify', 'repair', 'reauthor', 'extend', 'accept', 'stop', 'record_finding', 'disposition_findings']
    rationale: Text
    terms: tuple[Annotated[str, Field(min_length=1, max_length=160, pattern=r'\S')], ...] = Field(
        default=(), max_length=4)
    read: ReadSource | None = None
    findings: tuple[ConstructionFinding, ...] = Field(default=(), max_length=5)
    briefs: tuple[SourceBrief, ...] = Field(default=(), max_length=5)
    targets: tuple[Key, ...] = Field(default=(), max_length=5)
    assessment_read: AssessmentRead | None = None
    dispositions: tuple[FindingDisposition, ...] = Field(default=(), exclude_if=lambda value: not value)
    accept: bool = Field(default=False, exclude_if=lambda value: not value)


class ProportionateDecision(ConstructionDecision):
    findings: tuple[MaterialityFinding, ...] = Field(default=(), max_length=5)
    essential_evidence: tuple[EssentialDocument, ...] = ()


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
    observation: Text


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
        terminal: dict = {'reason': reason}
        if policy.progress:
            reason = 'Progress-aware reflection ended without a valid final disposition'
            terminal = {'reason': reason, 'status': 'progress_limit',
                        'outstanding_findings': [row['id'] for row in _pending_draft_findings(state)]}
        journal.retain('draft-reflection-stop.json', terminal)
        return {'draft_route': 'stop', 'draft_feedback': {'reason': reason}}
    slot = f'r0-reflect-{turn}'
    documentary: State = {**state, 'sources': _authored_documentary(state)}
    context = {**_construction_context(request, documentary), 'feedback': state.get('draft_feedback', {}),
               'turns_remaining': policy.draft_turns - turn,
               'repairs_remaining': policy.draft_repairs - state.get('draft_revision', 0)}
    if policy.findings:
        context['outstanding_findings'] = _pending_draft_findings(state)
    if policy.proportionate:
        context['advisory_findings'] = [row for row in state.get('draft_findings', ()) if row.get('severity') == 'advisory']
    if policy.execution:
        progress = ReflectionProgress(journal, policy, turn, context) if policy.progress else None
        update, feedback = _reflect_with_execution(request, journal, slot, documentary, context, policy.execution,
                                                   progress=progress)
        return {'draft_turn': turn, 'draft_feedback': feedback, **update}
    tools = _draft_tools(context)
    decision, rejection, raw = _decision(request, journal, slot, 'reflect', context, tools)
    if decision is None:
        update, feedback = {'draft_route': 'reflect'}, rejection
    else:
        update, feedback = _apply_draft_action(documentary, context, decision)
        if feedback['status'] == 'rejected':
            feedback = _rejected_action(feedback, raw, decision.action)
    journal.retain(f'{slot}.decision.json', {'decision': decision.model_dump(mode='json') if decision else None,
                                             'feedback': feedback})
    return {'draft_turn': turn, 'draft_feedback': feedback, **update}


def _draft_tools(context: dict) -> list[str]:
    tools = ['inspect_source', 'search_sources', 'accept', 'stop']
    if 'outstanding_findings' in context:
        tools.append('record_finding')
        if context['outstanding_findings']:
            tools.remove('accept')
            tools.append('disposition_findings')
    if context['repairs_remaining'] and context['turns_remaining']:
        tools.append('repair_draft')
    return tools


def _pending_draft_findings(state: State) -> list[dict]:
    return [row for row in state.get('draft_findings', ()) if PendingFinding.model_validate(row).blocks_freeze]


def _apply_draft_action(documentary: State, context: dict, decision: ConstructionDecision) -> tuple[State, dict]:
    if decision.action in {'inspect', 'investigate'}:
        return {'draft_route': 'reflect'}, _observe(documentary, decision)
    if decision.action == 'accept':
        return {'draft_route': 'freeze'}, {'status': 'accepted'}
    if decision.action == 'stop':
        return {'draft_route': 'stop'}, {'status': 'stopped', 'reason': decision.rationale}
    if decision.action == 'repair':
        if context['repairs_remaining'] and context['turns_remaining']:
            return _draft_repair(documentary, decision)
        return {'draft_route': 'reflect'}, _rejected('A draft repair needs a remaining revision and a subsequent reflection turn')
    return {'draft_route': 'reflect'}, _rejected('The action does not apply to this draft')


def _reflect_with_execution(request: CaseRequest, journal: Journal, slot: str, documentary: State,
                            context: dict, policy: ReflectionExecution, *,
                            progress: ReflectionProgress | None = None) -> tuple[State, dict]:
    context = {**context, 'reflection_execution': policy.model_dump(mode='json')}
    names = _draft_tools(context)
    maximum = policy.max_inspections
    if progress is not None:
        context['progress'] = progress.context()
        names = reflection_menu(names, progress.mode, verifying_repair=progress.verifying_repair)
        if progress.mode != 'explore':
            maximum = 1
    packet = _native_packet(request, 'reflect', context, names, max_inspections=maximum)
    if progress is None:
        response = journal.attempt(slot, packet)
    else:
        protected = reflection_completion_routes(request, journal, progress.future_completion_turns)
        response = journal.attempt_preserving(slot, packet, protected)
    following = {**context, 'turns_remaining': max(0, context['turns_remaining'] - 1), 'feedback': {}}
    follow_up = _native_packet(request, 'reflect', following, _draft_tools(following),
                               max_inspections=policy.max_inspections)
    follow_up = follow_up.model_copy(update={'route': journal.maximum_input_route(follow_up.route)})

    # Case cancellation shares this lock. The decision receipt orders local work against that cancellation.
    with locked(journal.directory / '.dispatch.lock'):
        record: dict = {'draft_digest': value_digest(documentary['sources']), 'proposed_actions': []}
        if progress is not None:
            record['progress'] = {'mode': progress.mode, 'tools': names}
        _check_reflection_cancellation(journal, slot, record)
        proportionate = bool(context['commissioning'].get('essential_documents'))
        decoded, errors = decode_reflection(response, names, maximum, proportionate=proportionate)
        update: State = {'draft_route': 'reflect'}
        feedback: dict = {}
        record['proposed_actions'] = decoded
        if decoded and decoded[0]['action'] == 'inspect':
            reads = [ReadSource.model_validate(decision['read']) for decision in decoded]
            feedback, errors = inspect_sources(reads, follow_up, admit=progress.admit_passage if progress else None)
        elif decoded:
            contract = ProportionateDecision if proportionate else ConstructionDecision
            decision = contract.model_validate(decoded[0])
            if 'outstanding_findings' in context:
                update, feedback = _apply_tracked_action(request, journal, slot, documentary, context, decision)
            else:
                update, feedback = _apply_draft_action(documentary, context, decision)
            if feedback['status'] == 'rejected':
                errors = [_scoped_reflection_error(decision, feedback)]
        if errors:
            record['rejection'], feedback = reflection_rejection(response, errors, slot, follow_up)
        if 'outstanding_findings' in context:
            record['findings'] = update.get('draft_findings', documentary.get('draft_findings', []))
        journal.retain(f'{slot}.decision.json', {**record, 'feedback': feedback})
    return update, feedback


def _apply_tracked_action(request: CaseRequest, journal: Journal, slot: str, documentary: State,
                          context: dict, decision: ConstructionDecision) -> tuple[State, dict]:
    records = [PendingFinding.model_validate(row) for row in documentary.get('draft_findings', ())]
    carried = {row.id for row in records if row.first_seen == 'retained'}
    documents = {source['id']: source['text'] for source in documentary['sources']}
    try:
        if decision.action == 'repair' and any(isinstance(row, MaterialityFinding) and row.severity == 'advisory'
                                                for row in decision.findings):
            raise ValueError('Use a targeted repair for a blocking defect or scientifically material uncertainty')
        if decision.action in {'record_finding', 'repair'}:
            records = record_findings(records, decision.findings, documents, slot)
        elif decision.action == 'disposition_findings':
            if any(row.finding_id in carried and row.status == 'deferred' for row in decision.dispositions):
                raise ValueError('Resolve or refute each retained finding with exact current Evidence, or explicitly stop')
            records = disposition_findings(records, decision.dispositions, documents, accept=decision.accept)
        if decision.action == 'accept' or (decision.action == 'disposition_findings' and decision.accept):
            if any(row.id in carried and row.disposition is None for row in records):
                raise ValueError('Resolve or refute each retained finding with exact current Evidence before freezing')
            if isinstance(decision, ProportionateDecision):
                _require_essential_documents(decision, records, documentary.get('essential_sources', {}), documents)
    except ValueError as error:
        return {'draft_route': 'reflect'}, _rejected(str(error))

    update: State
    if decision.action == 'record_finding':
        update, feedback = {'draft_route': 'reflect'}, {'status': 'recorded'}
    elif decision.action == 'disposition_findings':
        if context.get('progress', {}).get('mode') == 'close' and not decision.accept:
            addressed = {row.finding_id for row in decision.dispositions}
            if any(row.blocks_freeze and row.id not in addressed for row in records):
                return {'draft_route': 'reflect'}, _rejected('Disposition every outstanding finding or explicitly stop')
            update, feedback = {'draft_route': 'stop'}, {'status': 'stopped', 'reason': decision.rationale}
        else:
            update = {'draft_route': 'freeze' if decision.accept else 'reflect'}
            feedback = {'status': 'accepted' if decision.accept else 'recorded'}
    else:
        update, feedback = _apply_draft_action(documentary, context, decision)
    if decision.action == 'repair':
        if feedback['status'] == 'authorized':
            refusal = require_draft_repair_capacity(request, journal, slot, update,
                                                    turns_remaining=context['turns_remaining'])
            if refusal:
                update, feedback = {'draft_route': 'reflect'}, _rejected(refusal)
        records = record_repair(records, RepairAttempt(
            slot=slot, status='authorized' if feedback['status'] == 'authorized' else 'rejected',
            targets=tuple(finding.source_id for finding in decision.findings),
            brief_replacements=tuple(brief.id for brief in decision.briefs),
            before_digests=({finding.source_id: value_digest(documents[finding.source_id]) for finding in decision.findings}
                            if isinstance(decision, ProportionateDecision) else None)))
    return {**update, 'draft_findings': [row.model_dump(mode='json') for row in records]}, feedback


def _require_essential_documents(decision: ProportionateDecision, records: list[PendingFinding],
                                 assignments: dict[str, str], documents: dict[str, str]) -> None:
    if any(row.blocks_freeze for row in records):
        raise ValueError('Resolve or refute each blocking defect and material uncertainty before freezing')
    evidence = {item.requirement: item.citation for item in decision.essential_evidence}
    if (not assignments or len(evidence) != len(decision.essential_evidence) or evidence.keys() != assignments.keys()
            or any(citation.source_id != assignments[key] or not exact(citation, documents)
                   for key, citation in evidence.items())):
        raise ValueError('Cite exact text from the assigned Source for each essential documentary requirement')


def _check_reflection_cancellation(journal: Journal, slot: str, record: dict) -> None:
    receipt = journal.directory / 'attempts' / f'{slot}.decision.json'
    cancelled = (journal.directory / 'cancel.json').exists()
    if receipt.exists():
        if read_record(receipt)['feedback']['status'] != 'cancelled':
            return
        if not cancelled:
            raise JournalIntegrityError('Cancelled reflection is missing its Case cancellation')
    if cancelled:
        journal.retain(receipt.name, {**record, 'feedback': {'status': 'cancelled'}})
        raise Cancelled('Case execution was cancelled')


def _scoped_reflection_error(decision: ConstructionDecision, feedback: dict) -> dict:
    return {**issue(['tool_calls', 0, 'arguments'], f'{decision.action}_rejected', feedback['reason']),
            **({'details': feedback['errors']} if 'errors' in feedback else {})}


def _construction_context(request: CaseRequest, state: State) -> dict:
    commissioning = _design_input(request, state['inventory'])
    if 'essential_sources' in state:
        commissioning['essential_sources'] = state['essential_sources']
    return {**_documentary_input(state), 'matter': state['matter'], 'commissioning': commissioning}


def _decision(request: CaseRequest, journal: Journal, slot: str, stage: Literal['reflect', 'coordinate'],
              context: dict, tools: list[str], *, preserve_closure: bool = False
              ) -> tuple[ConstructionDecision | None, dict, dict]:
    packet = (_native_packet(request, stage, context, tools) if request.limits.native_construction else
              stage_packet(stage, context, request.qualification.designer, ConstructionDecision))
    response = (journal.attempt_preserving(slot, packet, _closure_route(request, journal)) if preserve_closure
                else journal.attempt(slot, packet))
    raw = submission(response)
    if request.limits.native_construction:
        decoded, feedback = decode_tool(response, tools)
        return ConstructionDecision.model_validate(decoded) if decoded else None, feedback, raw
    inner = unwrap_object(response.output)
    try:
        return validate_stage_output(response.model_copy(update={'output': inner}) if inner is not None else response,
                                     ConstructionDecision), {}, raw
    except OutputContractFailure as error:
        details = (validation_errors(error.__cause__) if isinstance(error.__cause__, ValidationError)
                   else [issue([], response.output_error or 'response_contract', str(error))])
        return None, rejected_submission(response, details), raw


def _native_packet(request: CaseRequest, stage: Literal['reflect', 'coordinate'], context: dict, tools: list[str],
                   *, max_inspections: int | None = None) -> Packet:
    prompt = tool_prompt(stage, max_inspections=max_inspections)
    proportionate = stage == 'reflect' and bool(context.get('commissioning', {}).get('essential_documents'))
    if stage == 'reflect' and 'outstanding_findings' in context:
        prompt += (' Track outstanding findings across reads. Supply only replacement briefs for named repair targets. '
                   'Omit unchanged briefs. After a rewrite, inspect the changed documentary record. Resolve with '
                   'current exact Source basis, refute with exact Source basis, or defer with a concrete reason. '
                   'Use disposition_findings to accept and close pending findings in the same action.')
    if stage == 'reflect' and (progress := context.get('progress')):
        prompt += (' The progress view lists retained passages and unverified inspection aims. '
                   'Use the current Source bodies and earlier evidence before requesting new evidence. '
                   'A repair observation identifies changed text by Source. Cite exact current text to resolve a finding.')
        if progress['mode'] == 'decide':
            prompt += ' Advance or disposition a documentary concern, or inspect one missing targeted passage.'
        if progress['mode'] == 'close':
            prompt += (' Give an explicit disposition now. If findings remain, disposition them all or stop. '
                       'Set accept to false to close unsuccessfully with the dispositions and reason.')
    if proportionate:
        prompt += (' Distinguish a blocking documentary defect, a scientifically material uncertainty, and an '
                   'advisory imperfection. Focus on the commission mechanism, required Sources, material consistency, '
                   'relationship and Evidence determinability, realism and documentary independence. Record advisory '
                   'findings without repairing them or delaying freeze. For each essential requirement cite exact text '
                   'from the actual document. A plan, instruction or promise to produce it is insufficient. '
                   'A verified unchanged rewrite consumes one opportunity and may be followed by a different targeted '
                   'repair if time and capacity remain. An unresolved material concern prevents acceptance.')
    if stage == 'coordinate' and 'coordination_turns_remaining' in context:
        prompt += (' Close with acceptance when all gates pass and no material finding remains, or state why work '
                   'must stop. On the last turn, choose a disposition or an already authorized revision.')
    return Packet(stage=stage, route=request.qualification.designer, payload=context, output_schema={},
                  tools=tool_definitions(tools, proportionate=proportionate), prompt=prompt)


def _rejected_action(feedback: dict, raw: dict, action: str) -> dict:
    return {**feedback, 'errors': feedback.get('errors') or [
        issue(['arguments'], f'{action}_rejected', feedback['reason'])], 'latest_rejected_submission': raw}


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
    record_completion = policy.version == 'pcg-v5-objective-v2'
    outstanding = _open_draft_findings(state) if record_completion else []
    if record_completion:
        ready = ready and not state.get('qualification_failure') and _triage_complete(disputes)
        if ready and not retained and not outstanding:
            assert utility is not None
            return _complete_from_records(journal, prefix, utility)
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
    if record_completion:
        context['outstanding_draft_findings'] = outstanding
    investigated = False
    attempted_extension = False
    verification_attempted = False
    verified_repairs: dict[str, str] = {}
    for turn in range(2 if retained else 1, policy.decisions_per_revision + 1):
        slot = f'{prefix}-coordinate-{turn}'
        view = {**context, 'verified_repair_sources': list(verified_repairs)} if policy.reflection else context
        can_accept = ready and (not record_completion or not verified_repairs)
        tools = _allowed_tools(request, state, can_accept, disputes, utility, verified_repairs,
                               investigated, attempted_extension, verification_attempted)
        turns_remaining = policy.decisions_per_revision - turn
        if record_completion:
            view['coordination_turns_remaining'] = turns_remaining
            if not turns_remaining:
                tools = [name for name in tools if name in {'accept', 'stop', 'repair_sources', 'reauthor', 'extend'}]
        decision, rejection, raw = _decision(request, journal, slot, 'coordinate', {**view, 'feedback': feedback}, tools,
                                             preserve_closure=record_completion and turns_remaining > 0)
        if decision is None:
            feedback = rejection
            journal.retain(f'{slot}.decision.json', feedback)
            continue
        if decision.action == 'stop':
            journal.retain(f'{slot}.decision.json', {'status': 'stopped', 'rationale': decision.rationale})
            return _stop(journal, prefix, utility, decision.rationale)
        if decision.action == 'accept':
            if policy.reflection and can_accept:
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
        if feedback['status'] == 'rejected':
            feedback = _rejected_action(feedback, raw, decision.action)
        journal.retain(f'{slot}.decision.json', {**feedback, 'rationale': decision.rationale})
    reason = ('Post-freeze coordination exhausted without a valid disposition or authorized revision' if record_completion
              else 'Bounded construction decisions exhausted without a defensible revision')
    return _stop(journal, prefix, utility, reason)


def _open_draft_findings(state: State) -> list[dict]:
    findings = [PendingFinding.model_validate(row) for row in state.get('draft_findings', ())]
    return [row.model_dump(mode='json') for row in findings if row.severity != 'advisory'
            and (row.disposition is None or row.disposition.status == 'deferred')]


def _triage_complete(disputes: DisputeReview | None) -> bool:
    return disputes is None or (disputes.assessment.defective_source is None and all(
        row.decision in {'resolved', 'immaterial'} for row in disputes.assessment.dispositions))


def _complete_from_records(journal: Journal, prefix: str, utility: BenchmarkUtility) -> State:
    with locked(journal.directory / '.dispatch.lock'):
        slot = f'{prefix}.objective-record-completion.json'
        receipt = journal.directory / 'attempts' / slot
        cancelled = (journal.directory / 'cancel.json').exists()
        # Retain the ordering against cancellation even if the worker stops before publishing its result.
        status = read_record(receipt)['status'] if receipt.exists() else 'cancelled' if cancelled else 'completed'
        if status == 'cancelled' and not cancelled:
            raise JournalIntegrityError('Cancelled objective completion is missing its Case cancellation')
        journal.retain(slot, {'status': status})
        if status == 'cancelled':
            raise Cancelled('Case execution was cancelled')
        return _stop(journal, prefix, utility,
                     'Independent qualification, commissioning criteria and utility establish objective completion', ready=True)


def _closure_route(request: CaseRequest, journal: Journal) -> tuple[ModelRoute, ...]:
    return (journal.maximum_input_route(request.qualification.designer),)


def _allowed_tools(request: CaseRequest, state: State, ready: bool, disputes: DisputeReview | None,
                   utility: BenchmarkUtility | None, verified: dict[str, str], investigated: bool,
                   attempted_extension: bool, verification_attempted: bool) -> list[str]:
    policy = request.coordination
    assert policy is not None
    tools = ['inspect_source', 'inspect_assessment', 'stop']
    if not investigated:
        tools.append('search_sources')
    if ready:
        tools.append('accept')
    if not verification_attempted:
        tools.append('verify_construction')
    if state['revision'] < request.limits.repairs:
        defect = disputes and disputes.assessment.defective_source
        if defect or verified:
            tools.append('repair_sources')
        if defect and policy.allow_documentary_reauthoring and utility and utility.documentary_realism == 'concern':
            tools.append('reauthor')
        if policy.allow_source_extension and not attempted_extension and _extension_is_justified(state, utility):
            tools.append('extend')
    return tools


def _audit_construction(request: CaseRequest, journal: Journal, state: State) -> dict:
    slot = 'r0-construction-audit'
    plan = MatterPlan.model_validate(state['matter'])
    packet = {**_documentary_input(state), 'matter': plan.model_dump(mode='json', include={'setting', 'sources'})}
    sources = {row['id']: row['text'] for row in state['sources']}
    response = journal.attempt(slot, stage_packet('audit_construction', packet, request.qualification.designer,
                                                  DocumentaryAudit))
    result = _audit_findings(response, sources)
    journal.retain(f'{slot}.audit.json', result)
    return result


def _audit_findings(response: ProviderResponse, sources: dict[str, str]) -> dict:
    if response.output_error or response.finish_reason not in {None, 'stop'}:
        return rejected_submission(response, [issue([], response.output_error or 'incomplete_response',
                                                     'Audit requires a complete JSON response')])
    inner = unwrap_object(response.output)
    data = response.output if inner is None else inner
    errors = []
    try:
        DocumentaryAudit.model_validate(data)
    except ValidationError as error:
        errors.extend(validation_errors(error))
    ids = data.get('inspected_sources')
    if not isinstance(ids, list) or sorted(str(item) for item in ids) != sorted(sources):
        errors.append(issue(['inspected_sources'], 'incomplete_source_review', 'Account for every frozen Source exactly once'))
    checks = {}
    audit_checks = data.get('checks')
    if isinstance(audit_checks, list):
        for row in audit_checks:
            try:
                check = AuditObservation.model_validate(row)
            except ValidationError:
                continue
            if check.area in checks:
                errors.append(issue(['checks'], 'duplicate_check', f'Only one observation is allowed for {check.area}'))
            else:
                checks[check.area] = check.verdict
    if set(checks) != set(get_args(AuditArea)):
        errors.append(issue(['checks'], 'incomplete_checklist', 'Provide an observation for every quality-check area'))
    findings = []
    raw_findings = data.get('findings')
    if isinstance(raw_findings, list):
        for index, row in enumerate(raw_findings):
            try:
                finding = ConstructionFinding.model_validate(row)
            except ValidationError:
                continue
            if _exact_basis(finding, sources):
                findings.append(finding.model_dump(mode='json'))
            else:
                errors.append(issue(['findings', index, 'basis'], 'non_exact_finding',
                                    'Cite verbatim evidence including a member from the affected Source'))
    outcome = {'status': 'partial' if errors else 'inspected', 'findings': findings, 'checks': checks,
               'recovered_wrapper': inner is not None}
    if errors:
        outcome.update(errors=errors, latest_rejected_submission=submission(response))
    return outcome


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
    if request.limits.construction_handoff:
        errors = _verification_proposal_errors(decision.findings, sources)
        if errors:
            return {'status': 'rejected', 'reason': errors[0]['message'], 'errors': errors}, {}, False
    elif not ids or len(ids) != len(decision.findings) or any(
            not _exact_basis(row, sources) for row in decision.findings):
        return _rejected('Verification requires a distinct affected Source and exact documentary citations'), {}, False
    packet = {**_documentary_input(state), 'findings': [row.model_dump(mode='json') for row in decision.findings]}
    if request.limits.native_construction:
        verification = stage_packet('verify_construction', packet, request.qualification.adjudicator,
                                    ConstructionVerification, structured=True)
        policy = request.coordination
        if policy and policy.version == 'pcg-v5-objective-v2':
            response = journal.attempt_preserving(f'{slot}-verify', verification, _closure_route(request, journal))
        else:
            response = journal.attempt(f'{slot}-verify', verification)
        try:
            result = validate_stage_output(response, ConstructionVerification)
        except OutputContractFailure as error:
            details = (validation_errors(error.__cause__) if isinstance(error.__cause__, ValidationError)
                       else [issue([], response.output_error or 'verification_response', str(error))])
            return {**_rejected('Independent verifier response failed validation'),
                    'verifier_diagnostics': details}, {}, True
    else:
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


def _verification_proposal_errors(findings: tuple[ConstructionFinding, ...], sources: dict[str, str]) -> list[dict]:
    if not findings:
        return [issue(['arguments', 'findings'], 'missing_finding', 'Submit at least one exact-cited finding')]
    seen: dict[str, int] = {}
    errors = []
    for index, finding in enumerate(findings):
        path: list[str | int] = ['arguments', 'findings', index]
        if finding.source_id not in sources:
            errors.append(issue([*path, 'source_id'], 'unknown_source', 'Choose an affected Source from this revision'))
        if finding.source_id in seen:
            errors.append(issue([*path, 'source_id'], 'duplicate_source',
                                f'Source already appears at findings[{seen[finding.source_id]}]. Submit one finding '
                                'per affected Source with the relevant exact citations.'))
        else:
            seen[finding.source_id] = index
        if not any(member.source_id == finding.source_id for member in finding.basis):
            errors.append(issue([*path, 'basis'], 'missing_affected_source_citation',
                                'Include at least one verbatim citation from the affected Source'))
        for item, member in enumerate(finding.basis):
            if member.source_id not in sources:
                errors.append(issue([*path, 'basis', item, 'source_id'], 'unknown_source',
                                    'Choose a citation Source from this revision'))
            elif not exact(member, sources):
                errors.append(issue([*path, 'basis', item, 'quote'], 'non_exact_quote',
                                    'Copy verbatim Source body text using inspect_source'))
    return errors


def _exact_basis(finding: ConstructionFinding, sources: dict[str, str]) -> bool:
    return (any(item.source_id == finding.source_id for item in finding.basis)
            and all(exact(item, sources) for item in finding.basis))


def _independent_utility(request: CaseRequest, journal: Journal, state: State, prefix: str) -> BenchmarkUtility | None:
    route = request.qualification.adjudicator.model_copy(update={'output_limit': 8192})
    payload = {**_documentary_input(state), 'objective': request.objective, 'inventory': state['inventory']}
    reflection = request.coordination.reflection if request.coordination else None
    suffix = None
    if reflection and reflection.proportionate:
        payload['essential_documents'] = reflection.essential_documents
        payload['essential_sources'] = state['essential_sources']
        suffix = ('Independently verify that the actual Sources contain every essential document. If an essential '
                  'document is absent or only proposed rather than present, mark documentary_realism as a concern.')
    try:
        return _ask(journal, f'{prefix}-utility', 'utility', payload, route, BenchmarkUtility, prompt_suffix=suffix)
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
    return scan_case_sources(EvidenceSearch(hints, 'construction-investigation'), sources)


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
