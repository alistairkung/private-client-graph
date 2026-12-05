"""Exercise the standalone CLI and provider contracts using scripted HTTP responses."""
from argparse import Namespace
from itertools import count
import json
import socket

import httpx2
import pytest
import yaml

from private_client_graph.research.benchmark_v5.case import _documentary_identity, case_result
from private_client_graph.research.benchmark_v5.comparison import _binding, _verified_exact_parent_evidence
from private_client_graph.research.benchmark_v5.evaluation import EvaluationResult
from private_client_graph.research.benchmark_v5.snapshot import verify_snapshot
from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.coordinator.__main__ import _dispatch
from private_client_graph.research.coordinator.authority import REPOSITORY, StudySpec, authorize_study, preview_study
from private_client_graph.research.coordinator.standalone_execution import retained_round
from private_client_graph.research.coordinator.study import study_directory
from private_client_graph.research.retained_inputs import value_digest
from test_research_coordinator import call
from test_semantic_evidence import _judgment

from test_standalone_coordinator_lifecycle import HISTORIES, direct_graph_reply, sandboxed_reply


def coordinator_actions(*, carry=False):
    plan = retained_round()
    for group, (key, (current, former, trust, _)) in zip(plan.cohorts, HISTORIES.items(), strict=True):
        scope = {} if carry else {'round_id': plan.round_id, 'slot': key}
        qualification = (f'{former} attended the filing meeting.' if group.control else
                         f'{former} was previously trustee of {trust}.')
        if not carry or key != next(iter(HISTORIES)):
            yield call('commission', **scope, cohort=group.name, brief=f'Fixture history {key}')
            yield call('await_case', **scope)
        if carry and key == next(iter(HISTORIES)):
            yield call('assess_case', eligible=True, rationale='Fixture with a deliberately invalid citation.',
                       evidence=[{'source_id': 'deed', 'quote': 'No such passage.'}])
        yield call('assess_case', **scope, eligible=True,
                   rationale='The docket and operative deed satisfy the retained cohort.',
                   evidence=[{'source_id': 'deed', 'quote': f'{current} is trustee of {trust}.'},
                             {'source_id': 'minute', 'quote': qualification}])
    # The authored graph allowance checkpoints the parent after four of its eight calls.
    for _ in range(2):
        yield call('evaluate', **({} if carry else {'round_id': plan.round_id}))
    yield call('finish', reason='objective_achieved',
               interpretation='Both controls had zero pruning opportunity. The mechanism contrast is inconclusive.')


