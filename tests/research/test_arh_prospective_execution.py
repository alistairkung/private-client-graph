"""Rehearse the prospective grant through the Coordinator CLI with fixture transports."""

from collections import Counter
from itertools import count
import json
import socket
import sys

import httpx2
import pytest
import yaml

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.coordinator import __main__ as cli, study
from private_client_graph.research.coordinator.authority import Budget, CapacityError, REPOSITORY, reserve_capacity
from private_client_graph.research.coordinator.standalone_completion import StandaloneCompletion
from private_client_graph.research.coordinator.standalone_execution import PriorStandaloneCase
from private_client_graph.research.retained_inputs import value_digest
from test_coordinator_precommitment import _substitute_checkpoint_openrouter, call, plan_call
from test_standalone_coordinator_lifecycle import HISTORIES, direct_graph_reply, sandboxed_reply
from test_standalone_decoy_execution import (
    _cancel_unpublished_submission, _run_with_interrupted_publications, _scientific_payload,
)

PROTOCOLS = REPOSITORY / 'research/protocols'
CHECKPOINT = PROTOCOLS / 'benchmark-v5-arh-prospective-precommitment.yml'
EXECUTION = PROTOCOLS / 'benchmark-v5-arh-prospective-execution.example.yml'
ROUND_ID = 'prospective-superseding-instruments'
STOP_RULE = 'A zero pruning opportunity in either control makes the mechanism contrast inconclusive.'
INTERPRETATION = 'Canonical performance supports the architecture. Zero control opportunity leaves the mechanism inconclusive.'


@pytest.fixture
def execute(monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail('The substituted CLI attempted a network connection')

    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket.socket, 'connect_ex', forbidden)
    monkeypatch.setattr(cli, '_clean_checkout', lambda: None)
    monkeypatch.setattr(cli, '_provider_keys', lambda _: ('fixture-router', 'fixture-direct'))

    def run(root, *args):
        monkeypatch.setattr(sys, 'argv', ['coordinator', '--root', str(root), *map(str, args)])
        cli.main()
        return json.loads(capsys.readouterr().out)

    return run


def _authorize(execute, root, spec):
    frozen = execute(root, 'preflight', spec)
    assert not root.exists()
    assert execute(root, 'authorize', spec, '--approve-digest', frozen['digest'],
                   '--approval-reference', 'Provider-free fixture only') == frozen
    return frozen


@pytest.fixture
def admission(tmp_path, execute, monkeypatch):
    root = tmp_path / 'checkpoint'
    plan = plan_call(round_id=ROUND_ID, stopping_rule=STOP_RULE, judge_calls=12, run_seconds=1800,
                     graph_checkpoint_attempts=4)
    calls = _substitute_checkpoint_openrouter(monkeypatch, [plan])
    frozen = _authorize(execute, root, CHECKPOINT)
    assert execute(root, 'run')['terminal']['reason'] == 'precommitment_recorded'
    replay = execute(root, 'verify')['precommitment']
    assert len(calls) == 1 and replay['scientific_review'] == 'pending'
    review = tmp_path / 'independent-review.json'
    review.write_text(json.dumps({
        'checkpoint_grant': frozen['digest'], 'precommitment': replay['digest'], 'decision': 'approved',
        'reviewer': 'Independent fixture reviewer',
        'rationale': 'The controls preserve the operative role and cutoff. Zero opportunity prevents a mechanism claim.',
    }))
    spec = yaml.safe_load(EXECUTION.read_text())
    spec['standalone_execution'].update(
        precommitment=replay['digest'], independent_review=checksum(review.read_bytes()),
        prospective={'checkpoint_root': str(root), 'checkpoint_grant': frozen['digest'], 'review': str(review)},
    )
    return spec, replay['plan'], review


def test_expanded_cli_spends_only_reasoning_and_protects_last_five_turns(tmp_path, execute, monkeypatch):
    root = tmp_path / 'checkpoint'
    invalid = call('commission', cohort='unavailable')
    calls = _substitute_checkpoint_openrouter(monkeypatch, [invalid] * 29 + [plan_call()])
    frozen = _authorize(execute, root, CHECKPOINT)
    assert frozen['operations'] == ['coordinator_reasoning']
    assert frozen['case_path']['attempts'] == 0
    for kind in ('case', 'evaluation'):
        with pytest.raises(CapacityError, match='reasoning only'):
            reserve_capacity(root, 'denied', 'fixture', Budget(attempts=1), kind=kind)
    status = execute(root, 'run')
    assert status['terminal']['reason'] == 'precommitment_recorded'
    assert status['budget']['attempts_used'] == len(calls) == 30
    assert {tool['function']['name'] for tool in calls[24]['tools']} > {'commit_round', 'finish'}
    assert all({tool['function']['name'] for tool in packet['tools']} == {'commit_round', 'finish'} for packet in calls[25:])
    assert execute(root, 'verify')['rounds'] == {}


