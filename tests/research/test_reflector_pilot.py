import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput
from private_client_graph.extraction.reflector import REFLECTOR_PROMPT, ReflectionPacket
from private_client_graph.models.source import Source
from private_client_graph.research import reflector_pilot as pilot
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.evidence_stage import AGENT_OUTPUT_LIMIT
from private_client_graph.research.plan import Pricing
from private_client_graph.research.provider import ModelSettings
from private_client_graph.research.reflection_replay import reflection_request
from private_client_graph.research.retained_inputs import value_digest


@pytest.fixture
def local_pilot(monkeypatch):
    packet = ReflectionPacket(sources=[Source(id='s1', title='Synthetic', text='A signed résumé.')],
        entities=[], relationships=[], evidence=[],
        workers={role: WorkerOutput(relationships=[], findings=[]) for role in WORKER_ROLES})
    request_digest = value_digest(reflection_request(packet, ModelSettings()).model_dump(mode='json'))
    selected = {
        'ac9955fac27b5e5ca243d4daffe37579': ('5a7e52c804657a129787c9d8ce6bc519ccb772170ceba996621683f70369143c',
                                            ('A0', 'C0', 'C2')),
        '0b0fbbcfd36d597e9979df9a9dd21f79': ('1cb5f39a943a5f79bbbc998a51c893bb34b36686939556b46eb2a8a9bf2eca5f',
                                            ('A2', 'E000')),
    }
    origins = {}
    for run_id, (digest, conditions) in selected.items():
        template_ids = [f'v4_{condition.lower()}' for condition in conditions]
        sample_ids = [f'{template_id}_fresh_01' for template_id in template_ids]
        origins[run_id] = SimpleNamespace(
            lineage=SimpleNamespace(experiment_id='experiment', run_id=run_id, plan_digest=digest,
                conditions={template_id: SimpleNamespace(parent_outcome='scored', parent_graph_digest='graph-sha',
                    source_digest='source-sha',
                    packet_digest=value_digest(packet.model_dump(mode='json')),
                    request_digest=request_digest,
                    receipt_digests={role: f'receipt-{role}' for role in WORKER_ROLES})
                    for template_id in template_ids}),
            packets=dict.fromkeys(sample_ids, packet),
            worker_attempt_ids={sample_id: {role: f'{sample_id}-{role}' for role in WORKER_ROLES}
                                for sample_id in sample_ids},
        )
    monkeypatch.setattr(pilot, 'load_workload', lambda _: SimpleNamespace(
        roster=SimpleNamespace(sha256='roster-sha'), truth='Sensitive evaluation-only sentinel'))
    monkeypatch.setattr(pilot, 'load_reflection_origin', lambda root, experiment, run, workload, task: origins[run])
    monkeypatch.setattr(pilot, '_implementation_revision', lambda: {'commit': 'fixture', 'worktree_clean': True})
    monkeypatch.setenv('DEEPSEEK_API_BASE', 'https://example.invalid/v1')
    pricing = Pricing(input_per_million=0.3, output_per_million=1.2, cached_input_per_million=0.006,
        source_url=pilot.PRICING_URL, retrieved_at='2026-11-30', model='deepseek-flash')
    return packet, origins, pricing


def test_freeze_captures_five_production_requests_with_separate_analyst_notes(tmp_path, local_pilot):
    packet, _, pricing = local_pilot
    plan = pilot.freeze_pilot(tmp_path, tmp_path, pricing)

    assert [(row['condition'], row['parent_run_id'][:5]) for row in plan['requests']] == [
        ('A0', 'ac995'), ('A2', '0b0fb'), ('C0', 'ac995'), ('C2', 'ac995'), ('E000', '0b0fb'),
    ]
    assert {'maximum_attempts': 5, 'maximum_discovery_attempts': 0,
            'maximum_assessment_attempts': 0, 'maximum_retry_attempts': 0,
            'proposed_usd_ceiling': '1.63'}.items() <= plan.items()
    assert Decimal(plan['estimated_worst_case_usd']) == Decimal('1.622016')
    assert plan['status'] == 'frozen_awaiting_separate_paid_approval'
    assert plan['prompt_sha256'] == checksum(REFLECTOR_PROMPT.encode())
    assert plan['response_schema_sha256'] == value_digest(plan['response_schema'])
    for row, note in zip(plan['requests'], plan['analyst_only'], strict=True):
        request = row['request']
        assert request['model'] == 'deepseek-flash'
        assert request['max_tokens'] == AGENT_OUTPUT_LIMIT
        assert request['thinking'] == {'type': 'disabled'}
        assert request['response_format'] == {'type': 'json_object'}
        assert request['stream'] is False
        assert request.get('temperature') is None
        assert request['messages'] == [{'role': 'system', 'content': REFLECTOR_PROMPT},
                                       {'role': 'user', 'content': packet.model_dump_json()}]
        assert row['parent_outcome'] == 'scored'
        assert row['parent_graph_sha256'] == 'graph-sha'
        assert set(row['worker_receipt_sha256']) == set(WORKER_ROLES)
        body = httpx.Request('POST', 'https://example.invalid', json=request).content
        assert row['request_sha256'] == checksum(body)
        assert row['request_bytes'] == len(body)
        assert note['condition'] == row['condition']
        assert note['selection_rationale'] not in json.dumps(row)


def test_freeze_rejects_a_different_sealed_parent(tmp_path, local_pilot):
    _, origins, pricing = local_pilot
    next(iter(origins.values())).lineage.plan_digest = 'changed'

    with pytest.raises(ValueError, match='parent plans differ'):
        pilot.freeze_pilot(tmp_path, tmp_path, pricing)


def test_freeze_rejects_a_condition_without_a_published_parent(tmp_path, local_pilot):
    _, origins, pricing = local_pilot
    next(iter(origins.values())).packets.pop('v4_a0_fresh_01')

    with pytest.raises(ValueError, match='published parent graph for A0'):
        pilot.freeze_pilot(tmp_path, tmp_path, pricing)


def test_freeze_requires_a_clean_implementation_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(pilot.subprocess, 'check_output', lambda *args, **kwargs: ' M code.py')
    with pytest.raises(ValueError, match='Commit the Reflector implementation'):
        pilot.freeze_pilot(tmp_path, tmp_path, None)
