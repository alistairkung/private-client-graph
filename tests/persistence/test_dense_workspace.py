"""Durable approval of all 65 Google Drive Sources through the public application."""
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import MockTransport, Response

from google_boundary import make_google_boundary, sign_in
from workspace_pilot_fixture import CALLBACK, begin, install_google, post
from test_dense_jobs import FixtureEncoder, fixture_provider
from private_client_graph.api.app import create_app
from private_client_graph.application.dense_intake import DensePilot
from private_client_graph.application.discovery.dense_folder import DenseDocument, DenseFolder


@pytest.fixture
def workspace(database, monkeypatch):
    media = (Path(__file__).parents[1] / 'fixtures/synthetic-proposal.pdf').read_bytes()
    quote = 'Alice Example is the parent of Ben Example.'
    folder = 'u8-folder'
    files = [{'id': f'drive-{index}', 'name': f'Document {index}', 'mimeType': 'application/pdf',
              'parents': [folder], 'trashed': False, 'shared': False, 'version': '1',
              'headRevisionId': f'revision-{index}', 'sha256Checksum': sha256(media).hexdigest()} for index in range(65)]
    docs = [{'drive_id': row['id'], 'source_id': f'original-{index}', 'title': row['name'],
             'content_revision': row['headRevisionId'], 'pdf_sha256': sha256(media).hexdigest(),
             'extracted_sha256': sha256(quote.encode()).hexdigest()} for index, row in enumerate(files)]
    settings = {
        'ENABLED': 'true', 'CLIENT_ID': 'pilot.apps.googleusercontent.com', 'CLIENT_SECRET': 'pilot-secret',
        'SUBJECT': 'synthetic-sub', 'MAILBOX': 'pilot@example.test', 'FOLDER': folder, 'LABEL': 'pilot-label',
        'FOLDER_NAME': 'Synthetic U8', 'LABEL_NAME': 'Pilot', 'MESSAGE_IDS': 'fixture-email',
        'FILE_IDS': ','.join(row['id'] for row in files),
    }
    for key, value in settings.items():
        monkeypatch.setenv('PCG_WORKSPACE_' + key, value)
    calls = []
    control = {'listed': files, 'denied': False, 'requests': 0, 'changed_media': False, 'after_reconciliation': None}

    def provider(request, **kwargs):
        calls.append(request.stage)
        response = fixture_provider(request, **kwargs)
        if request.stage == 'reconciliation' and control['after_reconciliation'] is not None:
            control['after_reconciliation']()
        return response

    def app_factory():
        app = create_app(dense_pilot=DensePilot(lambda: {'test-subject'}, provider, FixtureEncoder),
                         dense_workspace=DenseFolder(tuple(DenseDocument.model_validate(doc) for doc in docs)))
        make_google_boundary().install(app)
        install_google(app)
        return app

    app = app_factory()
    by_id = {row['id']: row for row in files}

    def respond(request):
        control['requests'] += 1
        if control['denied']:
            return Response(401)
        path = request.url.path
        assert '/drive/' in path
        if path.endswith('/files'):
            assert 'in parents' in request.url.params['q'] and 'fullText' not in request.url.params['q']
            if 'pageToken' not in request.url.params:
                return Response(200, json={'files': control['listed'][40:], 'nextPageToken': 'next'})
            return Response(200, json={'files': control['listed'][:40]})
        row = by_id[path.rsplit('/', 1)[1]]
        if request.url.params.get('alt') == 'media':
            return Response(200, content=media + (b'\n' if control['changed_media'] else b''))
        return Response(200, json=row)

    app.state.workspace_pilot.transport = MockTransport(respond)
    client = TestClient(app, base_url='https://testserver', follow_redirects=False)
    assert sign_in(client).status_code == 303
    client.get(CALLBACK, params=begin(client))
    return client, app, app_factory, docs, control, calls


def discover(client):
    return post(client, 'start', {'terms': '', 'label': 'pilot-label', 'folder': 'u8-folder'})


