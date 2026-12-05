"""Exercise the production CLI with all chargeable transports substituted."""

from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
import os
from types import SimpleNamespace

import httpx
import httpx2
import pytest

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.evaluation import run_authorized_evaluation
from private_client_graph.research.benchmark_v5.protected_rsi import (
    BaselineRecovery, BaselineSourceClock, read_rsi_publication,
)
from private_client_graph.research.benchmark_v5.providers import ProviderResponse
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError
from private_client_graph.research.coordinator import (
    __main__ as cli, rsi_contracts, rsi_live_fixed, rsi_live_graphs,
)
from private_client_graph.research.coordinator.authority import (
    ProviderLimits, authorize_study, available, implementation_budget, provider_available, preview_study,
)
from private_client_graph.research.coordinator.contracts import CloseRound
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_PROFILE
from private_client_graph.research.coordinator.rsi_baseline_recovery import settled_source_clock, source_receipt_digest
from private_client_graph.research.coordinator.rsi_continuation import continuation_history
from private_client_graph.research.coordinator.rsi_contracts import (
    DecisionContinuation, LiveFixedPolicy, RsiStudyPolicy, StandingRequirements, UntestedRound,
)
from private_client_graph.research.coordinator.study import Study, study_directory, study_status, verify_study
from private_client_graph.research.provider import _truncated_json_response
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence.assessment import open_plan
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
] + [(DIRECT_PROFILE, scenario) for scenario in ('reason_resume', 'stream_disconnect', 'stream_no_usage', 'stream_cancel', 'wrong_stream_model',
    'active_evaluation_resume', 'active_graph_resume', 'active_graph_cancel')])
