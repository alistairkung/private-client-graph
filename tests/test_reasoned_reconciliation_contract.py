import json

import pytest
from pydantic import ValidationError

from private_client_graph.extraction.parallel_discovery import DocumentaryFinding, FindingQuotation, WorkerOutput, WorkerRole
from private_client_graph.extraction.reasoned_reconciliation import (
    ReconciliationResult,
    build_reconciliation_packet,
    project_reconciliation,
    reconciliation_messages,
)
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.models.types import RelationshipType


def _candidate(source: Source, first: str, kind: RelationshipType, second: str,
               quote: str | None = None) -> SourcedRelationshipCandidate:
    return SourcedRelationshipCandidate(source_name=first, relationship_type=kind, target_name=second,
                                        source_id=source.id, supporting_text=quote if quote is not None else source.text)


def _fixture(graph: list[SourcedRelationshipCandidate], evidence: list[SourcedRelationshipCandidate], *,
             graph_findings: list[DocumentaryFinding] | None = None,
             evidence_findings: list[DocumentaryFinding] | None = None) -> dict[WorkerRole, WorkerOutput]:
    return {
        'graph_worker': WorkerOutput(relationships=graph, findings=graph_findings or []),
        'evidence_worker': WorkerOutput(relationships=evidence, findings=evidence_findings or []),
    }


def _response(*decisions: dict) -> ReconciliationResult:
    return ReconciliationResult.model_validate({'decisions': list(decisions)})


def _relationship(first: str, kind: RelationshipType, second: str) -> dict:
    return {'source_name': first, 'relationship_type': kind, 'target_name': second}


def _condition(first: str, kind: RelationshipType, second: str, source: Source, explanation: str) -> DocumentaryFinding:
    return DocumentaryFinding(source_name=first, relationship_type=kind, target_name=second, kind='condition',
        quotations=[FindingQuotation(source_id=source.id, supporting_text=source.text)], explanation=explanation)


def test_corrects_both_db000_parent_proposals_and_preserves_both_quotation_origins():
    statement = Source(id='v8q2m', title='Signed statement',
                       text='I am Orla Vennick. I am the child of Tobin Keldrow.')
    identification = Source(id='f7j4s', title='Identification note',
                            text='Orla Vennick is the parent of the person named above.')
    instructions = Source(id='y3c6v', title='Signed instructions', text='Leona Sedgewick is my child.')
    orla_leona = _relationship('Orla Vennick', 'parent_of', 'Leona Sedgewick')
    packet = build_reconciliation_packet([statement, identification, instructions], _fixture([
        _candidate(statement, 'Orla Vennick', 'parent_of', 'Orla Vennick'),
        _candidate(identification, 'Orla Vennick', 'parent_of', 'Leona Sedgewick'),
    ], [
        _candidate(statement, 'Orla Vennick', 'parent_of', 'Niall Caster'),
        _candidate(instructions, 'Orla Vennick', 'parent_of', 'Leona Sedgewick'),
    ]))
    response = _response(
        {'inputs': ['g-c1', 'e-c1'], 'disposition': 'correct',
         'relationship': _relationship('Tobin Keldrow', 'parent_of', 'Orla Vennick'),
         'attachments': ['q1'], 'rationale': "Orla's signed statement identifies Tobin as her parent."},
        {'inputs': ['g-c2', 'e-c2'], 'disposition': 'retain', 'relationship': orla_leona,
         'attachments': ['q2', 'q3'], 'rationale': 'The identification and instructions identify the same child.'},
    )

    assert packet.evidence[0].source_id == statement.id
    assert [(item.role, item.input_reference) for item in packet.evidence[0].occurrences] == [
        ('graph_worker', 'g-c1'), ('evidence_worker', 'e-c1'),
    ]
    projected = project_reconciliation(packet, response)
    assert projected.relationships == [
        _candidate(statement, 'Tobin Keldrow', 'parent_of', 'Orla Vennick'),
        _candidate(identification, 'Orla Vennick', 'parent_of', 'Leona Sedgewick'),
        _candidate(instructions, 'Orla Vennick', 'parent_of', 'Leona Sedgewick'),
    ]
    assert len(build_canonical_state(projected.relationships, sources=packet.sources).relationships) == 2


def test_packet_message_is_json_and_empty_worker_outputs_allow_an_empty_decision_list():
    notice = Source(id='notice', title='Notice', text='No person was appointed. {Preserve the braces.}')
    deed = Source(id='deed', title='Deed', text='The trustees have power of appointment.')
    packet = build_reconciliation_packet([notice, deed], _fixture([], []))

    system, user = reconciliation_messages(packet)
    assert system[0] == 'system'
    assert '{"decisions":[]}' in system[1]
    assert user[0] == 'human'
    assert json.loads(user[1])['sources'] == [notice.model_dump(), deed.model_dump()]
    assert project_reconciliation(packet, _response()).relationships == []


