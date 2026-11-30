import pytest

from private_client_graph.extraction.final_supported_relationships import (
    FinalSupportedResponse, build_final_supported_graph,
)
from private_client_graph.extraction.parallel_discovery import WorkerOutput
from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
from private_client_graph.models.source import Source
from private_client_graph.models.sourced_extraction import SourcedRelationshipCandidate


def candidate(first, second, *, kind='parent_of', source='note', quote='Orla is Tobin’s child.'):
    return SourcedRelationshipCandidate(source_name=first, target_name=second,
        relationship_type=kind, source_id=source, supporting_text=quote)


def packet():
    source = Source(id='note', title='Signed note', text='Orla is Tobin’s child. Orla is Leona’s parent.')
    return build_reconciliation_packet([source], {
        'graph_worker': WorkerOutput(relationships=[candidate('Orla', 'Orla'),
            candidate('Orla', 'Leona', quote='Orla is Leona’s parent.')], findings=[]),
        'evidence_worker': WorkerOutput(relationships=[candidate('Orla', 'Niall')], findings=[]),
    })


def row(first, second, *, anchor='g-c1', refs=('q1',), kind='parent_of'):
    return {'relationship': {'source_name': first, 'target_name': second, 'relationship_type': kind},
        'anchor': anchor, 'evidence_refs': list(refs), 'rationale': 'The signed statement identifies the relationship.'}


def build(*entries, unresolved=()):
    return build_final_supported_graph(packet(),
        FinalSupportedResponse.model_validate({'relationships': entries, 'unresolved': unresolved}))


def test_corrected_edge_and_omitted_candidates_do_not_need_model_dispositions():
    result = build(row('Tobin', 'Orla'), row('Orla', 'Leona', anchor='g-c2', refs=('q2',)))

    names = {entity.id: entity.name for entity in result.state.entities}
    assert {(names[edge.source], edge.type, names[edge.target]) for edge in result.state.relationships} == {
        ('Tobin', 'parent_of', 'Orla'), ('Orla', 'parent_of', 'Leona'),
    }
    assert result.retained == (('Orla', 'parent_of', 'Leona'),)
    assert result.omitted == (('Orla', 'parent_of', 'Niall'),)
    assert [(item.anchor, item.original, item.final) for item in result.corrections] == [
        ('g-c1', ('Orla', 'parent_of', 'Orla'), ('Tobin', 'parent_of', 'Orla')),
    ]
    assert {(quote.source_id, quote.supporting_text) for quote in result.state.evidence} == {
        ('note', 'Orla is Tobin’s child.'), ('note', 'Orla is Leona’s parent.'),
    }


@pytest.mark.parametrize(('entries', 'match'), [
    ([row('Tobin', 'Orla', anchor='missing')], 'Unknown worker anchor'),
    ([row('Tobin', 'Orla', refs=('invented',))], 'Unknown verified quotation'),
    ([row('Tobin', 'Orla', refs=('q1', 'q1'))], 'Duplicate verified quotation'),
    ([row('Else', 'Nobody')], 'requires a worker-raised endpoint'),
    ([row('Tobin', 'Orla'), row('Tobin', 'Orla')], 'Duplicate final relationship'),
    ([row('Orla', 'Orla')], 'self-relationship'),
    ([row('Tobin', 'Orla'), row('Orla', 'Leona', anchor='g-c2', refs=('q2',), kind='trustee_of'),
      row('Leona', 'Niall', anchor='e-c1')], 'Conflicting entity types'),
])
def test_invalid_references_relationships_or_canonical_construction_block_publication(entries, match):
    with pytest.raises(ValueError, match=match):
        build(*entries)


def test_unresolved_claim_blocks_the_dependent_relationship_only():
    issue = {'anchor_refs': ['g-c1'], 'evidence_refs': ['q1'], 'rationale': 'The identity is unresolved.'}
    result = build(row('Orla', 'Leona', anchor='g-c2', refs=('q2',)), unresolved=[issue])
    assert result.retained == (('Orla', 'parent_of', 'Leona'),)
    assert result.unresolved == (('Orla', 'parent_of', 'Orla'),)
    assert ('Orla', 'parent_of', 'Niall') in result.omitted


def test_a_correction_can_share_an_anchor_with_an_unresolved_original_claim():
    issue = {'anchor_refs': ['e-c1'], 'evidence_refs': ['q1'], 'rationale': 'The original parent claim remains in doubt.'}
    result = build(row('Tobin', 'Orla', anchor='e-c1'), unresolved=[issue])
    assert result.corrections[0].final == ('Tobin', 'parent_of', 'Orla')
    assert result.unresolved == (('Orla', 'parent_of', 'Niall'),)


def test_final_relationship_cannot_also_be_unresolved_through_a_different_anchor():
    issue = {'anchor_refs': ['e-c1'], 'evidence_refs': ['q1'], 'rationale': 'The original parent claim remains in doubt.'}
    with pytest.raises(ValueError, match='conflicts with an unresolved claim'):
        build(row('Orla', 'Niall', anchor='g-c1'), unresolved=[issue])


def test_symmetric_duplicates_use_existing_normalization():
    with pytest.raises(ValueError, match='Duplicate final relationship'):
        build(row('Tobin', 'Orla', kind='sibling_of'), row('Orla', 'Tobin', kind='sibling_of'))


def test_direction_uses_canonical_rules_without_a_global_opposite_edge_rule():
    result = build(row('Tobin', 'Orla'), row('Orla', 'Tobin'))
    names = {entity.id: entity.name for entity in result.state.entities}
    assert [(names[edge.source], names[edge.target]) for edge in result.state.relationships] == [
        ('Orla', 'Tobin'), ('Tobin', 'Orla'),
    ]


def test_packet_verification_blocks_reassigning_a_quote_to_a_different_source():
    original = packet()
    second = Source(id='different', title='Copy of the note', text=original.sources[0].text)
    forged = original.model_copy(update={'sources': [*original.sources, second], 'evidence': [
        original.evidence[0].model_copy(update={'source_id': second.id}), *original.evidence[1:],
    ]})
    with pytest.raises(ValueError, match='differs from its verified worker quotations'):
        build_final_supported_graph(forged, FinalSupportedResponse.model_validate(
            {'relationships': [row('Tobin', 'Orla')]}))


def test_actual_response_schema_is_lean_and_rejects_unknown_fields():
    assert FinalSupportedResponse.model_validate({'relationships': []}).unresolved == []
    with pytest.raises(ValueError, match='Extra inputs'):
        FinalSupportedResponse.model_validate({'relationships': [], 'decisions': []})


def test_omitted_candidate_is_observable_without_an_inferred_documentary_rejection():
    result = build(row('Tobin', 'Orla'))
    assert result.omitted == (('Orla', 'parent_of', 'Leona'), ('Orla', 'parent_of', 'Niall'))
    assert result.unresolved == ()
