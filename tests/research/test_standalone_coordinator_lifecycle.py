"""Exercise the standalone CLI and provider contracts using scripted HTTP responses."""
from argparse import Namespace
from itertools import count
import json
import socket

import httpx2
import pytest
import yaml

from private_client_graph.research.benchmark_v5.snapshot import verify_snapshot
from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.coordinator.__main__ import _dispatch
from private_client_graph.research.coordinator.authority import REPOSITORY, StudySpec, authorize_study, preview_study
from private_client_graph.research.coordinator.study import study_directory
from test_research_coordinator import call


HISTORIES = {
    'birch': ('Marta Bell', 'Iris Wells', 'Birch Trust', 'The signed resignation was filed in the deed book.'),
    'alder': ('Ruth Clare', 'Mary Rose', 'Alder Trust', 'The executed replacement instrument was lodged with the bank.'),
    'oak': ('Alice Moon', 'Peter Nile', 'Oak Trust', 'The custody clerk certified delivery of the originals.'),
    'yew': ('John Ash', 'Diana Ellis', 'Yew Trust', 'The accounts team logged the operative appointment.'),
}


def sandboxed_reply(history, wire, stage, *, alternate_evidence=False):
    current, former, trust, note = HISTORIES[history]
    ambiguous = history in {'birch', 'alder'}
    deed = f'{current} is trustee of {trust}.'
    extra = f' {current} holds the office of trustee of {trust}.' if alternate_evidence and history == 'birch' else ''
    if stage == 'design':
        sources = [
            ('deed', 'Appointing party', 'Record the operative appointment', deed + extra),
            ('minute', 'Trust secretary', 'Retain the prior decision',
             f'{former} was previously trustee of {trust}.' if ambiguous else f'{former} attended the filing meeting.'),
            ('notice', 'Custody clerk', 'Account for record delivery', note),
        ]
        return {'cutoff': '2025-03-01', 'setting': f'{trust} administration', 'contribution': note,
                'documentary_independence': f'An unrelated synthetic instrument and participants for {trust}.',
                'coverage_reflection': 'The signed deed records the operative trustee at the cutoff.',
                'sources': [{'id': key, 'participant': who, 'date': f'2025-01-0{index}', 'purpose': purpose,
                             'known_facts': [fact]} for index, (key, who, purpose, fact) in enumerate(sources, 1)]}
    if stage == 'author':
        return {'title': wire['purpose'], 'text': wire['known_facts'][0]}
    citation = {'source_id': 'deed', 'quote': deed}
    edge = {'source': current, 'predicate': 'trustee_of', 'target': trust}
    if stage == 'review':
        assert set(wire) == {'sources', 'cutoff', 'ontology'}
        assert any(deed in source['text'] for source in wire['sources'])
        return {'relationships': [{**edge, 'position': 'support', 'confidence': 'high', 'timing': 'current',
                  'reason': 'Operative appointment', 'routes': [{'complete': True, 'members': [citation]}]}],
                'unresolved': [], 'contradictions': []}
    if stage == 'adjudicate':
        return {'rulings': [{**edge, 'decision': 'supported', 'reason': 'Operative appointment',
                            'support': [citation], 'alternatives': [{'members': [citation],
                                                                    'contributions': ['Signed deed']}],
                            'single_source_check': 'complete_no_alternative'}],
                'inspected_sources': ['deed', 'minute', 'notice'], 'limitations': []}
    if stage == 'SearchTerms':
        return {'terms': [current]}
    if stage == 'BenchmarkUtility':
        return {'documentary_realism': 'adequate', 'natural_evidence': 'adequate', 'ontology_fit': 'adequate',
                'portfolio_contribution': 'adequate', 'history_independence': 'adequate' if wire['inventory'] else 'not_assessed',
                'rationale': 'Separate parties and a purposeful dated operative record.'}
    pytest.fail(f'Unexpected Case stage {stage}')