def test_correction_must_change_a_candidate_when_one_was_raised():
    deed = Source(id='deed', title='Deed', text='Iona Brell is trustee. Maren Voss is the appointor.')
    candidate = _candidate(deed, 'Iona Brell', 'trustee_of', 'Settlement', 'Iona Brell is trustee.')
    finding = DocumentaryFinding(source_name='Maren Voss', relationship_type='trustee_of', target_name='Settlement',
        kind='contradiction', quotations=[{'source_id': deed.id, 'supporting_text': 'Maren Voss is the appointor.'}],
        explanation='Maren holds the appointment power.')
    packet = build_reconciliation_packet([deed], _fixture([candidate], [], evidence_findings=[finding]))

    with pytest.raises(ValueError, match='correct must change a worker-raised relationship'):
        project_reconciliation(packet, _response({
            'inputs': ['g-c1', 'e-f1'], 'disposition': 'correct', 'attachments': ['q1'],
            'relationship': _relationship('Iona Brell', 'trustee_of', 'Settlement'),
            'rationale': 'The competing finding does not change the original relationship.',
        }))


def test_finding_only_dispositions_for_one_relationship_cannot_overlap():
    source = Source(id='notice', title='Notice', text='The original cannot be released yet.')
    finding = DocumentaryFinding(source_name='Tamsin Kell', relationship_type='trustee_of', target_name='Settlement',
        kind='condition', quotations=[{'source_id': source.id, 'supporting_text': source.text}],
        explanation='The original will not take effect before release.')
    packet = build_reconciliation_packet([source], _fixture([], [], graph_findings=[finding],
                                                          evidence_findings=[finding]))

    with pytest.raises(ValueError, match='overlapping dispositions'):
        project_reconciliation(packet, _response(
            {'inputs': ['g-f1'], 'disposition': 'remove', 'rationale': 'Release did not occur.'},
            {'inputs': ['e-f1'], 'disposition': 'unresolved', 'rationale': 'Release remains uncertain.'},
        ))


def test_every_relationship_named_in_a_withholding_decision_must_remain_unpublished():
    register = Source(id='r5n8', title='Register', text='Delivered under parent deed PD-68?4-R.')
    candidate = _candidate(register, 'Rhea Marden', 'beneficiary_of', 'Alder Quay')
    finding = _condition('Rhea Marden', 'beneficiary_of', 'Flint Orchard', register,
                         'The unreadable parent reference allows both settlements.')
    packet = build_reconciliation_packet([register], _fixture([candidate], [], evidence_findings=[finding]))

    with pytest.raises(ValueError, match='overlapping dispositions|final relationship conflicts'):
        project_reconciliation(packet, _response(
            {'inputs': ['g-c1', 'e-f1'], 'disposition': 'unresolved', 'rationale_evidence': ['q1'],
             'rationale': 'Both claims depend on the unreadable parent deed reference.'},
            {'inputs': ['e-f1'], 'disposition': 'add', 'attachments': ['q1'],
             'relationship': _relationship('Rhea Marden', 'beneficiary_of', 'Flint Orchard'),
             'rationale': 'Adding Flint Orchard contradicts the unresolved disposition above.'},
        ))


def test_d1_keeps_invalid_candidate_visible_without_making_its_quote_attachable():
    memo = Source(id='d1', title='Memo', text='Iona Brell is trustee.')
    decoy = Source(id='decoy', title='Notes', text='PLACEHOLDER')
    invalid = _candidate(memo, 'Maren Voss', 'trustee_of', 'Settlement', 'PLACEHOLDER')
    valid = _candidate(memo, 'Iona Brell', 'trustee_of', 'Settlement')
    packet = build_reconciliation_packet([memo, decoy], _fixture([invalid, valid], []))
    original = packet.workers['graph_worker'].candidates[0]
    assert original.candidate == invalid
    assert original.evidence_reference is None

    retain_valid = {'inputs': ['g-c2'], 'disposition': 'retain', 'attachments': ['q1'],
                    'relationship': _relationship('Iona Brell', 'trustee_of', 'Settlement'),
                    'rationale': 'The memo identifies the trustee.'}
    with pytest.raises(ValueError, match='Unknown reconciliation attachment reference: q2'):
        project_reconciliation(packet, _response({
            'inputs': ['g-c1'], 'disposition': 'retain', 'attachments': ['q2'],
            'relationship': _relationship('Maren Voss', 'trustee_of', 'Settlement'),
            'rationale': 'The memo allegedly identifies the trustee.',
        }, retain_valid))

    result = project_reconciliation(packet, _response({
        'inputs': ['g-c1'], 'disposition': 'remove', 'context_sources': [memo.id],
        'rationale': 'The candidate names Maren and its quotation is absent from the attributed Source.',
    }, retain_valid))
    assert result.relationships == [valid]


