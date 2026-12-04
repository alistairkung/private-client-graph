from dataclasses import replace
import json
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest

from private_client_graph.api.app import create_app
from private_client_graph.api.auth import CSRF_COOKIE
from private_client_graph.application.dense_intake import DensePilot
from private_client_graph.research.dense_encoder import EncodedRows
from private_client_graph.research.provider import ModelResponse, request_messages

PDF = Path(__file__).parents[1] / 'fixtures' / 'synthetic-proposal.pdf'
QUOTE = 'Alice Example is the parent of Ben Example.'
PATH = '/api/matter-proposals/dense-jobs'
EDGE = {'source_name': 'Alice Example', 'relationship_type': 'parent_of', 'target_name': 'Ben Example'}


class FixtureEncoder:
    def token_lengths(self, texts):
        return tuple(len(text.split()) for text in texts)

    def encode(self, texts):
        return EncodedRows(np.ones((len(texts), 384), dtype=np.float32), 0, 0)


def fixture_provider(request, *, max_output_tokens):
    assert max_output_tokens == 8192
    if request.stage != 'reconciliation':
        assert request.sources[0].text.strip() == QUOTE
        return ModelResponse(payload={'relationships': [
            {**EDGE, 'source_id': request.sources[0].id, 'supporting_text': QUOTE},
        ] if request.stage == 'graph_worker' else [], 'findings': []})
    assert request.retrieved_reconciliation is not None
    return ModelResponse(payload={'relationships': [
        {'relationship': EDGE, 'anchor': 'g-c1', 'evidence_refs': ['q1'], 'rationale': 'Fictional test record.'},
    ]})


@pytest.fixture
def dense(database, authenticated_client):
    pilot = DensePilot(subjects=lambda: {'test-subject'}, provider=fixture_provider,
                       encoder=FixtureEncoder)
    client = authenticated_client(create_app(dense_pilot=pilot))
    return client, pilot


def submit(client, *, key=None, reference='Dense-synthetic', confirmed='true'):
    return client.post(PATH, data={
        'external_reference': reference, 'matter_title': 'Fictional family',
        'sources': json.dumps([{'id': 'source_001', 'title': 'Fictional note'}]),
        'synthetic_confirmation': confirmed,
    }, files={'pdfs': ('sample.pdf', PDF.read_bytes(), 'application/pdf')},
        headers={'origin': 'https://testserver', 'x-csrftoken': client.cookies[CSRF_COOKIE],
                 'idempotency-key': str(key or uuid4())})


def test_durable_bundle_job_publishes_existing_reviewable_proposal(dense):
    client, pilot = dense
    queued = submit(client)
    assert queued.status_code == 202, queued.text
    assert queued.json()['status'] == 'queued'
    assert client.get('/api/matter-proposals').json() == []
    assert pilot.run_next() is True
    completed = client.get(queued.headers['location']).json()
    assert completed['status'] == 'succeeded'
    proposal = client.get(f"/api/matter-proposals/{completed['proposal_id']}").json()
    assert len(proposal['proposed_graph']['relationships']) == 1
    assert proposal['state']['evidence'][0]['supporting_text'] == QUOTE
    assert proposal['state']['evidence'][0]['source_id'] == 'source_001'
    assert client.get('/api/matters').json() == []


def test_reference_idempotency_and_queued_cancellation(dense):
    client, pilot = dense
    request_id = uuid4()
    first = submit(client, key=request_id)
    assert submit(client, key=request_id).json()['id'] == first.json()['id']
    assert submit(client, key=request_id, reference='Different').json()['error']['code'] == 'dense_request_changed'
    assert submit(client, reference='Another').json()['error']['code'] == 'dense_job_pending'

    status = client.delete(first.headers['location'], headers={
        'origin': 'https://testserver', 'x-csrftoken': client.cookies[CSRF_COOKIE],
    })
    assert status.json()['status'] == 'cancelled'
    assert pilot.run_next() is False
    assert client.get('/api/matter-proposals').json() == []
    assert submit(client).status_code == 202


def test_job_reads_are_private_and_pdf_bundles_require_synthetic_confirmation(dense):
    from fastapi.testclient import TestClient

    client, pilot = dense
    declined = submit(client, confirmed='false')
    assert declined.status_code == 422
    assert declined.json()['error']['code'] == 'synthetic_confirmation_required'
    queued = submit(client)
    anon = TestClient(create_app(dense_pilot=pilot), base_url='https://testserver')
    assert anon.get(queued.headers['location']).status_code == 401