def test_prospective_admission_rejects_changed_review_or_commitment(tmp_path, admission, execute, capsys):
    spec, authored, review = admission
    path = tmp_path / 'execution.yml'
    root = tmp_path / 'execution'
    review.write_text(review.read_text() + '\n')
    path.write_text(yaml.safe_dump(spec))
    with pytest.raises(SystemExit, match='2'):
        execute(root, 'preflight', path)
    assert 'review differs' in capsys.readouterr().err
    spec['standalone_execution']['independent_review'] = checksum(review.read_bytes())
    spec['standalone_execution']['precommitment'] = '0' * 64
    path.write_text(yaml.safe_dump(spec))
    with pytest.raises(SystemExit, match='2'):
        execute(root, 'preflight', path)
    assert 'different checkpoint or commitment' in capsys.readouterr().err
    assert not root.exists()


def test_historical_continuations_refuse_a_prospective_donor(tmp_path, admission, execute):
    spec, _, _ = admission
    path, root = tmp_path / 'execution.yml', tmp_path / 'execution'
    path.write_text(yaml.safe_dump(spec))
    prospective = _authorize(execute, root, path)
    fingerprint = '0' * 64
    source = dict(source_root=root, case_id='fixture', result_digest=fingerprint,
                  admission_digest=fingerprint, documentary_digest=fingerprint)
    prior = PriorStandaloneCase(admission=source, original_grant=prospective['digest'],
                               original_terminal=fingerprint, original_slot='fixture')
    with pytest.raises(JournalIntegrityError, match='original standalone grant'):
        prior.verify()
    completion = StandaloneCompletion(
        source_root=root, source_grant=prospective['digest'], source_terminal=fingerprint,
        control_slot='control', control_draft_digest=fingerprint,
        enrollments=[dict(slot=f'slot-{index}', admission=source, eligibility_digest=fingerprint)
                     for index in range(3)],
    )
    with pytest.raises(JournalIntegrityError, match='prior standalone grant'):
        completion.verify()


def _tool_reply(body, wire, authored):
    if 'study_status' not in wire:
        return call('accept', rationale='The independent synthetic documents support qualification.')
    assert body['model'] == 'openai/gpt-5.5'
    assert wire['retained_experiment'] == authored
    decision = wire['current_study_decision']
    offered = {tool['function']['name'] for tool in body['tools']}
    assert 'commit_round' not in offered
    if 'assess_case' in offered:
        packet, = decision['eligibility_packets']
        sources = packet['sources'][:2]
        return call('assess_case', eligible=True, rationale='The frozen operative Sources meet the admitted cohort.',
                    evidence=[{'source_id': source['id'], 'quote': source['text']} for source in sources])
    if 'commission' in offered:
        index = len(decision['cases'])
        cohort = authored['cohorts'][int(index >= 2)]['name']
        scope = {'cohort': cohort} if len(decision['commissionable_cohorts']) > 1 else {}
        return call('commission', **scope, brief=f'Fixture history {list(HISTORIES)[index]}')
    if 'await_case' in offered:
        return call('await_case')
    if 'evaluate' in offered:
        return call('evaluate')
    assert 'finish' in offered
    assert decision['paired_result']['scientific_result']['status'] == 'requires_scientific_interpretation'
    return call('finish', reason='objective_achieved', interpretation=INTERPRETATION)


def _substitute_execution(monkeypatch, authored):
    serial = count(1)
    events, case_stages = [], []
    history = ''
    corrected = set()

    def respond(request, body, proposal, provider=None):
        is_tool = hasattr(proposal, 'tool_calls')
        message = {'content': '', 'tool_calls': proposal.tool_calls} if is_tool else {'content': json.dumps(proposal)}
        data = {'id': f'prospective-fixture-{next(serial)}', 'model': body['model'],
                'object': 'chat.completion', 'created': 1,
                'choices': [{'index': 0, 'finish_reason': 'tool_calls' if is_tool else 'stop', 'message': {'role': 'assistant', **message}}],
                'usage': {'prompt_tokens': 300, 'completion_tokens': 60, 'total_tokens': 360,
                          'prompt_cache_hit_tokens': 0}}
        if provider:
            data['provider'] = provider
            data['usage']['cost'] = '0.001'
        return httpx2.Response(200, request=request, json=data)

    def openrouter(url, **kwargs):
        nonlocal history
        body = kwargs['json']
        route, = body['provider']['only']
        raw = json.loads(body['messages'][1]['content'])
        wire = raw['documentary_input']
        assert not body['provider']['allow_fallbacks']
        if 'tools' in body:
            proposal = _tool_reply(body, wire, authored)
            if 'study_status' in wire:
                events.append(proposal.tool_calls[0]['function']['name'])
            else:
                case_stages.append('reflect')
        else:
            schema = body['response_format'].get('json_schema', {})
            stage = schema['name'].removeprefix('pcg_case_') if schema else raw['required_json_schema']['title']
            if stage == 'design':
                history = wire['documentary_brief'].split()[-1]
            case_stages.append(stage)
            if body['model'] == 'openai/gpt-6.1-terra':
                assert route == 'openai' and body['response_format']['type'] == 'json_schema'
                properties = schema['schema']['properties']
                if 'action' in properties:
                    source = next(row for row in wire['original_input']['sources'] if row['id'] == 'deed')
                    corrected.add(history)
                    proposal = {'reflection': 'Use the original Source boundaries.',
                                'action': {'tool': 'correct_quotations', 'edits': [{
                                    'path': ['relationships', 0, 'routes', 0, 'members', 0],
                                    'selection': {'source_id': 'deed', 'start': 0, 'end': len(source['text'])},
                                }]}}
                    return respond(httpx2.Request('POST', url), body, proposal, route)
            proposal = sandboxed_reply(history, wire, stage)
            if stage == 'review' and body['model'] == 'openai/gpt-6.1-terra' and history not in corrected:
                proposal['relationships'][0]['routes'][0]['members'][0]['quote'] = 'Invalid quotation.'
        return respond(httpx2.Request('POST', url), body, proposal, route.removesuffix('/fp8'))

    def deepseek(_client, request, **kwargs):
        body = json.loads(request.content)
        events.append('graph_dispatch')
        return respond(request, body, direct_graph_reply(body))

    monkeypatch.setattr(httpx2, 'post', openrouter)
    monkeypatch.setattr(httpx2.Client, 'send', deepseek)
    return events, case_stages, corrected