def test_reconciler_schema_rejects_rewritten_quotation_text():
    with pytest.raises(ValidationError, match='extra_forbidden'):
        _response({'inputs': ['e-f1'], 'disposition': 'remove', 'rationale': 'Unsupported claim.',
                   'supporting_text': 'Rewritten quotation.'})


def test_a0_projected_appointment_preserves_the_recovered_condition_and_release():
    original = Source(id='office', title='Office book', text='Darren Brell is the original second-seat trustee.')
    instrument = Source(id='LX6R', title='Appointment',
                        text='On release of OC-517, Darren Brell retires and Tamsin Kell takes his seat.')
    register = Source(id='MP2Z', title='Register', text='OC-517 — Perrin Saye — RELEASED 17 September, 12:20.')
    darren = _candidate(original, 'Darren Brell', 'trustee_of', 'Wrenhollow Settlement')
    tamsin = _candidate(instrument, 'Tamsin Kell', 'trustee_of', 'Wrenhollow Settlement')
    release = _condition('Tamsin Kell', 'trustee_of', 'Wrenhollow Settlement', register,
                         'The authorised release satisfies the instrument condition.')
    packet = build_reconciliation_packet([original, instrument, register], _fixture([darren, tamsin], [],
                                                                                   evidence_findings=[release]))

    projected = project_reconciliation(packet, _response(
        {'inputs': ['g-c1'], 'disposition': 'remove', 'rationale_evidence': ['q2', 'q3'],
         'rationale': 'Darren held the seat before the authorised release.'},
        {'inputs': ['g-c2', 'e-f1'], 'disposition': 'retain', 'attachments': ['q2', 'q3'],
         'relationship': _relationship('Tamsin Kell', 'trustee_of', 'Wrenhollow Settlement'),
         'rationale': 'The authorised release took effect under the appointment instrument.'},
    ))
    assert projected.relationships == [tamsin, _candidate(register, 'Tamsin Kell', 'trustee_of',
                                                        'Wrenhollow Settlement')]


@pytest.mark.parametrize('deed_reference', ['PD-6894-R', 'PD-68?4-R'])
def test_c0_and_c2_multi_source_and_unresolved_decisions_preserve_independent_edges(deed_reference: str):
    trustees = 'Original trustees: Nell Carvane and Tobin Rell'
    flint = Source(id='x2c9', title='Flint Orchard deed', text=f'Parent deed reference: PD-6894-R.\n{trustees}')
    alder = Source(id='m4v7', title='Alder Quay deed', text=f'Parent deed reference: PD-6834-R.\n{trustees}')
    designation = Source(id='h6q3', title='Designation', text='SD-Q7M2 designates Rhea Marden on joint delivery.')
    register = Source(id='r5n8', title='Register', text=f'Joint delivery of SD-Q7M2 under {deed_reference}.')
    flint_trustee = _candidate(flint, 'Nell Carvane', 'trustee_of', 'Flint Orchard', trustees)
    alder_trustee = _candidate(alder, 'Nell Carvane', 'trustee_of', 'Alder Quay', trustees)
    flint_rhea = _relationship('Rhea Marden', 'beneficiary_of', 'Flint Orchard')
    deed_match = _condition('Rhea Marden', 'beneficiary_of', 'Flint Orchard', register,
                            'Use the deed reference to identify the applicable settlement.')
    designation_finding = _condition('Rhea Marden', 'beneficiary_of', 'Flint Orchard', designation,
                                     'The designation depends on joint delivery.')
    packet = build_reconciliation_packet([flint, alder, designation, register], _fixture(
        [flint_trustee, alder_trustee], [], graph_findings=[designation_finding], evidence_findings=[deed_match]))
    assert [(item.reference, item.source_id, item.supporting_text) for item in packet.evidence[:2]] == [
        ('q1', 'x2c9', trustees), ('q2', 'm4v7', trustees),
    ]

    retained = [
        {'inputs': ['g-c1'], 'disposition': 'retain', 'attachments': ['q1'],
         'relationship': _relationship('Nell Carvane', 'trustee_of', 'Flint Orchard'),
         'rationale': 'The Flint Orchard deed establishes its own trustees.'},
        {'inputs': ['g-c2'], 'disposition': 'retain', 'attachments': ['q2'],
         'relationship': _relationship('Nell Carvane', 'trustee_of', 'Alder Quay'),
         'rationale': 'The Alder Quay deed independently establishes its own trustees.'},
    ]
    if deed_reference == 'PD-6894-R':
        beneficiary = {'inputs': ['g-f1', 'e-f1'], 'disposition': 'add', 'relationship': flint_rhea,
                       'attachments': ['q3', 'q4'], 'context_sources': ['x2c9'],
                       'rationale': 'The register matches the recovered designation to the Flint Orchard deed.'}
        expected = [flint_trustee, alder_trustee, _candidate(designation, 'Rhea Marden', 'beneficiary_of',
                    'Flint Orchard'), _candidate(register, 'Rhea Marden', 'beneficiary_of', 'Flint Orchard')]
    else:
        beneficiary = {'inputs': ['g-f1', 'e-f1'], 'disposition': 'unresolved', 'rationale_evidence': ['q3', 'q4'],
                       'rationale': 'The ambiguous deed number does not distinguish the two settlements.'}
        expected = [flint_trustee, alder_trustee]
    assert project_reconciliation(packet, _response(*retained, beneficiary)).relationships == expected


