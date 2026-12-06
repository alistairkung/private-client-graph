import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from private_client_graph.api.public_research import router
from private_client_graph.application import public_showcase
from private_client_graph.published import publication_digest


def test_showcase_serves_only_sealed_read_projections(tmp_path, monkeypatch):
    path = tmp_path / 'snapshot.json'
    monkeypatch.setattr(public_showcase, 'SHOWCASE', path)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    base = '/api/research-results/showcase'
    assert client.get(base).status_code == 503
    snapshot = {'schema_version': 1, 'workspace': {'id': public_showcase.SHOWCASE_EXPERIMENT, 'name': 'Showcase'}, 'runs': [],
                'programme': [{'name': 'Parallel Discovery', 'state': 'pending'}],
                'evaluations': {'approved': {'state': 'complete'}},
                'graph_comparisons': {}, 'evidence_comparisons': {}}
    path.write_text(json.dumps({**snapshot, 'integrity': publication_digest(snapshot)}))
    published = client.get(base)
    assert published.json()['programme'][0]['state'] == 'pending'
    assert published.headers['cache-control'] == 'no-cache'
    assert client.get(base + '/evaluations/approved').json() == {'state': 'complete'}
    assert client.get(base + '/evaluations/private').status_code == 404
    assert client.post(base, json={}).status_code == 405
    assert client.get('/api/research/v2/experiments').status_code == 404
    path.write_text(json.dumps({**snapshot, 'integrity': 'bad'}))
    assert client.get(base).status_code == 503
    snapshot['workspace']['id'] = 'another-experiment'
    path.write_text(json.dumps({**snapshot, 'integrity': publication_digest(snapshot)}))
    assert client.get(base).status_code == 503
