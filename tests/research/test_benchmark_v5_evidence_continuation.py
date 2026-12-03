from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest

from private_client_graph.research.benchmark_v5.diagnostic_continuation import prepare as prepare_review, run as run_review
from private_client_graph.research.benchmark_v5.evidence_continuation import (
    EvidenceOpenRouter, EvidencePacket, load_capability, prepare, run, verify,
)
from private_client_graph.research.benchmark_v5.providers import ProviderResponse, RouteObservationError
from private_client_graph.research.benchmark_v5.storage import LiveAuthority
from private_client_graph.research.live_accounting import initialize_task, task_state

from test_benchmark_v5_case import DocumentaryProvider
from test_benchmark_v5_diagnostic_continuation import action, parent


_TEXT = 'Marta Bell is trustee of Alder Trust.'
_CATALOG = {'data': {'id': 'google/gemini-3.8-flash', 'endpoints': [{
    'tag': 'google-ai-studio', 'provider_name': 'Google AI Studio', 'service_tier': None,
    'max_completion_tokens': 65_536, 'context_length': 1_048_576,
    'supported_parameters': ['reasoning', 'reasoning_effort', 'structured_outputs', 'response_format', 'max_tokens'],
    'pricing': {'prompt': '0.00000075', 'completion': '0.00000375', 'internal_reasoning': '0.00000375'},
}]}}


def truncated():
    return ProviderResponse(output={}, finish_reason='length', native_finish_reason='MAX_TOKENS',
                            output_error='invalid_json', usd=Decimal('0.01'), reasoning_tokens=3900)


@pytest.fixture
def donor(tmp_path, parent):
    history, parent_id = parent
    root = tmp_path/'failed-assessment'

    def provider(packet):
        if packet.stage == 'review':
            return action('correct_quotations', edits=[{
                'path': ['relationships', 0, 'routes', 0, 'members', 0],
                'selection': {'source_id': 'deed', 'start': 0, 'end': len(_TEXT)},
            }])
        if packet.stage == 'search_plan':
            return ProviderResponse(output={'terms': ['Marta Bell']})
        assert packet.stage == 'adjudicate'
        return truncated()

    result = run_review(root, history, prepare_review(history, parent_id, 'r1'), 'old', provider)
    assert result['disposition'] == 'assessment_failed'
    return history, root, result['id']


def test_escalation_preserves_input_and_replays_the_shared_ledger(tmp_path, donor):
    history, assessment, identity = donor
    root = tmp_path/'evidence-only'
    plan = prepare(history, assessment, identity, load_capability(_CATALOG))
    observed = []

    def provider(packet):
        observed.append(packet)
        assert packet.stage in {'adjudicate','triage'}
        assert packet.response_mode == 'json_schema' and packet.reasoning_effort == 'low'
        if packet.route.output_limit in {32768 if packet.stage == 'adjudicate' else 16384}:
            return truncated()
        if packet.stage == 'adjudicate':
            return DocumentaryProvider()(packet)
        return ProviderResponse(output={'reason': 'Reviewed.', 'dispositions': [
            {'issue_id': issue['id'], 'decision': 'immaterial', 'reason': 'Ancillary.'}
            for issue in packet.payload['issues']]})

    class FixtureRouter(EvidenceOpenRouter):
        def __call__(self, packet):
            return provider(packet)

    root.mkdir(mode=0o700)
    task = initialize_task(root, 'Provider-free Evidence ledger check')
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=4, approval_reference='Fixture')
    result = run(root, history, assessment, plan, 'evidence', FixtureRouter('unused'), authority=authority)
    assert result['disposition'] == 'qualified_diagnostic'
    assert len(result['reference']['proofs']) == 1
    assert result['attempts'] == 4 and Decimal(result['reserved_usd']) == Decimal('1.302528')
    assert task_state(Path(task['ledger']))['used'] == 4
    assert [packet.route.output_limit for packet in observed] == [32768, 65536, 16384, 32768]
    assert observed[0].payload == observed[1].payload
    assert observed[2].payload == observed[3].payload
    assert list(observed[0].payload['search']['hints_with_passages'])
    assert verify(root, history, assessment, result['id']) == result


