"""Provider-free recovery contracts, lexical coverage, and atomic publication."""
import pytest
from pydantic import ValidationError

from private_client_graph.extraction.evidence_recovery import (
    RecoveryFlag, RecoveryPlanningPacket, RecoveryPlanningResponse, RecoveryReassessmentPacket,
    RecoveryReassessmentResponse, RecoverySearchPlan, recovery_planning_messages,
    recovery_reassessment_messages, verify_recovery_plan,
)
from private_client_graph.extraction.recovery_publication import publish_recovery, validate_recovery_change
from private_client_graph.extraction.recovery_search import scan_recovery_sources, verify_recovery_search
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult, SourcedRelationshipCandidate
from private_client_graph.models.source import Source


def fixture():
    sources = [Source(id='s1', title='First', text='Ada is trustee of Fir Trust. Deed PD-6834-R took effect.'),
               Source(id='s2', title='Second', text='Delivery PD-68?4-R occurred before cutoff. Signed jointly.')]
    candidate = SourcedRelationshipCandidate(source_name='Ada', relationship_type='trustee_of', target_name='Fir Trust',
        source_id='s1', supporting_text='Ada is trustee of Fir Trust.')
    merged = SourcedExtractionResult(relationships=[candidate])
    graph = build_canonical_state(merged.relationships, sources=sources)
    flag = RecoveryFlag(flag_id='opaque', relationship={
        'source_name': 'Ada', 'relationship_type': 'trustee_of', 'target_name': 'Fir Trust'},
        rationale='Was joint delivery effective before cutoff?', citations=[],
        existing_evidence=[{'source_id': 's1', 'quotation': candidate.supporting_text}])
    plan = RecoverySearchPlan(flag_id='opaque', status='search', missing_fact='Was the deed delivered jointly?',
        hints=[{'id': 'h1', 'kind': 'document_reference', 'text': 'PD-6834-R'}])
    packet = RecoveryReassessmentPacket(flag=flag, plan=plan, search=scan_recovery_sources(plan, sources))
    return sources, merged, graph, flag, plan, packet


def response(status='confirm', **fields):
    decision = dict(flag_id='opaque', status=status, rationale='The record establishes the decisive fact.',
                    passage_ids=['p002'])
    if status == 'confirm':
        decision['attachments'] = []
    decision.update(fields)
    return RecoveryReassessmentResponse.model_validate({'decision': decision})


def test_scoped_packets_exclude_complete_sources_and_other_relationships():
    _, _, _, flag, _, packet = fixture()
    planning = recovery_planning_messages(RecoveryPlanningPacket(flag=flag))[1][1]
    reassessment = recovery_reassessment_messages(packet)[1][1]
    assert 'sources' not in planning and 'text' not in planning
    assert 'existing_evidence' in planning and 'citations' in planning
    assert 'missing_fact' in reassessment and 'limitations' in reassessment
    assert 'source_hashes' not in reassessment and '"hits"' not in reassessment
    assert 'workers' not in reassessment


def test_plans_bind_flag_and_reject_extra_blank_duplicate_and_hint_limits():
    _, _, _, flag, plan, _ = fixture()
    packet = RecoveryPlanningPacket(flag=flag)
    assert verify_recovery_plan(packet, RecoveryPlanningResponse(decision=plan)) == plan
    changed = plan.model_copy(update={'flag_id': 'other'})
    with pytest.raises(ValueError, match='flag ID'):
        verify_recovery_plan(packet, RecoveryPlanningResponse(decision=changed))
    for changes in ({'missing_fact': ' '}, {'hints': plan.hints * 9}, {'hints': plan.hints * 2}, {'extra': True}):
        with pytest.raises(ValidationError):
            RecoverySearchPlan.model_validate({**plan.model_dump(), **changes})
    skip = RecoveryPlanningResponse.model_validate({'decision': dict(flag_id='opaque', status='skip',
        reason='rationale_mismatch', explanation='The rationale discusses another person.')})
    assert verify_recovery_plan(packet, skip).status == 'skip'


def test_search_exact_partial_unicode_boundaries_and_replay():
    _, _, _, _, plan, _ = fixture()
    text = '☃ PD-6834-R PD-68?4-R XPD-6834-R PD-6834-R9 PD-6?34-R PD-68??-R'
    sources = [Source(id='x', title='X', text=text)]
    record = scan_recovery_sources(plan, sources)
    hits = record.passages[0].hits
    assert [(text[h.start:h.end], h.match_type) for h in hits] == [
        ('PD-6834-R', 'literal'), ('PD-68?4-R', 'partial_reference'), ('PD-6?34-R', 'partial_reference')]
    assert hits[0].start == 2
    assert record.model_dump_json() == scan_recovery_sources(plan, sources).model_dump_json()
    verify_recovery_search(record, plan, sources)
    with pytest.raises(ValueError, match='hash mismatch'):
        verify_recovery_search(record, plan, [sources[0].model_copy(update={'text': text + '!'})])
    tampered = record.model_copy(deep=True)
    tampered.passages[0].start = 1
    with pytest.raises(ValueError, match='replay'):
        verify_recovery_search(tampered, plan, sources)