def review(client, docs):
    result = discover(client)
    assert result.status_code == 200
    journey = result.json()
    assert [row['id'] for row in journey['view']['files']] == [row['drive_id'] for row in docs]
    selection = {'session': journey['session'], 'candidates': [
        {'kind': 'pdf', 'id': row['drive_id']} for row in docs]}
    response = post(client, 'preview', selection)
    while 'continuation' in response.json():
        response = post(client, 'preview-next', {
            'session': journey['session'], 'continuation': response.json()['continuation']})
    assert response.status_code == 200
    preview = response.json()
    assert [source['id'] for source in preview['sources']] == [row['source_id'] for row in docs]
    return {'session': journey['session'], 'preview': preview['token'], 'publish_synthetic': True,
            'metadata': {'external_reference': str(uuid4()), 'matter_title': 'U8 qualification'}}


def test_approved_workspace_snapshot_replays_and_publishes_exact_evidence(workspace):
    client, app, _, docs, control, calls = workspace
    approval = review(client, docs)
    assert client.get('/api/matter-proposals').json() == []
    queued = post(client, 'dense-import', approval)
    assert queued.status_code == 202
    job = queued.json()
    assert job['status'] == 'queued' and calls == []
    control['listed'][0]['version'] = '99'  # Metadata indexing does not replace a binary Source.
    count = control['requests']
    assert post(client, 'dense-import', approval).json() == job
    assert control['requests'] == count
    assert post(client, 'dense-import', approval | {
        'metadata': approval['metadata'] | {'matter_title': 'Changed'}}).status_code == 409
    assert app.state.dense_pilot.run_next()
    status = client.get(queued.headers['Location']).json()
    assert status['status'] == 'succeeded'
    proposal = client.get('/api/matter-proposals/' + status['proposal_id']).json()
    assert [source['id'] for source in proposal['state']['sources']] == [row['source_id'] for row in docs]
    assert proposal['state']['evidence'][0]['source_id'] == 'original-0'
    assert set(calls) == {'graph_worker', 'evidence_worker', 'reconciliation'}


@pytest.mark.parametrize('change', ['disconnect', 'restart', 'remote-revoked', 'version-changed'])
def test_queued_approval_fails_closed_before_provider_reservation(workspace, change):
    client, app, restart, docs, control, calls = workspace
    queued = post(client, 'dense-import', review(client, docs))
    assert queued.status_code == 202
    runner = app
    if change == 'disconnect':
        post(client, 'disconnect')
    elif change == 'restart':
        runner = restart()
    elif change == 'remote-revoked':
        control['denied'] = True
    else:
        control['listed'][0]['headRevisionId'] = 'changed-content-revision'
    assert runner.state.dense_pilot.run_next()
    status = client.get(queued.headers['Location']).json()
    assert status['status'] == 'failed' and status['stage'] == 'preflight'
    assert status['failure'].startswith('workspace_')
    assert client.get('/api/matter-proposals').json() == [] and calls == []


def test_incomplete_folder_cannot_be_previewed(workspace):
    client, _, _, _, control, calls = workspace
    control['listed'] = control['listed'][:-1]
    response = discover(client)
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'workspace_collection_mismatch'
    assert calls == []


def test_changed_pdf_bytes_after_preview_never_enqueue(workspace):
    client, _, _, docs, control, calls = workspace
    approval = review(client, docs)
    control['changed_media'] = True
    response = post(client, 'dense-import', approval)
    assert response.status_code == 409
    assert response.json()['error']['source_number'] == 1
    assert client.get('/api/matter-proposals').json() == [] and calls == []


def test_disconnect_after_substituted_reconciliation_fences_publication(workspace):
    client, app, _, docs, control, calls = workspace
    queued = post(client, 'dense-import', review(client, docs))
    assert queued.status_code == 202
    control['after_reconciliation'] = lambda: post(client, 'disconnect')
    assert app.state.dense_pilot.run_next()
    status = client.get(queued.headers['Location']).json()
    assert status['status'] == 'failed' and status['stage'] == 'publication'
    assert status['failure'] == 'workspace_approval_unavailable'
    assert client.get('/api/matter-proposals').json() == []
    assert 'reconciliation' in calls
