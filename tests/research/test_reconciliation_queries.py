from private_client_graph.extraction.parallel_discovery import DocumentaryFinding, FindingQuotation, WorkerOutput
from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
from private_client_graph.models import SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.research.retrieval import lexical_tokens


def test_query_plan_includes_finding_only_keys_and_merges_identical_searches():
    from private_client_graph.research.reconciliation_queries import reconciliation_queries

    quote = 'Appointment subject to delivery of Deed TR‑42.'
    sources = [Source(id='deed', title='Instrument', text=quote)]
    candidate = SourcedRelationshipCandidate(source_name='Anne', target_name='Elm',
        relationship_type='trustee_of', source_id='deed', supporting_text=quote)
    finding = DocumentaryFinding(source_name='Anne', target_name='Elm', relationship_type='beneficiary_of',
        kind='condition', explanation='worker hypothesis',
        quotations=[FindingQuotation(source_id='deed', supporting_text=quote)] * 2)
    packet = build_reconciliation_packet(sources, {
        'graph_worker': WorkerOutput(relationships=[candidate], findings=[]),
        'evidence_worker': WorkerOutput(relationships=[], findings=[finding]),
    })
    queries = reconciliation_queries(packet.workers, packet.evidence, lexical_tokens)

    documentary, endpoint = queries
    assert endpoint.terms == ('anne', 'elm')
    assert {origin.relationship[1] for origin in endpoint.origins} == {'trustee_of', 'beneficiary_of'}
    assert {origin.worker_reference for origin in endpoint.origins} == {'g-c1', 'e-f1'}
    assert documentary.terms == ('42', 'anne', 'appointment', 'deed', 'delivery', 'elm', 'of', 'subject', 'to', 'tr')
    origin, = documentary.origins
    assert (origin.worker, origin.finding_kind, origin.quotations, origin.source_ids) == (
        'evidence_worker', 'condition', ('q1',), ('deed',))