def test_search_caps_and_omissions_include_all_sources_and_hints():
    _, _, _, _, plan, _ = fixture()
    text = ('PD-6834-R' + ' ' * 1100) * 5
    sources = [Source(id=f's{i}', title='Repeated', text=text) for i in range(5)]
    record = scan_recovery_sources(plan, sources)
    assert len(record.passages) == 12
    assert record.source_ids == [s.id for s in sources]
    assert all(len(p.text) <= 960 for p in record.passages)
    assert record.coverage[0].omitted_source_cap == 2
    assert record.coverage[-1].omitted_flag_cap == 5
    assert record.hints_with_passages == ['h1']
    assert [p.source_id for p in record.passages[:3]] == ['s0'] * 3


def test_empty_completed_search_requires_no_passages_unresolved():
    sources, _, _, flag, plan, _ = fixture()
    plan = plan.model_copy(update={'hints': [plan.hints[0].model_copy(update={'text': 'MISSING'})]})
    packet = RecoveryReassessmentPacket(flag=flag, plan=plan, search=scan_recovery_sources(plan, sources))
    result = validate_recovery_change(packet, response('unresolved', passage_ids=[], reason='no_passages'),
                                     sources, receipt_id='receipt')
    assert result.status == 'unresolved'
    with pytest.raises(ValueError, match='Empty search'):
        validate_recovery_change(packet, response('unresolved', passage_ids=[], reason='insufficient_passages'),
                                 sources, receipt_id='receipt')


def test_response_contradictions_unknown_passages_and_wrong_target_are_rejected():
    sources, _, _, _, _, packet = fixture()
    for decision in (response(flag_id='different'), response(passage_ids=['absent']),
                     response(passage_ids=['p002', 'p002'])):
        with pytest.raises(ValueError):
            validate_recovery_change(packet, decision, sources, receipt_id='receipt')
    with pytest.raises(ValidationError):
        response('remove', attachments=[])
    with pytest.raises(ValidationError):
        response(edge={'source_name': 'Other'})
    with pytest.raises(ValueError, match='contradicts'):
        validate_recovery_change(packet, response('unresolved', reason='no_passages'), sources, receipt_id='receipt')


def test_confirmation_preserves_original_and_attributes_new_source_and_occurrence():
    sources, merged, graph, flag, _, packet = fixture()
    quotation = 'Signed jointly.'
    change = validate_recovery_change(packet, response(attachments=[dict(passage_id='p002', quotation=quotation,
        explanation='Joint signatures supply the missing condition.')]), sources, receipt_id='sealed')
    attachment = change.attachments[0]
    assert attachment.source_id == 's2' and sources[1].text[attachment.start:attachment.end] == quotation
    assert attachment.receipt_id == 'sealed' and not attachment.already_attached
    publication = publish_recovery(graph, merged, [flag], [change])
    assert publication.status == 'fully_recovered'
    assert publication.applied_flag_ids == ['opaque'] and publication.remaining_flag_ids == []
    assert {(e.source_id, e.supporting_text) for e in publication.graph.evidence} == {
        ('s1', 'Ada is trustee of Fir Trust.'), ('s2', quotation)}
    assert len(graph.evidence) == 1 and len(merged.relationships) == 1


def test_duplicate_existing_attachment_is_audited_without_an_extra_attachment():
    sources, merged, graph, flag, _, packet = fixture()
    change = validate_recovery_change(packet, response(passage_ids=['p001'], attachments=[dict(passage_id='p001',
        quotation='Ada is trustee of Fir Trust.', explanation='Confirms existing evidence.')]), sources, receipt_id='r')
    assert change.attachments[0].already_attached
    publication = publish_recovery(graph, merged, [flag], [change])
    assert publication.graph == graph and len(publication.candidates.relationships) == 1