def test_prospective_cli_native_parity_and_resume(tmp_path, admission, execute, monkeypatch):
    spec, authored, _ = admission
    reports = {}
    dispatch_case = study.dispatch_case

    def dispatch_completed_case(*args, **kwargs):
        # Model a Case that has reached native terminal state before graph advance.
        future = dispatch_case(*args, **kwargs)
        future.result(timeout=30)
        return future

    for runner in ('native', 'langgraph'):
        path, root = tmp_path / f'{runner}.yml', tmp_path / runner
        path.write_text(yaml.safe_dump(spec | {'arh_runner': runner}))
        frozen = _authorize(execute, root, path)
        assert frozen['admitted_round'] == authored
        assert frozen['case_path'] == {'attempts': 115, 'usd': '23.132160',
                                       'input_tokens': 7536640, 'output_tokens': 1576960}
        events, stages, corrected = _substitute_execution(monkeypatch, authored)
        if runner == 'langgraph':
            with monkeypatch.context() as ready_case:
                ready_case.setattr(study, 'dispatch_case', dispatch_completed_case)
                status = _run_with_interrupted_publications(root, monkeypatch, fresh_cases=4)
        else:
            status = execute(root, 'run')
        assert status['terminal']['reason'] == 'objective_achieved'
        assert status['terminal']['interpretation'] == INTERPRETATION
        assert corrected == set(HISTORIES) and stages.count('adjudicate') == 4
        assert events.count('graph_dispatch') == 12
        before_replay = list(events), list(stages)
        replay = execute(root, 'verify')
        assert (events, stages) == before_replay
        (result,) = replay['rounds'].values()
        assert result['verdict'] == 'supports'
        assert result['precommitment'] == value_digest(authored)
        assert result['comparison']['right']['operations']['upstream_run_id'] == result['baseline']
        assert len(result['scientific_result']['histories']) == 4
        assert sorted(map(len, result['cohorts'].values())) == [2, 2]
        assert replay['status']['terminal'] == status['terminal']
        directory = study.study_directory(root)
        holds = {path.stem: read_record(path) for path in (directory / 'capacity').glob('*.json')}
        for label in ('baseline', 'treatment'):
            binding = read_record(directory / 'rounds' / ROUND_ID / f'{label}-run.json')
            assert binding['operation'] == value_digest([frozen['digest'], ROUND_ID, label])[:32]
        first_case = max((row for row in holds.values() if row['kind'] == 'case'), key=lambda row: row['protected']['attempts'])
        assert first_case['protected_providers'] == {'openrouter': '151.572480', 'deepseek': '4.6531584'}
        usage = Counter()
        for path in (directory / 'settled').glob('*.json'):
            usage[holds[path.stem]['kind']] += read_record(path)['attempts']
        assert status['budget']['attempts_used'] == sum(usage.values())
        reports[runner] = _scientific_payload(result), usage, Counter(events)
    (native_result, native_usage, native_events), (graph_result, graph_usage, graph_events) = reports.values()
    assert native_result == graph_result
    assert native_usage['case'] == graph_usage['case'] and native_usage['evaluation'] == graph_usage['evaluation']
    assert graph_events['evaluate'] == 0 < native_events['evaluate']
    assert graph_events['await_case'] < native_events['await_case'] == 4
    eliminated = (native_events['evaluate'] - graph_events['evaluate']
                  + native_events['await_case'] - graph_events['await_case'])
    assert native_usage['reasoning'] - graph_usage['reasoning'] == eliminated


@pytest.mark.parametrize('submission', ('case', 'baseline'))
def test_prospective_cli_cancels_exact_unpublished_submission(tmp_path, admission, execute, monkeypatch, submission):
    spec, authored, _ = admission
    path, root = tmp_path / 'execution.yml', tmp_path / 'execution'
    path.write_text(yaml.safe_dump(spec))
    _authorize(execute, root, path)
    events, stages, _ = _substitute_execution(monkeypatch, authored)
    _cancel_unpublished_submission(root, monkeypatch, submission, events, stages)