def test_r001_late_trigger_is_a_removal_with_its_documentary_basis_retained():
    deed = Source(id='deed', title='Deed', text='Rhea Alder is added only on a transition by 12 September.')
    event = Source(id='trigger', title='Register', text='The transition occurred on 15 September.')
    confirmation = Source(id='confirm', title='Confirmation', text='18 September: confirming the prior transition.')
    proposal = _candidate(deed, 'Rhea Alder', 'beneficiary_of', 'Tern Lantern Trust')
    evidence = _condition('Rhea Alder', 'beneficiary_of', 'Tern Lantern Trust', event,
                          'The transition occurred after the operative deadline.')
    packet = build_reconciliation_packet([deed, event, confirmation], _fixture([proposal], [proposal],
                                                                                  evidence_findings=[evidence]))
    response = _response({'inputs': ['g-c1', 'e-c1', 'e-f1'], 'disposition': 'remove',
                          'rationale_evidence': ['q1', 'q2'], 'context_sources': [confirmation.id],
                          'rationale': 'The operative transition was on 15 September, after the cutoff.'})

    assert packet.evidence[1].occurrences[0].input_reference == 'e-f1'
    assert packet.evidence[1].occurrences[0].quotation_index == 0
    assert project_reconciliation(packet, response).relationships == []


def test_finding_only_claim_cannot_be_corrected_twice():
    statement = Source(id='statement', title='Statement', text='Tobin is Orla’s parent.')
    finding = _condition('Orla', 'parent_of', 'Niall', statement, 'The named parent is Tobin.')
    packet = build_reconciliation_packet([statement], _fixture([], [], graph_findings=[finding]))
    common = {'inputs': ['g-f1'], 'disposition': 'correct', 'attachments': ['q1'],
              'rationale': 'Interpreted the statement.'}
    with pytest.raises(ValueError, match='overlapping'):
        project_reconciliation(packet, _response(
            {**common, 'relationship': _relationship('Tobin', 'parent_of', 'Orla')},
            {**common, 'relationship': _relationship('Niall', 'parent_of', 'Orla')},
        ))


def test_unrelated_correction_cannot_introduce_an_unraised_edge():
    statement = Source(id='statement', title='Statement', text='Alice is Beth’s parent.')
    packet = build_reconciliation_packet([statement], _fixture([
        _candidate(statement, 'Beth', 'parent_of', 'Alice'),
    ], []))
    with pytest.raises(ValueError, match='worker-raised endpoint'):
        project_reconciliation(packet, _response(
            {'inputs': ['g-c1'], 'disposition': 'correct', 'attachments': ['q1'],
             'relationship': _relationship('Diana', 'parent_of', 'Carol'),
             'rationale': 'The statement supports the change.'},
        ))


def test_two_reciprocal_directed_decisions_cannot_both_publish():
    statement = Source(id='statement', title='Statement', text='Alice is Beth’s parent.')
    packet = build_reconciliation_packet([statement], _fixture([
        _candidate(statement, 'Beth', 'parent_of', 'Alice'),
    ], [_candidate(statement, 'Alice', 'parent_of', 'Beth')]))
    with pytest.raises(ValueError, match='opposite directions'):
        project_reconciliation(packet, _response(
            {'inputs': ['g-c1'], 'disposition': 'retain', 'attachments': ['q1'],
             'relationship': _relationship('Beth', 'parent_of', 'Alice'), 'rationale': 'First direction.'},
            {'inputs': ['e-c1'], 'disposition': 'retain', 'attachments': ['q1'],
             'relationship': _relationship('Alice', 'parent_of', 'Beth'), 'rationale': 'Second direction.'},
        ))
