import json
from pathlib import Path

import httpx
import pytest

from local_development.workspace_pilot.u8_comparison_fixtures import replay_wire
from local_development.workspace_pilot.u8_comparison_provider import ComparisonProvider, ComparisonRefused
from local_development.workspace_pilot.u8_comparison_run import dispatch
from private_client_graph.models.source import Source
from private_client_graph.research.live_accounting import authorize_external_invocation, initialize_task, task_state
from private_client_graph.research.provider import ModelRequest, ModelResponse, ModelSettings


@pytest.fixture
def authority(tmp_path):
    task = initialize_task(tmp_path, 'U8 provider-free test')
    grant = authorize_external_invocation(tmp_path, purpose='u8-comparison-substituted test',
                                         task_cap=4, invocation_cap=4, approval_reference='fixture')
    return Path(task['ledger']), grant


def _request():
    return ModelRequest(stage='extraction', source='', sources=[Source(id='s1', title='Synthetic', text='Fixture')],
                        settings=ModelSettings())


def test_wire_uses_actual_standard_schema_and_output_limit(authority, tmp_path):
    _, grant = authority
    seen = []

    def endpoint(request, wire):
        seen.append(json.loads(wire.content))
        return replay_wire(lambda *_args, **_kwargs: ModelResponse(payload={'relationships': []}))(request, wire)

    first = ComparisonProvider(tmp_path, grant, 'fixture-key', substitute=endpoint)
    assert first(_request(), max_output_tokens=8192).payload == {'relationships': []}
    body, = seen
    assert body['max_tokens'] == 8192
    assert body['thinking'] == {'type': 'disabled'}
    assert body['tools'][0]['function']['name'] == 'SourcedExtractionResult'
    assert json.loads(body['messages'][1]['content']) == [{'id': 's1', 'title': 'Synthetic', 'text': 'Fixture'}]


def test_uncertain_http_attempt_consumes_the_slot_across_provider_restart(authority, tmp_path):
    ledger, grant = authority
    seen = []

    def timeout(_request, wire):
        seen.append(wire)
        raise httpx.ReadTimeout('No response', request=wire)

    first = ComparisonProvider(tmp_path, grant, 'fixture-key', substitute=timeout)
    with pytest.raises(TimeoutError):
        first(_request(), max_output_tokens=8192)
    restarted = ComparisonProvider(tmp_path, grant, 'fixture-key', substitute=timeout)
    with pytest.raises(ComparisonRefused):
        restarted(_request(), max_output_tokens=8192)
    assert len(seen) == 1
    assert task_state(ledger)['used'] == 1
    records = list(tmp_path.glob('external-invocations/*/attempts/extraction.finished.json'))
    finished, = [json.loads(p.read_text()) for p in records]
    assert finished['outcome'] == 'uncertain'


def test_unreleased_packet_and_fixture_grant_cannot_dispatch_live(authority, tmp_path):
    _, grant = authority
    with pytest.raises(ComparisonRefused, match='Explicit dispatch approval'):
        dispatch(tmp_path)
    with pytest.raises(ComparisonRefused, match='authority'):
        ComparisonProvider(tmp_path, grant, 'unused', substitute=None)