def coordinator_actions():
    hypothesis = {
        'mechanism': 'A historical appointment in a separate Source can be mistaken for a current one.',
        'observations': ['The Reflector reviews the exact relationships in the sealed parent.'],
        'prediction': 'The child removes historical trustees only in the target histories.',
        'rivals': ['The child removes current trustees or cannot distinguish comparable filings.'],
        'contrast': 'Add the Reflector to its own sealed Discovery Run on identical Sources.',
        'disconfirmation': 'The child lowers graph F1 or fails the preservation requirements.',
    }
    yield call('inspect_document', path='docs/agent_architectures/parallel-discovery.md', line=1)
    yield call('record_research', topic='shortlist', decision=hypothesis['mechanism'],
               observations=[{'finding': hypothesis['observations'][0], 'turns': [0]}],
               remaining_gaps=['Check whether every history is independently eligible.'], next_action='Commit a contrast.')
    yield call('commit_round', round_id='first', hypothesis=hypothesis,
               selection_reason='Separate cutoff-related archival distractors from ordinary filing notes.',
               cohorts=[{'name': 'target', 'eligibility': 'Archive has a former trustee', 'count': 2, 'minimum': 2},
                        {'name': 'control', 'eligibility': 'Filing has no former trustee', 'count': 2, 'minimum': 2,
                         'control': True, 'comparability': 'Same operative acts in unrelated trust histories.'}],
               baseline={'id': 'parallel-discovery', 'version': 1},
               treatment={'id': 'parallel-discovery-reflector', 'version': 2},
               outcome={'metric': 'graph_f1', 'support_at_least': 0.05, 'disconfirm_at_most': -0.05},
               guardrails={'maximum_true_positive_removals': 0, 'maximum_new_unavailable': 0,
                           'minimum_false_positive_removals': 1,
                           'evidence': {'metric': 'proof_completion', 'minimum_delta': 0}},
               judge_calls=12, run_seconds=1800)
    for index, (key, (current, former, trust, _)) in enumerate(HISTORIES.items()):
        cohort = 'target' if index < 2 else 'control'
        qualification = (f'{former} was previously trustee of {trust}.' if index < 2 else
                         f'{former} attended the filing meeting.')
        yield call('commission', round_id='first', slot=key, cohort=cohort, brief=f'Fixture history {key}')
        yield call('await_case', round_id='first', slot=key)
        yield call('assess_case', round_id='first', slot=key, eligible=True,
                   rationale='The docket and operative deed satisfy the precommitted cohort.',
                   evidence=[{'source_id': 'deed', 'quote': f'{current} is trustee of {trust}.'},
                             {'source_id': 'minute', 'quote': qualification}])
    yield call('evaluate', round_id='first')
    yield call('finish', reason='objective_achieved',
               interpretation='The scripted target removals support this contrast on four development histories only.')


def direct_graph_reply(body, *, alternate_evidence=False):
    user = body['messages'][1]['content']
    history, = [key for key, (_, _, trust, _) in HISTORIES.items() if trust in user]
    current, former, trust, _ = HISTORIES[history]
    if body.get('tools'):
        def candidate(name, source, quote):
            return {'source_name': name, 'relationship_type': 'trustee_of', 'target_name': trust,
                    'source_id': source, 'supporting_text': quote}

        quote = (f'{current} holds the office of trustee of {trust}.' if alternate_evidence and history == 'birch'
                 else f'{current} is trustee of {trust}.')
        relationships = [candidate(current, 'deed', quote)]
        if history in {'birch', 'alder'}:
            relationships.append(candidate(former, 'minute', f'{former} was previously trustee of {trust}.'))
        return call(body['tools'][0]['function']['name'], relationships=relationships, findings=[])
    parent = json.loads(user)
    people = {entity['id']: entity['name'] for entity in parent['entities']}
    return {'decisions': [{'relationship_id': edge['id'], 'status': 'remove',
                           'edge': {'source_name': former, 'relationship_type': 'trustee_of', 'target_name': trust},
                           'rationale': 'The minute states a historical appointment.',
                           'citations': [{'source_id': 'minute', 'quotation': f'{former} was previously trustee of {trust}.'}]}
                          for edge in parent['relationships'] if people[edge['source']] == former]}