@pytest.mark.parametrize('runner', ('native', 'langgraph'))
def test_production_entrypoint_evaluates_original_baseline_and_reuses_a_promoted_comparator(
        tmp_path, monkeypatch, v4_archive, scenario, profile, runner):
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
    plan = _authorization(root, policy, reasoning_profile=profile, rsi_runner=runner,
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
    responses = iter(_actions())

    reason_messages = {}
    interrupted_reasoning = []
    lost_streams = []
    continued_counts = []
    if scenario == 'stream_cancel':
        responses = iter([call('finish', reason='no_useful_action', interpretation='Should not execute.')])
    elif direct:
        invalid = intervention_plan()
        invalid['intervention']['parent'] = 'admitted-incumbent'
        responses = iter([call('commit_round', **invalid), *_actions(reject_unreachable=scenario == 'normal')])

    def reason_reply(body):
        user_message = body['messages'][-1]
        payload = json.loads(user_message['content'])['documentary_input']
        stage = 'coordinate' if 'study_status' in payload else 'diagnose_development'
        packet = SimpleNamespace(stage=stage, payload=payload, tools=body.get('tools', ()))
        timeline.append(packet.stage)
        assert 'approved_history' not in packet.payload.get('brief', {})
        assert not packet.payload.get('permitted_designs')
        definitions = {tool['function']['name']: tool['function']['parameters'] for tool in packet.tools}
        assert 'commission' not in definitions
        if 'commit_round' in definitions:
            round_schema = definitions['commit_round']
            assert 'intervention' in round_schema['required']
            assert {'baseline', 'treatment'}.isdisjoint(round_schema['properties'])
        assert 'PRIVATE-PREVIOUS-REASONING' not in user_message['content']
        assert 'PRIVATE-DELEGATED-REASONING' not in str(body)
        assert 'substituted-deepseek' not in str(body)
        assert str(env_file) not in str(body)
        if direct:
            assert body['model'] == 'deepseek-v4-pro'
            assert body['thinking'] == {'type': 'enabled'}
            assert body['reasoning_effort'] == 'high'
            assert body['stream'] is True and body['stream_options'] == {'include_usage': True}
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
            rsi_state = packet.payload['study_status']['rsi']
            assert rsi_state['architecture_references']['baseline'] == baseline
            assert rsi_state['architecture_references']['incumbent'] == rsi_state['incumbent']
            if rsi_state['incumbent'] != baseline:
                assert rsi_state['architecture_references']['candidate:first'] == rsi_state['incumbent']
                assert rsi_state['round_references']['first']['completed_case_ids'] == ['v4_a0']
            answer = next(responses)
            name = answer.tool_calls[0]['function']['name']
            if direct and len(reason_messages) == 1:
                assert len(body['messages']) == 2
                rejection = packet.payload['last_tool_result']
                assert rejection['status'] == 'rejected'
                assert len(rejection['reason']) <= 1600
                issue, = rejection['validation_feedback']['issues']
                assert issue['field'] == 'intervention.parent'
                assert issue['code'] == 'string_pattern_mismatch'
                assert 'admitted-incumbent' not in str(rejection['validation_feedback'])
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
                usage.update(prompt_tokens=131072, completion_tokens=32768,
                             prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=131072)
            if answer.tool_calls:
                reason_messages[identity] = message['reasoning_content'] = f'PRIVATE-PREVIOUS-REASONING {identity}'
            else:
                message['reasoning_content'] = 'PRIVATE-DELEGATED-REASONING'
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
        if data.get('reasoning_effort') == 'high':
            assert direct
            if scenario == 'reason_resume' and not interrupted_reasoning:
                interrupted_reasoning.append(request)
                raise KeyboardInterrupt
            if scenario in ('stream_disconnect', 'stream_no_usage', 'wrong_stream_model') and not lost_streams:
                lost_streams.append(data)
                model = 'deepseek-flash' if scenario == 'wrong_stream_model' else data['model']
                premature = {'model': model, 'id': 'abandoned', 'choices': [{'finish_reason': 'tool_calls',
                             'message': {'tool_calls': [{'id': 'abandoned', 'type': 'function', 'function': {
                                 'name': 'finish', 'arguments': json.dumps({'reason': 'no_useful_action',
                                     'interpretation': 'This tool arrived before final receipt.'}),
                             }}]}}]}
                frames = _reasoning_frames(premature)
                if scenario in ('stream_disconnect', 'wrong_stream_model'):
                    return httpx.Response(200, stream=_DisconnectedStream(b''.join(frames[:2])),
                                          headers={'content-type': 'text/event-stream'})
                return httpx.Response(200, content=b''.join(frames), headers={'content-type': 'text/event-stream'})
            frames = _reasoning_frames(reason_reply(data))
            stream = (_CancelDuringReasoning(frames, study_directory(root) / 'cancel.json')
                      if scenario == 'stream_cancel' else httpx.ByteStream(b''.join(frames)))
            return httpx.Response(200, stream=stream, headers={'content-type': 'text/event-stream'})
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

    if scenario in ('active_evaluation_resume', 'active_graph_resume', 'active_graph_cancel'):
        interrupted_pair = []
        graph_phase = scenario != 'active_evaluation_resume'
        if graph_phase:
            observe_case = rsi_live_graphs._observe_case

            def interrupt_candidate_graph_once(job, *args, **kwargs):
                observe_case(job, *args, **kwargs)
                if job.binding.round_id and not interrupted_pair:
                    interrupted_pair.append(job.binding.operation)
                    raise KeyboardInterrupt

            monkeypatch.setattr(rsi_live_graphs, '_observe_case', interrupt_candidate_graph_once)
        else:
            native_continue = rsi_live_fixed.continue_evaluation

            def interrupt_pair_once(run_root, run_id, **kwargs):
                binding = json.loads((run_root / run_id / 'v5-binding.json').read_text())
                if binding['request'].get('rsi_pair') and not interrupted_pair:
                    interrupted_pair.append(run_id)
                    raise KeyboardInterrupt
                return native_continue(run_root, run_id, **kwargs)

            monkeypatch.setattr(rsi_live_fixed, 'continue_evaluation', interrupt_pair_once)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        active_id, = interrupted_pair
        kind = 'rsi_graph' if graph_phase else 'evaluation'
        assert {'kind': kind, 'id': active_id} in study_status(root)['active_children']
        with ThreadPoolExecutor(max_workers=1) as executor:
            study = Study(root, executor=executor, case_provider=lambda _: None, candidate=lambda _: None)
            with pytest.raises(ValueError, match='Resume the active fixed Evaluation'):
                study.close_round(CloseRound(round_id='first', rationale='Try to close an unsettled round.'))
        assert not (study_directory(root) / 'rounds' / 'first' / 'closed.json').exists()
        if scenario == 'active_graph_cancel':
            cli._dispatch(Namespace(action='cancel', root=root))
            graph_calls = list(graphs)
            status = cli._dispatch(command)
            assert status['terminal']['reason'] == 'owner_cancelled'
            assert not status['active_children']
            assert graphs == graph_calls
            assert not verify_study(root)['rounds']
            return

    if scenario == 'reason_resume':
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        assert len(interrupted_reasoning) == 1
        pending = study_directory(root) / 'turns' / '000000'
        assert (pending / 'request.json').is_file()
        assert not (pending / 'response.json').exists()

    status = cli._dispatch(command)
    if scenario == 'wrong_stream_model':
        assert status['terminal']['reason'] == 'integrity_stop', status
        assert timeline == ['graph'] and len(lost_streams) == 1
        ledger = study_directory(root)
        assert not (ledger / 'turns' / '000000' / 'response.json').exists()
        settled = json.loads((ledger / 'settled' / 'reason-000000.json').read_text())
        assert Decimal(settled['usd']) == Decimal('0.30277632')
        return
    if scenario == 'stream_cancel':
        assert status['terminal']['reason'] == 'owner_cancelled', status
        assert timeline == ['graph', 'coordinate']
        assert not verify_study(root)['rounds']
        return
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
    assert second['lineage']['additional_ancestry'] == [first['candidate']]
    if direct and scenario == 'normal':
        outcomes = [json.loads(path.read_text()) for path in sorted(
            (study_directory(root) / 'turns').glob('*/outcome.json'))]
        issue = next(issue for row in outcomes for issue in row.get('validation_feedback', {}).get('issues', [])
                     if issue['code'] == 'unreachable_delta')
        assert issue['field'] == 'outcome.support_at_least'
        assert first['candidate'] in issue['message']
    first_commit = json.loads((study_directory(root) / 'rounds' / 'first' / 'plan.json').read_text())
    assert first_commit['plan']['intervention']['parent'] == baseline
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
        uncertain_first = scenario in ('reason_resume', 'stream_disconnect', 'stream_no_usage', 'stream_cancel', 'wrong_stream_model')
        if uncertain_first:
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
        first_received = int(uncertain_first)
        response = requests[first_received].with_name('response.json')
        retained = json.loads(response.read_text())
        response.write_text(json.dumps(retained | {'reasoning_content': 'tampered'}))
        with pytest.raises(JournalIntegrityError, match='verified provider cost receipt'):
            cli._dispatch(Namespace(action='verify', root=root))


class _DisconnectedStream(httpx.SyncByteStream):
    def __init__(self, first_frame):
        self.first_frame = first_frame

    def __iter__(self):
        yield self.first_frame
        raise httpx.RemoteProtocolError('Provider closed the response before terminal usage')


class _CancelDuringReasoning(httpx.SyncByteStream):
    def __init__(self, frames, cancellation):
        self.frames = frames
        self.cancellation = cancellation

    def __iter__(self):
        yield from self.frames[:2]
        self.cancellation.write_text('{"reason":"owner_cancelled"}')
        yield from self.frames[2:]


def _reasoning_frames(result):
    envelope = {'id': result['id'], 'model': result['model']}
    choice, = result['choices']
    message = choice['message']
    initial = {key: value for key, value in message.items() if key != 'tool_calls'}
    remaining = []
    if 'tool_calls' in message:
        initial['tool_calls'] = []
        for index, call in enumerate(message['tool_calls']):
            function = call['function']
            arguments = function['arguments']
            split = len(arguments) // 2
            initial['tool_calls'].append({**call, 'index': index, 'function': {
                'name': function['name'], 'arguments': arguments[:split]}})
            remaining.append({'index': index, 'function': {'arguments': arguments[split:]}})
    frames = [{**envelope, 'choices': [{'index': 0, 'delta': initial, 'finish_reason': None}]},
              {**envelope, 'choices': [{'index': 0, 'delta': {'tool_calls': remaining},
                                       'finish_reason': choice['finish_reason']}]}]
    if 'usage' in result:
        frames.append({**envelope, 'choices': [], 'usage': result['usage']})
    return [b': keep-alive\r\n\r\n', *(f'data: {json.dumps(frame)}\n\n'.encode() for frame in frames),
            b'data: [DONE]\n\n']


def _actions(*, reject_unreachable=False):
    first = intervention_plan() | {'run_seconds': 60, 'judge_calls': 8,
                                   'outcome': {'metric': 'graph_f1', 'support_at_least': 0.01, 'disconfirm_at_most': 0}}
    # The fixture's promoted comparator scores 1, so only non-regression or degradation is feasible.
    second = first | {'round_id': 'second',
                      'outcome': {'metric': 'graph_f1', 'support_at_least': 0, 'disconfirm_at_most': -0.01},
                      'intervention': {
        **first['intervention'], 'parent': 'baseline', 'comparator': 'incumbent',
        'additional_ancestry': ['candidate:first'],
        'parent_rationale': 'Isolate the competing mechanism from the original baseline.',
    }}
    invalid_thresholds = second | {'outcome': {'metric': 'graph_f1', 'support_at_least': 0.87,
                                                'disconfirm_at_most': -0.01}}
    rejected = [call('commit_round', **invalid_thresholds)] if reject_unreachable else []
    return [
        call('diagnose_development', case_id='v4_a0'),
        ProviderResponse(output={}, tool_calls=[{'type': 'function', 'function': {
            'name': 'check_capability', 'arguments': json.dumps({'name': 'sentence-transformers'}),
        }}]),
        call('commit_round', **first),
        call('implement_rsi', stage='implementation', round_id='first'),
        call('evaluate', round_id='first'),
        call('promote_candidate', round_id='first', rationale='Adopt this fixed-roster development improvement.'),
        *rejected,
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


@pytest.mark.parametrize('mode', ['baseline_retry', 'settled_handoff', 'coding_retry', 'coding_retry_failed'])
def test_production_recovery_reuses_baseline_and_continues_after_metered_truncation(
        tmp_path, monkeypatch, v4_archive, mode):
    settled_handoff = mode != 'baseline_retry'
    coding_retry = mode.startswith('coding_retry')
    retry_fails = mode == 'coding_retry_failed'
    old_root, new_root = tmp_path / 'original', tmp_path / 'replacement'
    custody, _, _ = v4_archive
    selection = SnapshotSelection(v4_development=('v4_a0',), rationale='Same original-qualified roster')
    snapshot = publish_snapshot(old_root, selection, v4_custody=custody)
    assert publish_snapshot(new_root, selection, v4_custody=custody) == snapshot
    template = _owner_grant(tmp_path)
    baseline = template.request.parent
    monkeypatch.setattr(rsi_contracts, 'HACKATHON_BASELINE', baseline)
    acceptance = tmp_path / 'acceptance.json'
    acceptance.write_text(json.dumps({key: test.model_dump(mode='json')
                                      for key, test in template.test_authority.acceptance.items()}))
    acceptance.chmod(0o600)
    env_file = tmp_path / 'trusted.env'
    env_file.write_text('DEEPSEEK_API_KEY=substituted-deepseek\n')
    env_file.chmod(0o600)
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    _stubs(monkeypatch)
    monkeypatch.setattr(cli, '_clean_checkout', lambda: None)
    live = LiveFixedPolicy(acceptance_file=acceptance, acceptance_sha256=checksum(acceptance.read_bytes()),
                           judge_calls_per_architecture=8, evaluation_seconds=60, max_rounds=2)
    policy = RsiStudyPolicy(mode='fixed', fixed_snapshot=snapshot.digest, repository=template.repository,
        baseline=baseline, baseline_tree=template.parent_tree, image=template.image,
        regression_tests=3, implementation_attempts=2, live=live,
        standing=StandingRequirements(graph_f1=0, evidence_adjusted_f1=0, maximum_unavailable=0))
    original = _authorization(old_root, policy, reasoning_profile=DIRECT_PROFILE, max_usd='35',
        deadline=None, dispatch_window_seconds=900, provider_limits=ProviderLimits(deepseek=35))
    experiment = intervention_plan() | {'run_seconds': 60, 'judge_calls': 8,
                                        'outcome': {'metric': 'graph_f1', 'support_at_least': 0,
                                                    'disconfirm_at_most': -0.01}}
    commit_and_finish = [call('commit_round', **experiment),
                         call('close_round', round_id='first', rationale='The substituted checkpoint is verified.'),
                         call('finish', reason='no_useful_action', interpretation='The comparison transport is omitted.')]
    justified_finish = call('finish', reason='no_useful_action',
                            interpretation='The only available comparison is an identical implementation.')
    actions = iter([justified_finish] if settled_handoff else commit_and_finish)
    graph_calls, judge_requests, reasoning_calls = [], [], []
    old_stage = True
    final_stage = False
    replayed_corrections = []
    coding_dispatches = []
    retrying = False
    decision_phase = False

    def deepseek(request):
        body = json.loads(request.content)
        if body.get('reasoning_effort') == 'high':
            assert not old_stage
            payload = json.loads(body['messages'][-1]['content'])['documentary_input']
            key = f'coordinator-{len(reasoning_calls)}'
            if not body.get('tools'):
                answer = {'hypotheses': [], 'limitation': 'The one fixture history does not identify a cause.'}
                message = {'content': json.dumps(answer)}
            else:
                state = payload['study_status']['rsi']
                assert state['fixed_baseline']['state'] == 'complete'
                assert str(old_root) not in str(body) and recovery.source_assessment not in str(body)
                assert isinstance(state['baseline_failure_profile']['groups'], list)
                if decision_phase:
                    offered = {tool['function']['name'] for tool in body['tools']}
                    assert {'inspect_continuation', 'commit_round', 'select_retained_intervention'} <= offered
                    assert not offered.intersection({'implement_rsi', 'commission', 'evaluate', 'inspect_history'})
                    assert state['continuation']['completed_round'] == 'first'
                    assert state['continuation']['completed_result']['treatment']['run_id'] == completed_run
                    assert str(recovery_root) not in str(body) and str(final_root) not in str(body)
                if retrying:
                    assert 'commit_round' not in {item['function']['name'] for item in body['tools']}
                    active = payload['active_round_plans']
                    if active:
                        assert active[0] == source_precommitment['plan']
                        assert 'finish' not in {item['function']['name'] for item in body['tools']}
                    assert state['recovery']['round_id'] == 'first'
                reply = next(actions)
                tool_calls = [dict(tool, id=f'{key}-{i}') for i, tool in enumerate(reply.tool_calls)]
                name = tool_calls[0]['function']['name']
                if final_stage:
                    assert str(new_root) not in str(body)
                    offered = {item['function']['name'] for item in body['tools']}
                    assert 'commit_round' in offered
                    previous = payload['last_tool_result']
                    if previous.get('validation_feedback', {}).get('issues', [{}])[0].get('code') == 'multiple_tool_calls':
                        prior = body['messages'][-4]
                        assert [msg['tool_call_id'] for msg in body['messages'][-3:-1]] == [
                            tool['id'] for tool in prior['tool_calls']]
                        assert all('None ran' in msg['content'] for msg in body['messages'][-3:-1])
                        replayed_corrections.append('batch')
                    if previous.get('validation_feedback', {}).get('issues', [{}])[0].get('code') == 'unknown_application_path':
                        assert body['messages'][-2]['role'] == 'tool'
                        assert 'application_paths' in body['messages'][-2]['content']
                        replayed_corrections.append('path')
                    if name == 'commit_round':
                        assert payload['progress']['turns_since_experimental_advance'] == 14
                        assert payload['progress']['new_empirical_observations'] == 1
                        assert 'private_client_graph/candidate.py' in payload['brief']['application_paths']
                reasoning_calls.append(name)
                message = {'reasoning_content': 'Fixture', 'tool_calls': tool_calls}
            frames = _reasoning_frames({'id': key, 'model': body['model'],
                'choices': [{'finish_reason': 'tool_calls' if body.get('tools') else 'stop', 'message': message}],
                'usage': {'prompt_tokens': 100, 'completion_tokens': 20}})
            return httpx.Response(200, content=b''.join(frames), headers={'content-type': 'text/event-stream'})
        assert not decision_phase, 'The checkpoint dispatched outside reasoning'
        if body.get('stream'):
            coding_dispatches.append(body)
            packet = {'model': body['model'], 'choices': [],
                      'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}
            return httpx.Response(200, content=f'data: {json.dumps(packet)}\n\ndata: [DONE]\n\n')
        if body.get('response_format') == {'type': 'json_object'}:
            assert not final_stage or retrying, 'Settled baseline handoff must dispatch no new judgments'
            packet = json.loads(body['messages'][1]['content'])
            judge_requests.append(packet)
            response = _response(packet)
            if len(judge_requests) == (2 if old_stage else 3):
                completion = response.json()
                completion['choices'][0]['finish_reason'] = 'length'
                return httpx.Response(200, json=completion)
            return response
        assert not final_stage or retrying, 'Settled baseline handoff must dispatch no new graphs'
        return httpx.Response(200, json={'model': body['model'], 'choices': [],
                              'usage': {'prompt_tokens': 20, 'completion_tokens': 10}})

    def graph(repository, runtime, sources, model, limit, deadline, completion):
        graph_calls.append(runtime.candidate)
        body = {'model': model, 'messages': [{'role': 'user', 'content': 'Bound documentary input.'}]}
        reply = completion(body)
        rows = _candidate_rows()
        rows.append(rows[0] | {'source_id': 'appointment', 'supporting_text': 'Marta Bell accepted'})
        return Observation(sources_sha256=value_digest([source.model_dump(mode='json') for source in sources]),
            prediction=SourcedExtractionResult.model_validate({'relationships': rows}), outcome='scored',
            exchanges=(Exchange(request=body, response=reply, disposition='substituted'),))

    def legacy_transport(error, api_key):
        if old_stage:
            raise error
        return _truncated_json_response(error, api_key)

    monkeypatch.setattr('private_client_graph.research.provider._truncated_json_response', legacy_transport)
    monkeypatch.setattr(cli.httpx, 'HTTPTransport', lambda **_: httpx.MockTransport(deepseek))
    monkeypatch.setattr(rsi_live_graphs, 'execute', graph)
    old_status = cli._dispatch(Namespace(action='run', root=old_root, env_file=env_file))
    assert old_status['terminal']['reason'] == 'baseline_evaluation_failed'
    assert 'Unclassified local client' in old_status['terminal']['interpretation']
    assert len(graph_calls) == 1 and len(judge_requests) == 2 and not reasoning_calls
    old_replay = verify_study(old_root)
    run = old_replay['fixed_baseline']['run_id']
    assessment, digest, _ = open_plan(old_root / 'v5-evidence' / run)
    assert len(assessment.payable) > 2
    original_directory = study_directory(old_root)
    terminal = original_directory / 'terminal.json'
    graph_path = original_directory / 'fixed-baseline' / 'baseline-run.json'
    recovery = BaselineRecovery(source_root=old_root, destination_root=new_root,
        source_grant=original.digest, source_run=run, source_publication=json.loads(graph_path.read_text())['publication'],
        source_assessment=digest, source_receipts=source_receipt_digest(old_root / 'v5-evidence' / run),
        source_result=checksum((old_root / run / 'v5-report.json').read_bytes()),
        source_terminal=checksum(terminal.read_bytes()), reused_judgments=1, payable_judgments=len(assessment.payable) - 1)
    original_balance = available(old_root, original)
    replacement_policy = policy.model_copy(update={'live': live.model_copy(update={'baseline_recovery': recovery})})
    spec = original.spec.model_copy(update={'rsi_study': replacement_policy, 'dispatch_window_seconds': 800,
        'attempts': original_balance.attempts, 'max_usd': original_balance.usd,
        'provider_limits': provider_available(old_root, original)})

    with pytest.raises(JournalIntegrityError, match='separate owner-only source'):
        authorize_study(old_root, spec, approved_digest=preview_study(spec).digest, approval_reference='fixture')
    bad = spec.model_copy(update={'max_usd': original_balance.usd + Decimal('0.01')})
    with pytest.raises(JournalIntegrityError, match='unused original study authority'):
        authorize_study(new_root, bad, approved_digest=preview_study(bad).digest, approval_reference='fixture')
    wrong_inventory = recovery.model_copy(update={'source_receipts': '0' * 64})
    wrong_live = live.model_copy(update={'baseline_recovery': wrong_inventory})
    wrong_spec = spec.model_copy(update={'rsi_study': policy.model_copy(update={'live': wrong_live})})
    with pytest.raises(JournalIntegrityError, match='approved recovery inventory'):
        authorize_study(new_root, wrong_spec, approved_digest=preview_study(wrong_spec).digest,
                        approval_reference='fixture')
    replacement = preview_study(spec)
    assert authorize_study(new_root, spec, approved_digest=replacement.digest,
                           approval_reference='fixture') == replacement
    assert authorize_study(new_root, spec, approved_digest=replacement.digest,
                           approval_reference='fixture') == replacement
    duplicate_root = tmp_path / 'second-replacement'
    publish_snapshot(duplicate_root, selection, v4_custody=custody)
    duplicate_live = replacement_policy.live.model_copy(update={
        'baseline_recovery': recovery.model_copy(update={'destination_root': duplicate_root}),
    })
    duplicate = spec.model_copy(update={'rsi_study': policy.model_copy(update={'live': duplicate_live})})
    with pytest.raises(JournalIntegrityError, match='already belongs to another replacement'):
        authorize_study(duplicate_root, duplicate, approved_digest=preview_study(duplicate).digest,
                        approval_reference='fixture')
    with pytest.raises(ValueError, match='cancelled or closed'):
        run_authorized_evaluation(old_root, run, 'substituted-deepseek')
    old_stage = False

    status = cli._dispatch(Namespace(action='run', root=new_root, env_file=env_file))
    assert status['terminal']['reason'] == 'no_useful_action', status
    assert reasoning_calls == (['finish'] if settled_handoff else ['commit_round', 'close_round', 'finish'])
    assert graph_calls == [baseline]
    assert len(judge_requests) == 2 + recovery.payable_judgments
    assert judge_requests[1] == judge_requests[2] and judge_requests[0] not in judge_requests[2:]
    result = verify_study(new_root)
    new_baseline = result['fixed_baseline']
    assert new_baseline['graph_f1'] == old_replay['fixed_baseline']['graph_f1']
    assert new_baseline['evidence_state'] == 'complete_with_failures'
    assert new_baseline['operations']['attempts'] == recovery.payable_judgments
    binding = new_baseline['operations']['protected_rsi_graph']
    assert read_rsi_publication(new_root, binding).baseline_recovery == recovery
    resumed, _, _ = open_plan(new_root / 'v5-evidence' / new_baseline['run_id'])
    sealed, = resumed.reused.values()
    assert sealed.origin_run == run and sealed.origin_plan_sha256 == digest
    assert verify_study(old_root) == old_replay
    for candidate, trusted in ((new_root, result), (old_root, old_replay)):
        assert cli._dispatch(Namespace(action='verify', root=candidate)) == trusted


    if settled_handoff:
        assert not result['rounds'] and not status['rsi']['candidates']
        final_root = tmp_path / 'settled-handoff'
        assert publish_snapshot(final_root, selection, v4_custody=custody) == snapshot
        source_dir = study_directory(new_root)
        source_run = new_baseline['run_id']
        source_assessment = new_root / 'v5-evidence' / source_run
        elapsed, closing_receipt = settled_source_clock(new_root)
        clock = BaselineSourceClock(elapsed_seconds=max(elapsed, 2), final_reason_completion=closing_receipt)
        source_terminal = source_dir / 'terminal.json'
        carried = BaselineRecovery(source_root=new_root, destination_root=final_root,
            source_grant=replacement.digest, source_run=source_run, source_publication=binding,
            source_assessment=open_plan(source_assessment)[1], source_receipts=source_receipt_digest(source_assessment),
            source_result=checksum((new_root / source_run / 'v5-report.json').read_bytes()),
            source_terminal=checksum(source_terminal.read_bytes()), source_clock=clock,
            reused_judgments=len(resumed.comparisons) - 1, payable_judgments=0, carried_judgments=1)
        remaining = available(new_root, replacement)
        final_policy = policy.model_copy(update={'live': live.model_copy(update={'baseline_recovery': carried})})
        next_spec = spec.model_copy(update={'rsi_study': final_policy, 'dispatch_window_seconds': 750,
            'attempts': remaining.attempts, 'max_usd': remaining.usd,
            'provider_limits': provider_available(new_root, replacement)})
        excess_time = next_spec.model_copy(update={'dispatch_window_seconds': spec.dispatch_window_seconds})
        stamp = source_terminal.stat()
        os.utime(source_terminal, (stamp.st_atime, stamp.st_mtime - 3600))
        try:
            with pytest.raises(JournalIntegrityError, match='remaining dispatch window'):
                authorize_study(final_root, excess_time, approved_digest=preview_study(excess_time).digest,
                                approval_reference='fixture')
            authorize_study(final_root, next_spec, approved_digest=preview_study(next_spec).digest,
                            approval_reference='fixture')
        finally:
            os.utime(source_terminal, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        doc = call('inspect_document', path='private_client_graph/candidate.py', candidate='baseline')
        second_doc = call('inspect_document', path='private_client_graph/candidate.py', candidate='baseline', line=2)
        bad_path = call('inspect_document', path='private_client_graph/unavailable.py', candidate='baseline')
        multi = ProviderResponse(output={}, tool_calls=[*doc.tool_calls, *second_doc.tool_calls])
        case = call('inspect_fixed_case', case_id='v4_a0')
        source = call('inspect_fixed_case', case_id='v4_a0', source_id='terms')
        diagnostic = call('diagnose_development', case_id='v4_a0')
        source_actions = commit_and_finish
        if coding_retry:
            from private_client_graph.research.artifacts import BudgetExceeded
            from private_client_graph.rsi import implementation
            from private_client_graph.rsi.contracts import ProcessResult
            from private_client_graph.rsi.opencode import CodingRun

            _stubs(monkeypatch, edits={})

            def stop_at_context(sandbox, request, fixtures, deadline, live):
                body = {'model': 'deepseek-v4-pro', 'messages': [{'role': 'user', 'content': 'x' * 36_000}]}
                with pytest.raises(BudgetExceeded, match='text and framing envelope') as denied:
                    live(body, deadline)
                return CodingRun([ProcessResult(exit_code=None, output='')], [], ['failed-fixture'],
                                 [{'body': body, 'permitted': False, 'denial': str(denied.value)}])

            monkeypatch.setattr(implementation, 'run_opencode', stop_at_context)
            source_actions = [commit_and_finish[0], call('implement_rsi', stage='implementation', round_id='first'),
                              *commit_and_finish[1:]]
        actions = iter([multi, multi, doc, second_doc, bad_path, multi, bad_path, multi, multi, multi,
                        case, source, diagnostic, case, *source_actions])
        final_stage = True
        final_status = cli._dispatch(Namespace(action='run', root=final_root, env_file=env_file))
        final_result = cli._dispatch(Namespace(action='verify', root=final_root))
        assert final_status['terminal']['reason'] == 'no_useful_action'
        assert final_result['rounds']['first']['reason'] == 'The substituted checkpoint is verified.'
        assert replayed_corrections.count('batch') == 6 and replayed_corrections.count('path') == 2
        final_baseline = final_result['fixed_baseline']
        assert final_baseline['evidence_state'] == new_baseline['evidence_state']
        assert final_baseline['evidence_adjusted_f1'] == new_baseline['evidence_adjusted_f1']
        assert final_baseline['graph_f1'] == new_baseline['graph_f1']
        assert final_baseline['operations']['attempts'] == 0
        assert len(judge_requests) == 2 + recovery.payable_judgments and graph_calls == [baseline]
        final_evidence, _, _ = open_plan(final_root / 'v5-evidence' / final_baseline['run_id'])
        assert len(final_evidence.carried_failures) == 1 and len(final_evidence.reused) == carried.reused_judgments
        assert verify_study(new_root) == result
        if not coding_retry:
            return

        recovery_root = tmp_path / 'coding-retry'
        assert publish_snapshot(recovery_root, selection, v4_custody=custody) == snapshot
        directory = study_directory(final_root)
        source_round = directory / 'rounds' / 'first'
        source_precommitment = json.loads((source_round / 'plan.json').read_text())
        failed = final_result['rsi_implementations']['rsi-live-implementation-first']['implementation']
        assert failed['disposition'] == 'harness_failed' and failed.get('trusted_tests') is None
        retry = UntestedRound(round_id='first', precommitment=source_precommitment['digest'],
                              failed_implementation=failed['commitment'])
        source_run = final_baseline['run_id']
        source_assessment = final_root / 'v5-evidence' / source_run
        elapsed, final_receipt = settled_source_clock(final_root)
        transfer = BaselineRecovery(source_root=final_root, destination_root=recovery_root,
            source_grant=final_status['study'], source_run=source_run,
            source_publication=final_baseline['operations']['protected_rsi_graph'],
            source_assessment=open_plan(source_assessment)[1], source_receipts=source_receipt_digest(source_assessment),
            source_result=checksum((final_root / source_run / 'v5-report.json').read_bytes()),
            source_terminal=checksum((directory / 'terminal.json').read_bytes()),
            source_clock=BaselineSourceClock(elapsed_seconds=elapsed, final_reason_completion=final_receipt),
            reused_judgments=carried.reused_judgments, carried_judgments=1, payable_judgments=0)
        final_owner = preview_study(next_spec)
        remaining = available(final_root, final_owner)
        retry_live = live.model_copy(update={'baseline_recovery': transfer, 'max_rounds': 1,
                                            'retry_untested_round': retry})
        retry_spec = next_spec.model_copy(update={'rsi_study': policy.model_copy(update={
            'live': retry_live, 'coding_profile': 'compacting-v1'}),
            'attempts': remaining.attempts, 'max_usd': remaining.usd, 'dispatch_window_seconds': 700,
            'provider_limits': provider_available(final_root, final_owner)})
        invalid_live = retry_live.model_copy(update={
            'retry_untested_round': retry.model_copy(update={'precommitment': '0' * 64})})
        invalid = retry_spec.model_copy(update={'rsi_study': retry_spec.rsi_study.model_copy(update={'live': invalid_live})})
        with pytest.raises(JournalIntegrityError, match='closed, unchanged and untested'):
            authorize_study(recovery_root, invalid, approved_digest=preview_study(invalid).digest, approval_reference='fixture')
        authorize_study(recovery_root, retry_spec, approved_digest=preview_study(retry_spec).digest, approval_reference='fixture')
        _stubs(monkeypatch, acceptance=not retry_fails)
        settlement_action = (call('close_round', round_id='first', rationale='Trusted acceptance failed.')
                             if retry_fails else call('evaluate', round_id='first'))
        actions = iter([call('implement_rsi', stage='implementation', round_id='first'), settlement_action,
                        call('finish', reason='no_useful_action', interpretation='The authorized comparison is settled.')])
        retrying = True
        final_stage = False
        completed = cli._dispatch(Namespace(action='run', root=recovery_root, env_file=env_file))
        verified = cli._dispatch(Namespace(action='verify', root=recovery_root))
        assert completed['terminal']['rounds'] == ['first']
        retry_result = verified['rounds']['first']
        admission = verified['rsi_implementations']['rsi-live-implementation-first']['implementation']
        if retry_fails:
            assert retry_result['hypothesis_disposition'] == 'untested'
            assert retry_result['implementation_status'] == 'admission_failed' and graph_calls == [baseline]
            assert admission['disposition'] == 'tests_failed'
        else:
            assert retry_result['precommitment'] == retry.precommitment and admission['disposition'] == 'passed'
            assert graph_calls[0] == baseline and len(graph_calls) == 2 and graph_calls[1] != baseline
        assert len(coding_dispatches) == 1 and coding_dispatches[0]['max_tokens'] == 8192
        assert verified['fixed_baseline']['operations']['attempts'] == 0
        settlement = study_directory(recovery_root) / 'settled' / 'rsi-live-implementation-first.json'
        assert json.loads(settlement.read_text()) == implementation_budget(1, 'compacting-v1').model_dump(mode='json')
        assert verify_study(final_root) == final_result
        if retry_fails:
            return

        next_root = tmp_path / 'recursive-decision'
        assert publish_snapshot(next_root, selection, v4_custody=custody) == snapshot
        history = continuation_history(recovery_root)
        assert len(history['cases']) == 1 and history['observations']
        assert history['rounds']['first']['original_implementation']['disposition'] == 'harness_failed'
        completed_run = history['rounds']['first']['completed_recovery']['treatment']['run_id']
        decision = DecisionContinuation(history_sha256=value_digest(history), reasoning_calls=5)
        comparison_baseline = verified['fixed_baseline']
        baseline_run = comparison_baseline['run_id']
        assessment = recovery_root / 'v5-evidence' / baseline_run
        elapsed, final_receipt = settled_source_clock(recovery_root)
        recovery_dir = study_directory(recovery_root)
        continuation = BaselineRecovery(source_root=recovery_root, destination_root=next_root,
            source_grant=completed['study'], source_run=baseline_run,
            source_publication=comparison_baseline['operations']['protected_rsi_graph'],
            source_assessment=open_plan(assessment)[1], source_receipts=source_receipt_digest(assessment),
            source_result=checksum((recovery_root / baseline_run / 'v5-report.json').read_bytes()),
            source_terminal=checksum((recovery_dir / 'terminal.json').read_bytes()),
            source_clock=BaselineSourceClock(elapsed_seconds=elapsed, final_reason_completion=final_receipt),
            reused_judgments=transfer.reused_judgments, carried_judgments=1, payable_judgments=0)
        retry_owner = preview_study(retry_spec)
        rest = available(recovery_root, retry_owner)
        successor = retry_spec.model_copy(update={
            'attempts': rest.attempts, 'max_usd': rest.usd, 'dispatch_window_seconds': 600,
            'provider_limits': provider_available(recovery_root, retry_owner),
            'rsi_study': retry_spec.rsi_study.model_copy(update={'live': live.model_copy(update={
                'baseline_recovery': continuation, 'max_rounds': 1, 'decision_continuation': decision})}),
        })
        proposed = preview_study(successor)
        authorize_study(next_root, successor, approved_digest=proposed.digest, approval_reference='fixture')
        new_plan = experiment | {'round_id': 'next'}
        actions = iter([call('inspect_continuation', section='case', reference='v4_a0'),
                        call('commit_round', **new_plan)])
        retrying = False
        decision_phase = True
        checkpoint = cli._dispatch(Namespace(action='run', root=next_root, env_file=env_file))
        assert checkpoint['terminal']['reason'] == 'decision_recorded'
        assert checkpoint['rounds'] == [] and checkpoint['budget']['attempts_used'] == 2
        recorded = verify_study(next_root)['recursive_decision']
        assert recorded['supporting_comparison_turns'] == [0]
        assert recorded['proposal']['proposal']['plan']['round_id'] == 'next'
        assert verify_study(recovery_root) == verified


def test_recursive_selection_preserves_the_untested_commitment(tmp_path):
    from private_client_graph.research.coordinator.rsi_continuation import (
        SelectRetainedIntervention, record_next_decision,
    )
    from private_client_graph.research.coordinator.notebook import Notebook

    turns = tmp_path / 'turns'
    read = turns / '000000'
    read.mkdir(parents=True)
    (read / 'outcome.json').write_text(json.dumps({
        'status': 'accepted', 'tool': 'inspect_continuation',
        'arguments': {'section': 'case', 'reference': 'v4_a0'},
        'result': {'section': 'case', 'reference': 'v4_a0', 'observation': {'treatment': 'fixture'}},
    }))
    digest = 'a' * 64
    history = {'completed_round': 'tested', 'rounds': {
        'tested': {'precommitment': 'b' * 64},
        'untested': {'precommitment': digest, 'original_disposition': {'verdict': 'inconclusive'}},
    }}
    decision = DecisionContinuation(history_sha256=value_digest(history), reasoning_calls=3)
    study = SimpleNamespace(
        plan=SimpleNamespace(spec=SimpleNamespace(rsi_study=SimpleNamespace(
            live=SimpleNamespace(decision_continuation=decision)))),
        directory=tmp_path, inherited_research=history,
    )
    rationale = 'The prior contrast lost coverage. A different retained mechanism remains untested.'
    notebook = Notebook(tmp_path)
    with pytest.raises(ValueError, match='evaluated round cannot be recovered'):
        record_next_decision(study, turns / '000001', notebook,
                             SelectRetainedIntervention(round_id='tested', rationale=rationale))
    selected = record_next_decision(study, turns / '000001', notebook,
                                   SelectRetainedIntervention(round_id='untested', rationale=rationale))
    assert selected['proposal']['precommitment'] == digest
    assert selected['supporting_comparison_turns'] == [0]
    assert not (tmp_path / 'rounds').exists()
