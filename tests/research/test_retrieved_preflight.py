from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput
from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
from private_client_graph.models import SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.research.digests import value_digest
from private_client_graph.research.provider import ModelSettings
from private_client_graph.research.retained_inputs import RetainedDiscoveryCondition


def test_treatment_receipt_commits_exact_wire_and_preserves_the_evidence_inventory():
    from private_client_graph.research.retrieval_run import derive_treatment_condition, trusted_retrieval_binding

    sources = [Source(id='brief', title='Appointment', text='Anne trustee of Elm.'),
               Source(id='irrelevant', title='Administrative', text='Zebra ' * 100)]
    candidate = SourcedRelationshipCandidate(source_name='Anne', target_name='Elm',
        relationship_type='trustee_of', source_id='brief', supporting_text='Anne trustee of Elm.')
    packet = build_reconciliation_packet(sources, {role: WorkerOutput(relationships=[candidate], findings=[])
                                                  for role in WORKER_ROLES})
    lineage = RetainedDiscoveryCondition(source_digest='source-commitment',
        packet_digest=value_digest(packet.model_dump(mode='json')), receipt_digests={})
    binding = trusted_retrieval_binding()
    derived = derive_treatment_condition('run', 'condition', lineage, packet, ModelSettings(), binding)
    receipt, prepared = derived.receipt, derived.prepared
    assert prepared is not None

    assert receipt.disposition == 'selected'
    assert [(span.source_id, span.start, span.end) for span in receipt.intervals] == [('brief', 0, 20)]
    assert prepared.request.retrieved_reconciliation.evidence == packet.evidence
    assert prepared.request.retrieved_reconciliation.workers == packet.workers
    assert receipt == derive_treatment_condition('run', 'condition', lineage, packet, ModelSettings(), binding).receipt


def test_retrieval_diagnostics_count_exact_coverage_by_source_and_resolve_repeated_occurrences():
    from private_client_graph.research.retrieval_diagnostics import covered_members, quotation_locations
    from private_client_graph.research.source_passages import SourceInterval

    sources = [Source(id='deed', title='Deed', text='Éloïse · Éloïse'),
               Source(id='notice', title='Notice', text='Éloïse')]
    intervals = (SourceInterval('deed', 9, 15), SourceInterval('notice', 0, 3))

    assert quotation_locations(sources[0], 'Éloïse') == (SourceInterval('deed', 0, 6), intervals[0])
    assert covered_members(sources, intervals, {('deed', 'Éloïse'), ('notice', 'Éloïse')}) == {('deed', 'Éloïse')}


def test_treatment_freeze_keeps_empty_context_and_refuses_oversized_worker_material():
    from private_client_graph.extraction.parallel_discovery import DocumentaryFinding, FindingQuotation
    from private_client_graph.research.retrieval_run import derive_treatment_condition, trusted_retrieval_binding

    sources = [Source(id='notice', title='Notice', text='Office hours.')]
    binding = trusted_retrieval_binding()
    empty = WorkerOutput(relationships=[], findings=[])
    oversized = WorkerOutput(relationships=[], findings=[DocumentaryFinding(source_name='Anne', target_name='Elm',
        relationship_type='trustee_of', kind='condition', explanation='p' * 1_000_000,
        quotations=[FindingQuotation(source_id='notice', supporting_text='Office hours.')])])

    def derive(worker):
        packet = build_reconciliation_packet(sources, {'graph_worker': empty, 'evidence_worker': worker})
        lineage = RetainedDiscoveryCondition(source_digest='fixture', receipt_digests={},
            packet_digest=value_digest(packet.model_dump(mode='json')))
        return derive_treatment_condition('run', 'condition', lineage, packet, ModelSettings(), binding)

    worker_only = derive(empty)
    assert worker_only.receipt.disposition == 'no_queries'
    assert worker_only.prepared.request.retrieved_reconciliation.documentary_context.sources == ()
    rejected = derive(oversized)
    assert rejected.prepared is None and rejected.receipt.disposition == 'request_envelope_overflow'
    assert not rejected.receipt.admits_attempt


def test_same_version_receipt_cannot_admit_an_output_compatible_runtime_substitution():
    import pytest

    from private_client_graph.research.retrieval_contracts import FrozenRetrievalPlan, RetrievalCondition
    from private_client_graph.research.retrieval_run import (
        derive_treatment_condition, trusted_retrieval_binding, verify_treatment_condition,
    )

    sources = [Source(id='notice', title='Notice', text='Office hours.')]
    empty = WorkerOutput(relationships=[], findings=[])
    packet = build_reconciliation_packet(sources, {role: empty for role in WORKER_ROLES})
    lineage = RetainedDiscoveryCondition(source_digest='fixture', receipt_digests={},
        packet_digest=value_digest(packet.model_dump(mode='json')))
    substitute = trusted_retrieval_binding().model_copy(update={'code_sha256': '0' * 64})
    derived = derive_treatment_condition('run', 'condition', lineage, packet, ModelSettings(), substitute)
    frozen = FrozenRetrievalPlan(binding=substitute, conditions={'condition': RetrievalCondition(
        receipt=derived.receipt, receipt_sha256=derived.receipt.digest)})

    with pytest.raises(ValueError, match='implementation or runtime'):
        verify_treatment_condition(frozen, 'run', 'condition', lineage, packet, ModelSettings())
