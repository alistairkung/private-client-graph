from uuid import uuid4

from private_client_graph.application.dense_intake_contracts import DenseSnapshot
from private_client_graph.application.proposal_contracts import MatterIntakeMetadata
from private_client_graph.models.source import Source
from private_client_graph.persistence import dense_jobs
from private_client_graph.persistence.matter_proposals import list_proposals
from test_dense_jobs import FixtureEncoder, QUOTE, fixture_provider
from private_client_graph.application.dense_intake import DensePilot


def test_completed_comparison_is_available_privately_with_no_proposal(database):
    pilot = DensePilot(lambda: {'comparison'}, fixture_provider, FixtureEncoder)
    source = Source(id='u8-test', title='Test source', text=QUOTE)
    job = dense_jobs.enqueue('comparison', uuid4(), DenseSnapshot(
        metadata=MatterIntakeMetadata(external_reference='u8-preflight', matter_title='Synthetic preflight'),
        sources=[source], comparison=True,
    ))
    assert pilot.run_next()
    assert list_proposals() == []
    assert dense_jobs.get(job.id, 'comparison').status == 'succeeded'
    assert dense_jobs.comparison_result(job.id, 'other') is None
    result = dense_jobs.comparison_result(job.id, 'comparison')
    assert result is not None and result.sources == [source]
    assert result.evidence[0].supporting_text == QUOTE


def test_comparison_capture_is_fenced_after_cancellation_and_restart(database):
    source = Source(id='u8-test', title='Test source', text=QUOTE)
    snapshot = DenseSnapshot(
        metadata=MatterIntakeMetadata(external_reference='u8-abandoned', matter_title='Synthetic preflight'),
        sources=[source], comparison=True,
    )
    runner = DensePilot(lambda: {'comparison'}, fixture_provider, FixtureEncoder)
    queued = dense_jobs.enqueue('comparison', uuid4(), snapshot)
    with dense_jobs.supervise_worker() as acquired:
        assert acquired
        assert dense_jobs.claim().id == queued.id
        assert dense_jobs.reserve(queued.id, 'graph_worker', 'test-digest')
        assert dense_jobs.cancel(queued.id, 'comparison').cancel_requested
    with dense_jobs.supervise_worker() as acquired:
        assert acquired
        assert not runner.run_next()
    recovered = dense_jobs.get(queued.id, 'comparison')
    assert recovered.status == 'uncertain' and recovered.proposal_id is None
    assert dense_jobs.comparison_result(queued.id, 'comparison') is None
    assert list_proposals() == []


def test_invalid_reconciliation_does_not_capture_private_result(database):
    from test_dense_jobs import EDGE

    def invalid(request, *, max_output_tokens):
        response = fixture_provider(request, max_output_tokens=max_output_tokens)
        if request.stage == 'reconciliation':
            response.payload['relationships'][0]['relationship'] = EDGE | {
                'source_name': 'Unraised endpoint', 'target_name': 'Unraised target',
            }
        return response

    pilot = DensePilot(lambda: {'comparison'}, invalid, FixtureEncoder)
    job = dense_jobs.enqueue('comparison', uuid4(), DenseSnapshot(
        metadata=MatterIntakeMetadata(external_reference='u8-invalid', matter_title='Synthetic preflight'),
        sources=[Source(id='u8-test', title='Test source', text=QUOTE)], comparison=True,
    ))
    assert pilot.run_next()
    status = dense_jobs.get(job.id, 'comparison')
    assert (status.status, status.stage, status.failure) == ('failed', 'reconciliation', 'unraised_endpoint')
    assert dense_jobs.comparison_result(job.id, 'comparison') is None
    assert list_proposals() == []
