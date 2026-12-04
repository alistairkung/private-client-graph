"""Exercise the production CLI with all chargeable transports substituted."""

from argparse import Namespace
from decimal import Decimal
import json
from types import SimpleNamespace

import httpx
import httpx2
import pytest

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.evaluation import run_authorized_evaluation
from private_client_graph.research.benchmark_v5.providers import ProviderResponse
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError
from private_client_graph.research.coordinator import (
    __main__ as cli, rsi_contracts, rsi_live_fixed, rsi_live_graphs,
)
from private_client_graph.research.coordinator.authority import ProviderLimits
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_PROFILE
from private_client_graph.research.coordinator.rsi_contracts import LiveFixedPolicy, RsiStudyPolicy, StandingRequirements
from private_client_graph.research.coordinator.study import study_directory, verify_study
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.execution import Exchange, Observation

from test_benchmark_v5_fixed_development import BENEFICIARY, ROUTES, v4_archive
from test_semantic_evidence import _response
from test_coordinator_rsi_implementation import _owner_grant, _stubs
from test_research_coordinator import call
from test_rsi_improvement_study import _authorization, intervention_plan


@pytest.mark.parametrize(('profile', 'scenario'), [
    (profile, scenario)
    for profile in ('gpt-5.5', DIRECT_PROFILE)
    for scenario in ('normal', 'cancel', 'tamper', 'native_resume')
] + [(DIRECT_PROFILE, 'reason_resume')])
def test_production_entrypoint_evaluates_original_baseline_and_reuses_a_promoted_comparator(
        tmp_path, monkeypatch, v4_archive, scenario, profile):
    root = tmp_path / 'study'
    custody, _, _ = v4_archive
    scope = publish_snapshot(root, SnapshotSelection(v4_development=('v4_a0',),
                            rationale='Owner-selected original-qualified fixture'), v4_custody=custody)
    template = _owner_grant(tmp_path)
    baseline = template.request.parent
    monkeypatch.setattr(rsi_contracts, 'HACKATHON_BASELINE', baseline)
    acceptance = tmp_path / 'acceptance.json'
    acceptance.write_text(json.dumps({key: scenario.model_dump(mode='json')
                                      for key, scenario in template.test_authority.acceptance.items()}))
    acceptance.chmod(0o600)
    live = LiveFixedPolicy(acceptance_file=acceptance, acceptance_sha256=checksum(acceptance.read_bytes()),
                           judge_calls_per_architecture=8, evaluation_seconds=60, max_rounds=2)
    policy = RsiStudyPolicy(mode='fixed', fixed_snapshot=scope.digest, repository=template.repository,
                            baseline=baseline, baseline_tree=template.parent_tree, image=template.image,
                            regression_tests=3, implementation_attempts=2, live=live,
                            standing=StandingRequirements(graph_f1=0, evidence_adjusted_f1=0, maximum_unavailable=0))
    direct = profile == DIRECT_PROFILE
    plan = _authorization(root, policy, reasoning_profile=profile,
                          provider_limits=ProviderLimits(deepseek=35, openrouter=0 if direct else 16))
    assert plan.spec.case_policy is None and plan.case_policy_digest is None
    assert plan.case_path.attempts == 0
    assert 'development_commission' not in plan.operations
    _stubs(monkeypatch)
    monkeypatch.setattr(cli, '_clean_checkout', lambda: None)
    with pytest.raises(ValueError, match='outside the candidate checkout'):
        cli._dispatch(Namespace(action='run', root=root, env_file=policy.repository / '.env'))
    monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    env_file = tmp_path / 'trusted.env'
    env_file.write_text(('' if direct else 'OPENROUTER_SECRET_KEY=substituted-router\n')
                        + 'DEEPSEEK_API_KEY=substituted-deepseek\n')
    env_file.chmod(0o600)
    timeline: list[str] = []
    graphs: list[str] = []
    judgments = []
    responses = iter(_actions(baseline))

    reason_messages = {}
    interrupted_reasoning = []
    continued_counts = []
    if direct:
        responses = iter([call('commit_round', bogus='schema failure'), *_actions(baseline)])

    def reason_reply(body):
        user_message = body['messages'][-1]
        payload = json.loads(user_message['content'])['documentary_input']
        stage = 'coordinate' if 'study_status' in payload else 'diagnose_development'
        packet = SimpleNamespace(stage=stage, payload=payload, tools=body.get('tools', ()))
        timeline.append(packet.stage)
        assert 'approved_history' not in packet.payload.get('brief', {})
        assert not packet.payload.get('permitted_designs')
        assert 'commission' not in {tool['function']['name'] for tool in packet.tools}
        assert 'PRIVATE-PREVIOUS-REASONING' not in user_message['content']
        assert 'substituted-deepseek' not in str(body)
        assert str(env_file) not in str(body)
        if direct:
            assert body['model'] == 'deepseek-v4-pro'
            assert body['thinking'] == {'type': 'enabled'}
            assert body['reasoning_effort'] == 'high'
            if packet.tools:
                assert body['tool_choice'] == 'auto'
                assert all('strict' not in tool['function'] for tool in packet.tools)
            if packet.tools:
                history = body['messages'][1:-1]
                continued_counts.append(len(history) // 3)
                for offset in range(0, len(history), 3):
                    prior_user, assistant, tool = history[offset:offset + 3]
                    assert prior_user['role'] == 'user'
                    assert assistant['role'] == 'assistant' and tool['role'] == 'tool'
                    call_id = tool['tool_call_id']
                    assert assistant['reasoning_content'] == reason_messages[call_id]
                    assert assistant['tool_calls'][0]['id'] == call_id
        if packet.stage == 'diagnose_development':
            assert packet.payload['case_id'] == 'v4_a0'
            if direct:
                assert len(body['messages']) == 2
                assert body['response_format'] == {'type': 'json_object'}
                assert 'required_json_schema' in json.loads(user_message['content'])
            else:
                assert body['reasoning']['effort'] == 'low'
            answer = ProviderResponse(output={'hypotheses': [], 'limitation': 'Fixture evidence only.'})
        else:
            assert packet.payload['study_status']['rsi']['fixed_baseline']['state'] == 'complete'
            assert packet.payload['approved_case_limits'] is None
            answer = next(responses)
            name = answer.tool_calls[0]['function']['name']
            if direct and len(reason_messages) == 1:
                assert len(body['messages']) == 2
                assert packet.payload['last_tool_result']['status'] == 'rejected'
            if scenario == 'tamper' and name == 'promote_candidate':
                path = study_directory(root) / 'rounds' / 'first' / 'result.json'
                retained = json.loads(path.read_text())
                assert retained['promotion_eligibility'] == 'eligible'
                path.write_text(json.dumps({**retained, 'hypothesis_disposition': 'refuted'}))
        identity = f'transport-fixture-{len(timeline)}'
        message = ({'tool_calls': [dict(item, id=identity) for item in answer.tool_calls]} if answer.tool_calls
                   else {'content': json.dumps(answer.output)})
        usage = {'prompt_tokens': 100, 'completion_tokens': 20, 'cost': '0.001'}
        if direct:
            usage = {'prompt_tokens': 100, 'completion_tokens': 20, 'prompt_cache_hit_tokens': 60,
                     'prompt_cache_miss_tokens': 40, 'completion_tokens_details': {'reasoning_tokens': 16}}
            if packet.tools and not reason_messages:
                del usage['completion_tokens']
            if answer.tool_calls:
                reason_messages[identity] = message['reasoning_content'] = f'PRIVATE-PREVIOUS-REASONING {identity}'
        return {'id': identity, 'model': body['model'], 'provider': 'OpenAI',
                'choices': [{'finish_reason': 'tool_calls' if answer.tool_calls else 'stop', 'message': message}],
                'usage': usage}

    def openrouter(url, *, headers, **kwargs):
        assert not direct
        assert url == 'https://openrouter.ai/api/v1/chat/completions'
        assert headers['Authorization'] == 'Bearer substituted-router'
        body = kwargs['json']
        assert body['model'] == 'openai/gpt-5.5'
        assert body['provider']['only'] == ['openai']
        return httpx2.Response(200, request=httpx2.Request('POST', url), json=reason_reply(body))

    def deepseek(request):
        data = json.loads(request.content)
        assert request.url.host == 'api.deepseek.com'
        assert request.headers['Authorization'] == 'Bearer substituted-deepseek'
        if data.get('reasoning_effort') == 'high' and not data.get('stream'):
            assert direct
            if scenario == 'reason_resume' and not interrupted_reasoning:
                interrupted_reasoning.append(request)
                raise KeyboardInterrupt
            return httpx.Response(200, json=reason_reply(data))
        assert 'PRIVATE-PREVIOUS-REASONING' not in str(data)
        packet = {'model': data['model'], 'choices': [],
                  'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}
        if data.get('response_format') == {'type': 'json_object'}:
            assert data['model'] == 'deepseek-v4-pro'
            judgments.append(request)
            if scenario == 'cancel' and len(judgments) == 1:
                (study_directory(root) / 'cancel.json').write_text('{"reason":"owner_cancelled"}')
            return _response(json.loads(data['messages'][1]['content']))
        if data.get('stream'):
            timeline.append('coding')
            return httpx.Response(200, content=f'data: {json.dumps(packet)}\n\ndata: [DONE]\n\n')
        timeline.append('graph')
        return httpx.Response(200, json=packet)

    def graph(repository, runtime, sources, model, limit, deadline, completion):
        assert repository == policy.repository
        graphs.append(runtime.candidate)
        body = {'model': model, 'messages': [{'role': 'user', 'content': 'Bound documentary input.'}]}
        reply = completion(body)
        rows = [] if runtime.candidate == baseline else _candidate_rows()
        return Observation(sources_sha256=value_digest([source.model_dump(mode='json') for source in sources]),
            prediction=SourcedExtractionResult.model_validate({'relationships': rows}), outcome='scored',
            exchanges=(Exchange(request=body, response=reply, disposition='substituted'),))

    monkeypatch.setattr(httpx2, 'post', openrouter)
    monkeypatch.setattr(cli.httpx, 'HTTPTransport', lambda **_: httpx.MockTransport(deepseek))
    monkeypatch.setattr(rsi_live_graphs, 'execute', graph)
    command = Namespace(action='run', root=root, env_file=env_file)
    if scenario == 'native_resume':
        native_continue = rsi_live_fixed.continue_evaluation
        interrupted = []

        def interrupt_before_judging(run_root, run_id, **kwargs):
            binding = json.loads((run_root / run_id / 'v5-binding.json').read_text())
            if binding['request'].get('rsi_pair'):
                (study_directory(root) / 'cancel.json').write_text('{"reason":"owner_cancelled"}')
                interrupted.append(run_id)
                raise KeyboardInterrupt
            return native_continue(run_root, run_id, **kwargs)

        monkeypatch.setattr(rsi_live_fixed, 'continue_evaluation', interrupt_before_judging)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        run_id, = interrupted
        assert not (root / run_id / 'v5-cancel.json').exists()
        before = len(judgments)
        with pytest.raises(ValueError, match='cancelled or closed'):
            run_authorized_evaluation(root, run_id, 'substituted-deepseek')
        assert len(judgments) == before
        return

    if scenario == 'reason_resume':
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        assert len(interrupted_reasoning) == 1
        pending = study_directory(root) / 'turns' / '000000'
        assert (pending / 'request.json').is_file()
        assert not (pending / 'response.json').exists()

    status = cli._dispatch(command)
    if scenario == 'cancel':
        assert status['terminal']['reason'] == 'owner_cancelled', status
        assert len(judgments) == 1
        assert not status['active_children']
        assert not verify_study(root)['rounds']
        for record_path in (study_directory(root) / 'fixed-evaluations').glob('*/run.json'):
            record = json.loads(record_path.read_text())
            with pytest.raises(ValueError, match='cancelled or closed'):
                run_authorized_evaluation(root, record['run_id'], 'substituted-deepseek')
        assert len(judgments) == 1
        return
    if scenario == 'tamper':
        assert status['terminal']['reason'] == 'integrity_stop', status
        assert not (study_directory(root) / 'promotions').exists()
        assert len(graphs) == 2
        return
    assert status['terminal']['reason'] == 'no_useful_action', status
    assert timeline[0] == 'graph'
    assert timeline.count('diagnose_development') == 1
    assert timeline.count('coding') == 2
    assert len(graphs) == len(set(graphs)) == 3 and graphs[0] == baseline
    assert judgments
    before_replay = (len(timeline), len(graphs), len(judgments))
    result = cli._dispatch(Namespace(action='verify', root=root))
    assert before_replay == (len(timeline), len(graphs), len(judgments))
    first, second = result['rounds']['first'], result['rounds']['second']
    assert first['hypothesis_disposition'] == 'supported'
    assert first['incumbent_scope'] == 'provisional_development'
    assert first['scientific_promotion'] == 'fresh_confirmation_required'
    assert second['baseline'] == first['treatment']
    assert second['lineage']['parent'] == baseline
    assert status['rsi']['incumbent'] == first['candidate']
    if direct:
        ledger = study_directory(root)
        requests = sorted((ledger / 'turns').glob('*/request.json'))
        assert any(json.loads(path.read_text()).get('native_history') for path in requests)
        assert not json.loads(requests[0].read_text()).get('native_history')
        assert status['rsi']['remaining_by_provider']['openrouter'] == '0'
        assert max(continued_counts) >= 2
        bound = Decimal('0.30277632')
        reason_keys = sorted((ledger / 'capacity').glob('reason-*.json'))
        assert reason_keys
        conservative = {'reason-000000'}
        if scenario == 'reason_resume':
            conservative.add('reason-000001')
            assert not requests[0].with_name('response.json').exists()
            assert json.loads(requests[0].with_name('outcome.json').read_text())['status'] == 'provider_attempt_unavailable'
        for hold in reason_keys:
            record = json.loads(hold.read_text())
            assert record['provider'] == 'deepseek'
            assert Decimal(record['bound']['usd']) <= bound
            settlement = json.loads((ledger / 'settled' / hold.name).read_text())
            expected = bound if hold.stem in conservative else Decimal('0.00013464')
            assert Decimal(settlement['usd']) == expected
        first_received = 1 if scenario == 'reason_resume' else 0
        response = requests[first_received].with_name('response.json')
        retained = json.loads(response.read_text())
        response.write_text(json.dumps(retained | {'reasoning_content': 'tampered'}))
        with pytest.raises(JournalIntegrityError, match='verified provider cost receipt'):
            cli._dispatch(Namespace(action='verify', root=root))


def _actions(baseline):
    first = intervention_plan() | {'run_seconds': 60, 'judge_calls': 8}
    second = first | {'round_id': 'second', 'intervention': {
        **first['intervention'], 'parent': baseline, 'comparator': 'incumbent',
        'parent_rationale': 'Isolate the competing mechanism from the original baseline.',
    }}
    return [
        call('diagnose_development', case_id='v4_a0'),
        ProviderResponse(output={}, tool_calls=[{'type': 'function', 'function': {
            'name': 'check_capability', 'arguments': json.dumps({'name': 'sentence-transformers'}),
        }}]),
        call('commit_round', **first),
        call('implement_rsi', stage='implementation', round_id='first'),
        call('evaluate', round_id='first'),
        call('promote_candidate', round_id='first', rationale='Adopt this fixed-roster development improvement.'),
        call('commit_round', **second),
        call('implement_rsi', stage='implementation', round_id='second'),
        call('evaluate', round_id='second'),
        call('finish', reason='no_useful_action', interpretation='Both authorized development comparisons are settled.'),
    ]


def _candidate_rows():
    trustee = {'source_name': 'Marta Bell', 'relationship_type': 'trustee_of', 'target_name': 'Alder Trust'}
    beneficiary = {'source_name': 'Sam Bell', 'relationship_type': 'beneficiary_of', 'target_name': 'Alder Trust'}
    return [
        trustee | {'source_id': ROUTES[0][0][0], 'supporting_text': 'Marta Bell'},
        trustee | {'source_id': ROUTES[0][1][0], 'supporting_text': ROUTES[0][1][1]},
        beneficiary | {'source_id': BENEFICIARY[0], 'supporting_text': BENEFICIARY[1]},
    ]