def documentary_finding(*quotations):
    return {**EDGE, 'kind': 'complementary_support', 'quotations': list(quotations),
            'explanation': 'Fictional documentary finding.'}


@pytest.mark.parametrize(('affected_worker', 'quotation'), [
    ('graph_worker', {'source_id': 'source_001', 'supporting_text': 'Alice Example Ben Example.'}),
    ('evidence_worker', {'source_id': 'soucre_001', 'supporting_text': QUOTE}),
], ids=['noncontiguous-quotation', 'unknown-source-id'])
def test_dense_discovery_rejects_invalid_documentary_finding_quotations(dense, affected_worker, quotation):
    client, pilot = dense
    system_prompts = {}

    def substitute(request, *, max_output_tokens):
        system_prompts[request.stage] = request_messages(request)[0][1]
        response = fixture_provider(request, max_output_tokens=max_output_tokens)
        if request.stage == affected_worker:
            response.payload['findings'].append(documentary_finding(quotation))
        return response

    queued = submit(client)
    assert replace(pilot, provider=substitute).run_next() is True
    result = client.get(queued.headers['location']).json()
    assert (result['stage'], result['status'], result['failure']) == ('discovery', 'failed', 'invalid_worker_evidence')
    assert result['proposal_id'] is None
    assert client.get('/api/matter-proposals').json() == []
    assert set(system_prompts) == {'graph_worker', 'evidence_worker'}
    for prompt in system_prompts.values():
        assert 'one contiguous span' in prompt
        assert 'copy source_id from the id of that same Source object' in prompt


def test_dense_discovery_publishes_separate_verbatim_quotations_with_exact_attribution(dense):
    client, pilot = dense
    attributed_quotes = {('source_001', text) for text in (QUOTE, 'Alice Example', 'Ben Example.')}

    def substitute(request, *, max_output_tokens):
        response = fixture_provider(request, max_output_tokens=max_output_tokens)
        if request.stage == 'graph_worker':
            response.payload['findings'].append(documentary_finding(
                {'source_id': 'source_001', 'supporting_text': 'Alice Example'},
                {'source_id': 'source_001', 'supporting_text': 'Ben Example.'},
            ))
        elif request.stage == 'evidence_worker':
            response.payload['findings'].append(documentary_finding(
                {'source_id': 'source_001', 'supporting_text': QUOTE},
            ))
        else:
            verified = request.retrieved_reconciliation.evidence
            assert {(quote.source_id, quote.supporting_text) for quote in verified} == attributed_quotes
            response.payload['relationships'][0]['evidence_refs'] = [quote.reference for quote in verified]
        return response

    queued = submit(client)
    assert replace(pilot, provider=substitute).run_next() is True
    result = client.get(queued.headers['location']).json()
    assert result['status'] == 'succeeded'
    proposal = client.get(f"/api/matter-proposals/{result['proposal_id']}").json()
    evidence = proposal['state']['evidence']
    assert {(item['source_id'], item['supporting_text']) for item in evidence} == attributed_quotes


@pytest.mark.parametrize(('outcome', 'status', 'failure'), [
    ('unraised_endpoint', 'failed', 'unraised_endpoint'),
    ('unresolved_conflict', 'failed', 'unresolved_conflict'),
    ('timeout', 'uncertain', 'provider_outcome_unknown'),
])
def test_failed_reconciliation_is_terminal_and_publishes_nothing(dense, outcome, status, failure):
    client, pilot = dense
    seen = []

    def substitute(request, *, max_output_tokens):
        seen.append(request.stage)
        response = fixture_provider(request, max_output_tokens=max_output_tokens)
        if request.stage == 'reconciliation':
            if outcome == 'timeout':
                raise TimeoutError('Private detail must not be retained')
            if outcome == 'unraised_endpoint':
                response.payload['relationships'][0]['relationship'] = {
                    **EDGE, 'source_name': 'Unknown Parent', 'target_name': 'Unknown Child',
                }
            else:
                response.payload['unresolved'] = [
                    {'anchor_refs': ['g-c1'], 'evidence_refs': ['q1'], 'rationale': 'Fictional dispute.'},
                ]
        return response

    queued = submit(client)
    worker = replace(pilot, provider=substitute)
    assert worker.run_next() is True
    assert worker.run_next() is False
    assert len(seen) == 3
    result = client.get(queued.headers['location']).json()
    assert (result['stage'], result['status'], result['failure']) == ('reconciliation', status, failure)
    assert result['proposal_id'] is None
    assert client.get('/api/matter-proposals').json() == []