def test_invalid_attachment_rejects_entire_flag_and_removal_keeps_shared_evidence():
    sources, merged, graph, flag, _, packet = fixture()
    with pytest.raises(ValueError, match='verbatim'):
        validate_recovery_change(packet, response(attachments=[dict(passage_id='p002', quotation='Invented',
            explanation='Fabricated')]), sources, receipt_id='r')
    other = merged.relationships[0].model_copy(update={'source_name': 'Beth'})
    merged = SourcedExtractionResult(relationships=[*merged.relationships, other])
    graph = build_canonical_state(merged.relationships, sources=sources)
    change = validate_recovery_change(packet, response('remove'), sources, receipt_id='r')
    publication = publish_recovery(graph, merged, [flag], [change])
    assert publication.status == 'fully_recovered'
    assert len(publication.graph.relationships) == 1 and len(publication.graph.evidence) == 1
    assert publication.graph.entities[0].name == 'Beth'


def test_conflicts_retain_flags_and_final_builder_failure_falls_back(monkeypatch):
    sources, merged, graph, flag, _, packet = fixture()
    confirm = validate_recovery_change(packet, response(), sources, receipt_id='r')
    remove = validate_recovery_change(packet, response('remove'), sources, receipt_id='r')
    publication = publish_recovery(graph, merged, [flag], [confirm, remove])
    assert publication.status == 'unchanged' and publication.remaining_flag_ids == ['opaque']
    assert publication.diagnostics['opaque']
    def fail(*args, **kwargs):
        raise ValueError('forced construction failure')
    monkeypatch.setattr('private_client_graph.extraction.recovery_publication.build_canonical_state', fail)
    fallback = publish_recovery(graph, merged, [flag], [confirm])
    assert fallback.status == 'fallback' and fallback.graph == graph
    assert fallback.proposals == [confirm] and fallback.applied_flag_ids == []
    assert fallback.remaining_flag_ids == ['opaque']


def test_no_flags_is_a_deterministic_passthrough():
    _, merged, graph, _, _, _ = fixture()
    publication = publish_recovery(graph, merged, [], [])
    assert publication.status == 'no_flags' and publication.graph == graph


def test_independent_flag_applies_while_conflicting_target_remains_open():
    sources, merged, _, flag, plan, packet = fixture()
    other = merged.relationships[0].model_copy(update={'source_name': 'Beth'})
    merged = SourcedExtractionResult(relationships=[*merged.relationships, other])
    graph = build_canonical_state(merged.relationships, sources=sources)
    second = flag.model_copy(update={'flag_id': 'second', 'relationship': flag.relationship.model_copy(
        update={'source_name': 'Beth'})})
    second_plan = plan.model_copy(update={'flag_id': 'second'})
    second_packet = RecoveryReassessmentPacket(flag=second, plan=second_plan,
        search=scan_recovery_sources(second_plan, sources))
    confirm = validate_recovery_change(packet, response(), sources, receipt_id='r1')
    remove = validate_recovery_change(packet, response('remove'), sources, receipt_id='r2')
    independent = validate_recovery_change(second_packet, response(flag_id='second'), sources, receipt_id='r3')
    publication = publish_recovery(graph, merged, [flag, second], [confirm, remove, independent])
    assert publication.status == 'partially_recovered'
    assert publication.applied_flag_ids == ['second'] and publication.remaining_flag_ids == ['opaque']
    assert publication.graph == graph


def test_identical_quotation_in_other_source_keeps_explicit_attribution():
    sources, merged, graph, flag, plan, _ = fixture()
    sources[1].text += ' Ada is trustee of Fir Trust.'
    graph = build_canonical_state(merged.relationships, sources=sources)
    packet = RecoveryReassessmentPacket(flag=flag, plan=plan, search=scan_recovery_sources(plan, sources))
    change = validate_recovery_change(packet, response(attachments=[dict(passage_id='p002',
        quotation='Ada is trustee of Fir Trust.', explanation='Independent documentary source.')]), sources, receipt_id='r')
    assert change.attachments[0].source_id == 's2' and not change.attachments[0].already_attached
    publication = publish_recovery(graph, merged, [flag], [change])
    assert len(publication.graph.evidence) == 2
    assert {e.source_id for e in publication.graph.evidence} == {'s1', 's2'}


def test_final_preservation_failure_withholds_all_proposals(monkeypatch):
    sources, merged, graph, flag, _, packet = fixture()
    change = validate_recovery_change(packet, response(), sources, receipt_id='r')
    from private_client_graph.extraction import recovery_publication
    real_builder = recovery_publication.build_canonical_state
    calls = 0
    def lose_final_evidence(*args, **kwargs):
        nonlocal calls
        calls += 1
        state = real_builder(*args, **kwargs)
        if calls == 2:
            state.relationships[0].evidence_ids = []
        return state
    monkeypatch.setattr(recovery_publication, 'build_canonical_state', lose_final_evidence)
    publication = publish_recovery(graph, merged, [flag], [change])
    assert publication.status == 'fallback' and publication.graph == graph
    assert publication.applied_flag_ids == [] and publication.proposals == [change]