@pytest.mark.parametrize('reply', [
    ProviderResponse(output={}, output_error='invalid_json', finish_reason='stop'),
    ProviderResponse(output={'rulings': [], 'inspected_sources': ['deed']}, finish_reason='stop'),
])
def test_invalid_nontruncation_does_not_trigger_escalation(tmp_path, donor, reply):
    history, assessment, identity = donor
    root = tmp_path/'evidence-only'
    plan = prepare(history, assessment, identity, load_capability(_CATALOG))
    calls = []

    def provider(packet):
        calls.append(packet.stage)
        return reply

    result = run(root, history, assessment, plan, 'bad', provider)
    assert calls == ['adjudicate']
    assert result['disposition'] == 'assessment_failed'
    assert result['reference'] is None
    assert verify(root, history, assessment, result['id']) == result


def test_mutated_retained_search_blocks_all_dispatch(tmp_path, donor):
    history, assessment, identity = donor
    plan = prepare(history, assessment, identity, load_capability(_CATALOG))
    receipt = assessment/'v5-diagnostic-continuations'/identity/'attempts/r0-search.result.json'
    receipt.write_bytes(receipt.read_bytes() + b' ')
    with pytest.raises(ValueError, match='integrity|commitment'):
        run(tmp_path/'evidence-only',history,assessment,plan,'bad',lambda _: pytest.fail('Dispatched'))


def test_final_truncation_stops_without_triage_or_repeating_output_tier(tmp_path, donor):
    history, assessment, identity = donor
    root = tmp_path/'evidence-only'
    plan = prepare(history, assessment, identity, load_capability(_CATALOG))
    calls = []

    def provider(packet):
        calls.append((packet.stage, packet.route.output_limit))
        return truncated()

    result = run(root, history, assessment, plan, 'truncated', provider)
    assert calls == [('adjudicate', 32768), ('adjudicate', 65536)]
    assert result['reason'] == 'adjudicate exceeded the final committed output tier'
    assert Decimal(result['reserved_usd']) == Decimal('0.835584')
    assert Decimal(result['reported_usd']) == Decimal('0.02')
    assert verify(root, history, assessment, result['id']) == result


def test_native_transport_commits_reasoning_and_receipts(monkeypatch, donor):
    history, assessment, identity = donor
    route = prepare(history, assessment, identity, load_capability(_CATALOG)).route
    route = route.model_copy(update={'output_limit': 32768})
    packet = EvidencePacket(stage='adjudicate', prompt='Assess an exact frozen file.', payload={'sources': []},
                            output_schema={'type': 'object'}, response_mode='json_schema',
                            reasoning_effort='low', route=route)
    answer = {'model': route.model, 'provider': 'Google AI Studio', 'id': 'fixture',
              'choices': [{'message': {'content': '{}'}, 'finish_reason': 'stop', 'native_finish_reason': 'STOP'}],
              'usage': {'prompt_tokens': 500, 'completion_tokens': 100, 'cost': 0.001,
                        'completion_tokens_details': {'reasoning_tokens': 55}}}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return answer

    def send(url, *, json, headers, timeout):
        assert url.endswith('/chat/completions')
        assert json['reasoning'] == {'effort': 'low', 'exclude': True}
        assert json['response_format']['type'] == 'json_schema'
        assert json['max_tokens'] == 32768
        assert json['provider']['only'] == ['google-ai-studio']
        assert not json['provider']['allow_fallbacks'] and json['provider']['require_parameters']
        return Response()

    monkeypatch.setattr('private_client_graph.research.benchmark_v5.evidence_continuation.httpx2.post', send)
    provider = EvidenceOpenRouter('unused')
    assert provider(packet).reasoning_tokens == 55
    assert provider(packet).native_finish_reason == 'STOP'
    answer['provider'] = 'Google Vertex'
    with pytest.raises(RouteObservationError, match='serving provider'):
        provider(packet)


def test_catalog_rejects_missing_native_schema_or_insufficient_output_limit():
    for change in ({'max_completion_tokens': 32768}, {'supported_parameters': ['max_tokens']}):
        catalog = deepcopy(_CATALOG)
        catalog['data']['endpoints'][0].update(change)
        with pytest.raises(ValueError, match='capacity, parameters or price'):
            load_capability(catalog)