def test_standalone_coordinator_live_cli_runs_four_independent_histories_with_network_blocked(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail('A real network connection was attempted')

    monkeypatch.setattr(socket.socket, 'connect', no_network)
    monkeypatch.setattr(socket.socket, 'connect_ex', no_network)
    monkeypatch.setenv('OPENROUTER_API_KEY', 'fixture-router')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'fixture-deepseek')
    monkeypatch.setattr('private_client_graph.research.coordinator.__main__._clean_checkout', lambda: None)
    path = REPOSITORY / 'research/protocols/benchmark-v5-standalone-reflector-pilot.yml'
    spec = StudySpec.model_validate(yaml.safe_load(path.read_text()))
    root = tmp_path / 'standalone'
    plan = preview_study(spec)
    authorize_study(root, spec, approved_digest=plan.digest, approval_reference='scripted-provider-free')
    actions = coordinator_actions()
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
            assert (body['model'], route, body['tool_choice']) == ('deepseek/deepseek-v4-pro', 'deepinfra/fp8', 'auto')
            if 'study_status' in wire:
                prior = wire['last_tool_result']
                if prior.get('tool') == 'await_case':
                    assert prior['result']['objective_outcome']['status'] == 'completed'
                proposal = next(actions)
                name = proposal.tool_calls[0]['function']['name']
                assert name in {tool['function']['name'] for tool in body['tools']}
                if name == 'finish':
                    assert prior['result']['verdict'] == 'supports'
                events.append(name)
            else:
                assert 'coordination_turns_remaining' not in wire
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
            proposal = sandboxed_reply(history, wire, stage)
        data = reply(proposal, body['model'], f'study-{next(generations)}', route.removesuffix('/fp8'))
        return httpx2.Response(200, request=httpx2.Request('POST', url), json=data)

    def deepseek_send(_client, request, **kwargs):
        body = json.loads(request.content)
        assert 'Fixture history' not in str(body)
        assert body['model'] in {'deepseek-flash', 'deepseek-v4-flash'}
        stage = 'worker' if body.get('tools') else 'reflector'
        events.append(stage)
        data = reply(direct_graph_reply(body), body['model'], f'graph-{len(events)}')
        return httpx2.Response(200, request=request, json=data)

    monkeypatch.setattr(httpx2, 'post', openrouter_post)
    monkeypatch.setattr(httpx2.Client, 'send', deepseek_send)
    status = _dispatch(Namespace(action='run', root=root))
    assert status['terminal']['reason'] == 'objective_achieved', status
    assert events[-13:] == ['worker'] * 8 + ['reflector'] * 4 + ['finish']
    assert case_stages.count('review') == 20 and case_stages.count('adjudicate') == 4
    assert case_stages.count('author') == 12 and case_stages.count('BenchmarkUtility') == 4
    assert next(actions, None) is None

    # Prove replay has neither provider transport available.
    monkeypatch.setattr(httpx2, 'post', no_network)
    monkeypatch.setattr(httpx2.Client, 'send', no_network)
    verified = _dispatch(Namespace(action='verify', root=root))
    result = verified['rounds']['first']
    assert result['verdict'] == 'supports'
    assert verified['research_notes'][0]['decision'].startswith('A historical appointment')
    assert len(result['cohorts']['target']) == len(result['cohorts']['control']) == 2
    assert len(verify_snapshot(root, result['snapshot']).roster) == 4
    assert result['comparison']['right']['operations']['upstream_run_id'] == result['baseline']
    assert result['guardrails'] == {
        'true_positive_removals': 'pass', 'false_positive_removals': 'pass',
        'new_unavailable': 'pass', 'evidence': 'pass',
    }
    assert sum(len(row['false_positive_removals']) for row in result['cases']) == 2
    assert all(row['baseline_delivery'] == row['treatment_delivery'] == 'scored' for row in result['cases'])

    directory = study_directory(root)
    holds = [read_record(path) for path in (directory / 'capacity').glob('*.json')]
    first_case = next(hold for hold in holds if hold['kind'] == 'case' and hold['protected']['attempts'] == 95)
    assert first_case['protected_providers'] == {'deepseek': '4.6531584', 'openrouter': '9.086976'}
    baseline = next(hold for hold in holds if hold['kind'] == 'evaluation' and hold['bound']['attempts'] == 20)
    assert baseline['protected_providers'] == {'deepseek': '1.6777728', 'openrouter': '1.130496'}