@pytest.mark.parametrize(('semantic', 'carry'), ((False, False), (True, False), (False, True)))
def test_retained_decoy_round_replays_through_native_cli(tmp_path, monkeypatch, semantic, carry):
    def no_network(*args, **kwargs):
        pytest.fail('A real network connection was attempted')

    monkeypatch.setattr(socket.socket, 'connect', no_network)
    monkeypatch.setattr(socket.socket, 'connect_ex', no_network)
    monkeypatch.setenv('OPENROUTER_API_KEY', 'fixture-router')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'fixture-deepseek')
    monkeypatch.setattr('private_client_graph.research.coordinator.__main__._clean_checkout', lambda: None)
    path = REPOSITORY / 'research/protocols/benchmark-v5-standalone-decoy-execution.yml'
    spec = StudySpec.model_validate(yaml.safe_load(path.read_text()))
    root = tmp_path / 'standalone'
    plan = preview_study(spec)
    if not carry:
        authorize_study(root, spec, approved_digest=plan.digest, approval_reference='scripted-provider-free')
    actions = coordinator_actions(carry=carry)
    preparing_prior = carry
    generations = count(1)
    events = []
    case_stages = []
    history = ''

    def reply(message, model, generation, provider=None):
        if isinstance(message, dict):
            choice = {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': json.dumps(message)}}
        else:
            choice = {'finish_reason': 'tool_calls', 'message': {'role': 'assistant', 'content': '',
                                                                       'tool_calls': message.tool_calls}}
        usage = {'prompt_tokens': 300, 'completion_tokens': 60, 'total_tokens': 360, 'prompt_cache_hit_tokens': 0}
        result = {'id': generation, 'model': model, 'object': 'chat.completion', 'created': 1,
                  'choices': [choice | {'index': 0}], 'usage': usage}
        if provider:
            result['provider'] = provider
            usage['cost'] = '0.001'
        return result

    def openrouter_post(url, **kwargs):
        nonlocal history
        body = kwargs['json']
        raw = json.loads(body['messages'][1]['content'])
        wire = raw['documentary_input']
        route = body['provider']['only'][0]
        assert not body['provider']['allow_fallbacks']
        if 'tools' in body:
            if 'study_status' in wire:
                assert (body['model'], route, body['tool_choice']) == ('openai/gpt-5.5', 'openai', 'required')
                assert 'commit_round' not in {tool['function']['name'] for tool in body['tools']}
                assert wire['retained_experiment']['cohorts'] == retained_round().model_dump(mode='json')['cohorts']
                prior = wire['last_tool_result']
                if prior.get('tool') == 'await_case':
                    assert prior['result']['objective_outcome']['status'] == 'completed'
                proposal = next(actions)
                name = proposal.tool_calls[0]['function']['name']
                assert name in {tool['function']['name'] for tool in body['tools']}
                if name == 'finish' and not preparing_prior:
                    assert prior['result']['verdict'] == 'supports'
                    assert prior['result']['scientific_result']['verdict'] == 'inconclusive'
                events.append(name)
            else:
                assert (body['model'], route) == ('deepseek/deepseek-v4-pro', 'deepinfra/fp8')
                proposal = call('accept', rationale='Each draft can proceed to independent blind review.')
                case_stages.append('reflect')
        else:
            schema = body['response_format'].get('json_schema', {})
            stage = schema['name'].removeprefix('pcg_case_') if schema else raw['required_json_schema']['title']
            if stage == 'design':
                history = wire['documentary_brief'].split()[-1]
            if stage in {'adjudicate', 'BenchmarkUtility'}:
                assert route == 'google-ai-studio'
            if stage == 'review':
                assert route in {'deepinfra', 'openai', 'anthropic'}
            case_stages.append(stage)
            proposal = sandboxed_reply(history, wire, stage, alternate_evidence=semantic)
        data = reply(proposal, body['model'], f'study-{next(generations)}', route.removesuffix('/fp8'))
        return httpx2.Response(200, request=httpx2.Request('POST', url), json=data)

    def deepseek_send(_client, request, **kwargs):
        body = json.loads(request.content)
        assert 'Fixture history' not in str(body)
        if body['model'] == 'deepseek-v4-pro':
            events.append('judge')
            judgment = _judgment(json.loads(body['messages'][1]['content']))
            data = reply(judgment, body['model'], f'graph-{len(events)}')
            return httpx2.Response(200, request=request, json=data)
        assert body['model'] in {'deepseek-flash', 'deepseek-v4-flash'}
        stage = 'worker' if body.get('tools') else 'reflector'
        events.append(stage)
        data = reply(direct_graph_reply(body, alternate_evidence=semantic), body['model'], f'graph-{len(events)}')
        return httpx2.Response(200, request=request, json=data)

    monkeypatch.setattr(httpx2, 'post', openrouter_post)
    monkeypatch.setattr(httpx2.Client, 'send', deepseek_send)
    if carry:
        prior_root = tmp_path / 'prior'
        authorize_study(prior_root, spec, approved_digest=plan.digest, approval_reference='scripted-source')
        original = retained_round()
        scope = {'round_id': original.round_id, 'slot': 'admitted_retry_2'}
        actions = iter([
            call('commission', **scope, cohort=original.cohorts[0].name, brief='Fixture history birch'),
            call('await_case', **scope),
            call('close_round', round_id=original.round_id, rationale='The original study closed without a roster.'),
            call('finish', reason='no_useful_action', interpretation='One Case remains available for independent eligibility.'),
        ])
        prior = _dispatch(Namespace(action='run', root=prior_root))
        prior_dir = study_directory(prior_root) / 'rounds' / original.round_id
        prior_case = case_result(prior_root, read_record(prior_dir / 'cases' / 'admitted_retry_2.json')['case_id'])
        admission = prior_case.admission
        assert admission is not None
        prior_grant = plan.digest
        spec = StudySpec.model_validate(spec.model_dump(mode='json') | {
            'standalone_execution': spec.standalone_execution.model_dump(mode='json') | {
                'state_aware_cases': True,
                'retained_case': {'admission': {'source_root': str(prior_root), 'case_id': prior_case.case_id,
                    'result_digest': value_digest(prior_case.model_dump(mode='json')),
                    'admission_digest': value_digest(admission.model_dump(mode='json')),
                    'documentary_digest': _documentary_identity(admission)},
                    'original_grant': prior_grant, 'original_terminal': value_digest(prior['terminal']),
                    'original_slot': 'admitted_retry_2'},
            },
        })
        prior_artifact = (prior_dir / 'closed.json').read_bytes()
        plan = preview_study(spec)
        with pytest.raises(ValueError, match='exact Coordinator plan'):
            authorize_study(root, spec, approved_digest=prior_grant, approval_reference='scripted-continuation')
        assert not root.exists()
        authorize_study(root, spec, approved_digest=plan.digest, approval_reference='scripted-continuation')
        actions = coordinator_actions(carry=True)
        preparing_prior = False
        events.clear()
    status = _dispatch(Namespace(action='run', root=root))
    assert status['terminal']['reason'] == 'objective_achieved', status
    assert [event for event in events if event in ('worker', 'judge', 'reflector', 'finish')] == (
        ['worker'] * 8 + (['judge'] if semantic else []) + ['reflector'] * 4 + ['finish'])
    assert case_stages.count('review') == 20 and case_stages.count('adjudicate') == 4
    assert case_stages.count('author') == 12 and case_stages.count('BenchmarkUtility') == 4
    assert next(actions, None) is None

    # Prove replay has neither provider transport available.
    monkeypatch.setattr(httpx2, 'post', no_network)
    monkeypatch.setattr(httpx2.Client, 'send', no_network)
    verified = _dispatch(Namespace(action='verify', root=root))
    result = verified['rounds'][retained_round().round_id]
    assert result['verdict'] == 'supports'
    assert result['scientific_result']['rule'] == 'control_zero_or_partial_opportunity'
    assert result['scientific_result']['graph_f1_delta_exact'] == '1/5'
    assert result['precommitment'] == value_digest(retained_round().model_dump(mode='json'))
    assert sorted(map(len, result['cohorts'].values())) == [1, 1, 1, 1]
    assert status['standalone_execution']['research_verdict'] == 'inconclusive'
    assert result['comparison']['evidence_classification'] == 'controlled_intervention'
    if semantic:
        assert any(change['path'] == 'reuse_from' for change in result['comparison']['operational_differences'])
        assert result['comparison']['right']['assessment']['operations']['reused_judgments'] == 1
        assert_exact_pair_rejects_nonmatching_controls(root, result)
    roster = verify_snapshot(root, result['snapshot']).roster
    assert len(roster) == 4
    if carry:
        assert roster[0][0] == prior_case.case_id
        assert not (root / 'v5-cases' / prior_case.case_id).exists()
        assert (prior_dir / 'closed.json').read_bytes() == prior_artifact
        assert len(list((root / 'v5-cases').iterdir())) == 3
        continuation = study_directory(root) / 'rounds' / retained_round().round_id
        assert read_record(continuation / 'eligibility' / 'admitted_retry_2.json')['eligible']
        assert 'verbatim' in read_record(study_directory(root) / 'turns' / '000000' / 'outcome.json')['reason']
        descriptor = root / 'v5-retained-cases' / f'{prior_case.case_id}.json'
        retained_descriptor = descriptor.read_bytes()
        bad = json.loads(retained_descriptor)
        bad['documentary_digest'] = '0' * 64
        descriptor.write_text(json.dumps(bad))
        try:
            with pytest.raises(ValueError, match='custody differs'):
                _dispatch(Namespace(action='verify', root=root))
        finally:
            descriptor.write_bytes(retained_descriptor)
    assert result['comparison']['right']['operations']['upstream_run_id'] == result['baseline']
    assert result['guardrails'] == {
        'true_positive_removals': 'pass', 'false_positive_removals': 'pass',
        'new_unavailable': 'pass', 'evidence': 'pass',
    }
    assert sum(len(row['false_positive_removals']) for row in result['cases']) == 2
    assert all(row['baseline_delivery'] == row['treatment_delivery'] == 'scored' for row in result['cases'])

    directory = study_directory(root)
    holds = [read_record(path) for path in (directory / 'capacity').glob('*.json')]
    first_case = max((hold for hold in holds if hold['kind'] == 'case'), key=lambda hold: hold['protected']['attempts'])
    assert first_case['protected_providers'] == {'deepseek': '4.6531584', 'openrouter': '26.425344'}


def assert_exact_pair_rejects_nonmatching_controls(root, result):
    # Start from a real native pair whose exact donor receipt and assessed targets passed replay.
    comparison = result['comparison']
    first, second = (EvaluationResult.model_validate(comparison[arm]) for arm in ('left', 'right'))
    baseline, treatment = (_binding(root, run.run_id) for run in (first, second))
    assert _verified_exact_parent_evidence(root, first, second, baseline, treatment)
    wrong_donor = treatment.model_copy(update={'donor_commitments': {'unrelated': 'not-the-parent'}})
    assert not _verified_exact_parent_evidence(root, first, second, baseline, wrong_donor)
    unequal = treatment.model_copy(update={'request': treatment.request.model_copy(update={'judge_calls': 11})})
    assert not _verified_exact_parent_evidence(root, first, second, baseline, unequal)
    incomplete = second.model_copy(update={'evidence_state': 'complete_with_failures'})
    assert not _verified_exact_parent_evidence(root, first, incomplete, baseline, treatment)
    case = second.cases[0] | {'proofs': []}
    no_targets = second.model_copy(update={'cases': (case, *second.cases[1:])})
    assert not _verified_exact_parent_evidence(root, first, no_targets, baseline, treatment)


def test_cancelled_standalone_grant_never_opens_a_round(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail('A cancelled grant tried to dispatch')

    for attribute in ('connect', 'connect_ex'):
        monkeypatch.setattr(socket.socket, attribute, no_network)
    monkeypatch.setenv('OPENROUTER_API_KEY', 'fixture-router')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'fixture-deepseek')
    monkeypatch.setattr('private_client_graph.research.coordinator.__main__._clean_checkout', lambda: None)
    spec = StudySpec.model_validate(yaml.safe_load((
        REPOSITORY / 'research/protocols/benchmark-v5-standalone-decoy-execution.yml').read_text()))
    plan = preview_study(spec)
    authorize_study(tmp_path, spec, approved_digest=plan.digest, approval_reference='scripted-provider-free')
    _dispatch(Namespace(action='cancel', root=tmp_path))
    assert _dispatch(Namespace(action='run', root=tmp_path))['terminal']['reason'] == 'owner_cancelled'
    replay = _dispatch(Namespace(action='verify', root=tmp_path))
    assert replay['rounds'] == {} and replay['status']['budget']['attempts_used'] == 0
