import json

from private_client_graph.research.semantic_evidence.judging import JudgePacket, CandidatePair, Quotation
from private_client_graph.research.semantic_evidence.source_context import QuotationOccurrence, SourceContextSpan


def test_compact_wire_preserves_verified_occurrence_boundaries_and_source_identity():
    from private_client_graph.research.semantic_evidence.packet_wire import compact_packet_json

    first = SourceContextSpan(id='Q1.1.before', start=6, text='前abc')
    clause = SourceContextSpan(id='Q1.1.clause', start=7, text='abcdef', clause='clause 4')
    other = SourceContextSpan(id='Q2.1.before', start=6, text='前abc')
    packet = JudgePacket(
        relationship=('Parent', 'parent_of', 'Child'),
        members=(Quotation(id='M1', source='A', text='Original'),),
        quotations=(Quotation(id='Q1', source='A', text='Same'), Quotation(id='Q2', source='B', text='Same')),
        pairs=(CandidatePair(member_id='M1', quotation_id='Q1'),), exact_context_pairs=(),
        occurrences={
            'Q1': (QuotationOccurrence(id='Q1.1', start=10, spans=(first, clause)),),
            'Q2': (QuotationOccurrence(id='Q2.1', start=10, spans=(other,)),),
        },
    )

    compact = json.loads(compact_packet_json(packet))
    assert compact['context'] == [['A', 6, '前abcdef'], ['B', 6, '前abc']]
    assert compact['occurrences'] == {
        'Q1': [['Q1.1', 10, [['Q1.1.before', 0, 0, 4], ['Q1.1.clause', 0, 1, 6, 'clause 4']]]],
        'Q2': [['Q2.1', 10, [['Q2.1.before', 1, 0, 4]]]],
    }
    assert compact['quotations'] == [['Q1', 'A', 'Same'], ['Q2', 'B', 'Same']]
    assert compact['pairs'] == [['M1', 'Q1']]
    assert len(compact_packet_json(packet).encode()) < len(packet.model_dump_json().encode())