def test_worker_restart_preserves_uncertain_reservation_and_can_run_the_next_job(dense):
    from private_client_graph.persistence import dense_jobs

    client, pilot = dense
    first = submit(client)
    abandoned = dense_jobs.claim()
    assert str(abandoned.id) == first.json()['id']
    assert dense_jobs.reserve(abandoned.id, 'graph_worker', 'digest')
    assert not dense_jobs.reserve(abandoned.id, 'graph_worker', 'digest')

    with dense_jobs.supervise_worker() as acquired:
        assert acquired
        assert pilot.run_next() is False
        result = client.get(first.headers['location']).json()
        assert result['status'] == 'uncertain'
        assert result['failure'] == 'provider_outcome_unknown'
        second = submit(client)
        assert pilot.run_next() is True

    assert client.get(second.headers['location']).json()['status'] == 'succeeded'
    assert len(client.get('/api/matter-proposals').json()) == 1


def test_running_job_fences_publication_after_cancellation(dense):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace
    from threading import Event
    from time import monotonic, sleep

    client, pilot = dense
    entered = Event()
    released = Event()

    def substitute(request, *, max_output_tokens):
        if request.stage == 'reconciliation':
            if not entered.is_set():
                entered.set()
                assert released.wait(8)
        return fixture_provider(request, max_output_tokens=max_output_tokens)

    queued = submit(client)
    worker = replace(pilot, provider=substitute)
    with ThreadPoolExecutor(max_workers=1) as executor:
        operation = executor.submit(worker.run_next)
        try:
            assert entered.wait(8)
            assert pilot.run_next() is False
            cancelled = client.delete(queued.headers['location'], headers={
                'origin': 'https://testserver', 'x-csrftoken': client.cookies[CSRF_COOKIE],
            })
            assert cancelled.json()['cancel_requested']
            assert operation.result(timeout=3) is True
            following = submit(client, reference='After cancellation')
            assert following.status_code == 202
            assert worker.run_next() is False
            assert client.get(following.headers['location']).json()['status'] == 'queued'
        finally:
            released.set()

    result = client.get(queued.headers['location']).json()
    assert result['status'] in {'cancelled', 'uncertain'}
    assert result['proposal_id'] is None
    assert client.get('/api/matter-proposals').json() == []
    deadline = monotonic() + 5
    while not worker.run_next():
        assert monotonic() < deadline
        sleep(0.05)
    assert client.get(following.headers['location']).json()['status'] == 'succeeded'


def test_queue_admission_limits_waiting_jobs_and_hides_other_practitioners_jobs(
    dense, monkeypatch,
):
    from dataclasses import replace

    from fastapi.testclient import TestClient
    from google_boundary import sign_in
    from local_development.google import GoogleBoundary

    _, pilot = dense
    names = ('operator-a', 'operator-b', 'operator-c')
    monkeypatch.setenv('PCG_GOOGLE_SUB_ALLOWLIST', ','.join(names))
    pilot = replace(pilot, subjects=lambda: set(names))
    practitioners = []
    for name in names:
        app = create_app(dense_pilot=pilot)
        GoogleBoundary(subject=name, client_id='test-client.apps.googleusercontent.com').install(app)
        client = TestClient(app, base_url='https://testserver')
        assert sign_in(client).status_code == 303
        practitioners.append(client)

    first = submit(practitioners[0])
    assert first.status_code == 202
    assert practitioners[1].get(first.headers['location']).status_code == 404
    assert submit(practitioners[1], reference='Dense second').status_code == 202
    rejected = submit(practitioners[2], reference='Dense third')
    assert rejected.status_code == 429
    assert rejected.json()['error']['code'] == 'dense_queue_full'
    assert pilot.run_next() is True
    assert submit(practitioners[2], reference='Dense third').status_code == 202
