import json
import os
from pathlib import Path

import httpx2
import pytest

from private_client_graph.research.benchmark_v5.contracts import Limits
from private_client_graph.research.benchmark_v5.evidence_resources import CaseOpenRouter
from private_client_graph.research.benchmark_v5.providers import Packet, input_fits, packet_wire_input
from private_client_graph.research.benchmark_v5.storage import (InputEnvelopeExceeded, Journal, LiveAuthority,
                                                               bind_live_authority, put_record)
from private_client_graph.research.live_accounting import initialize_task, task_state


PUBLIC_FIXTURE = Path(__file__).with_name('fixtures') / 'benchmark_v5' / 'construction-context-overflow.json'


def historic_packet():
    fixture = Path(os.environ.get('PCG_V5_EXACT_OVERFLOW_FIXTURE', PUBLIC_FIXTURE))
    return Packet.model_validate_json(fixture.read_bytes())


def test_original_rejected_packet_is_exact_and_never_reaches_http(monkeypatch):
    packet = historic_packet()
    body, format_ = packet_wire_input(packet)
    assert len((packet.prompt + body).encode()) + len(json.dumps(format_, ensure_ascii=False).encode()) + 512 == 35840
    assert not input_fits(packet, body, format_)
    monkeypatch.setattr(httpx2, 'post', lambda *args, **kwargs: pytest.fail('Oversized packet reached HTTP'))
    with pytest.raises(ValueError, match='authorized input envelope'):
        CaseOpenRouter('offline')(packet)


def test_live_adapter_reserves_only_the_first_sufficient_tier(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    task = initialize_task(tmp_path, 'offline adapter integration')
    directory = tmp_path / 'v5-cases' / 'exact-overflow'
    directory.mkdir(parents=True)
    authority = LiveAuthority(plan_digest='fixture', task_cap=1, approval_reference='offline HTTP fixture')
    put_record(directory / 'submission.json', {'plan_digest': 'fixture', 'authority': authority.model_dump(mode='json')})
    bind_live_authority(tmp_path, directory.name, authority, kind='v5-case')
    limits = Limits.model_validate({'attempts': 1, 'max_usd': '1', 'input_context': {}})
    provider = CaseOpenRouter('offline')
    journal = Journal(directory, limits, provider)
    original = historic_packet()
    seen = []

    def send(url, **options):
        body = options['json']
        seen.append(body)
        assert task_state(Path(task['ledger']))['used'] == 1
        document = json.loads(body['messages'][1]['content'])['documentary_input']
        assert document == original.payload
        return httpx2.Response(200, json={'model': original.route.model, 'provider': 'DeepInfra',
            'choices':[{'finish_reason':'stop', 'message':{'content':'{"action":"stop","rationale":"fixture"}'}}],
            'usage':{'prompt_tokens':8400, 'completion_tokens':16, 'cost':'0.01'}},
            request=httpx2.Request('POST', url))

    monkeypatch.setattr(httpx2, 'post', send)
    result = journal.attempt('coordinate', original)
    assert result.output['action'] == 'stop' and len(seen) == 1
    assert journal.reserved_tokens() == (49152, 4096)
    assert str(journal.usage()[1]) == '0.104448'
    outcome = json.loads((directory/'attempts'/'coordinate.context.json').read_text())
    assert outcome['measured_wire_bytes'] == 35840 and outcome['selected']['input_limit'] == 49152
    replay = Journal(directory, limits, None, replay=True)
    assert replay.attempt('coordinate', original) == result and len(seen) == 1


def test_over_maximum_retains_exact_failure_without_a_provider_slot(tmp_path, monkeypatch):
    packet = historic_packet()
    packet = packet.model_copy(update={'payload': {**packet.payload, 'excess': 'A' * 40000}})
    limits = Limits.model_validate({'input_context': {}})
    journal = Journal(tmp_path, limits, CaseOpenRouter('offline'))
    monkeypatch.setattr(httpx2, 'post', lambda *args, **kwargs: pytest.fail('Oversized packet reached HTTP'))
    for reader in (journal, Journal(tmp_path, limits, None, replay=True)):
        with pytest.raises(InputEnvelopeExceeded, match='authorized ceiling is 65536'):
            reader.attempt('overflow', packet)
        assert reader.usage()[0] == 0
    decision = json.loads((tmp_path / 'attempts' / 'overflow.context.json').read_text())
    assert decision['selected'] is None and decision['measured_wire_bytes'] > decision['maximum_wire_bytes']
