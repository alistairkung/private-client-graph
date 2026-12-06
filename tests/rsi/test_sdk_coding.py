import json
import os
from pathlib import Path
import socket
import subprocess
from time import monotonic

import pytest

from private_client_graph.rsi.contracts import CodingResources, ImplementationRequest, Resources
from private_client_graph.rsi.deepseek_relay import constrained_request
from private_client_graph.rsi.git_store import git
from private_client_graph.rsi.opencode import _stream
from private_client_graph.rsi.sandbox import isolated, resolve_image

pytest.importorskip('deepagents')
from private_client_graph.rsi import sdk_coding
from private_client_graph.rsi.sdk_workspace import SdkWorkspace

pytestmark = pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned RSI Docker image')

_FILE = 'private_client_graph/fixture.py'
_PROTECTED = 'private_client_graph/graph.py'
_OBJECTIVE = 'Replace the fixture VALUE marker while preserving its context.'


def _request(repository: Path, *, symlink=False) -> ImplementationRequest:
    git(repository, 'init', '--quiet')
    local = repository / _FILE
    local.parent.mkdir()
    local.write_text('VALUE = 1\n' + 'long documentary fixture context for the coding assistant. ' * 2 + '\n'
                     + '\n'.join(f'value_{i} = "a documentary fixture value with important details"' for i in range(200)))
    (repository / _PROTECTED).write_text('PROTECTED = 7\n')
    if symlink:
        (repository / 'private_client_graph' / 'alias.py').symlink_to('graph.py')
    git(repository, 'add', '.')
    git(repository, 'commit', '--quiet', '-m', 'SDK fixture')
    parent = git(repository, 'rev-parse', 'HEAD').decode().strip()
    return ImplementationRequest(parent=parent, model='rsi/deepseek-v4-pro', harness='deep-agents',
        coding_profile='native-v1', coding_request_limit=12, intervention=_OBJECTIVE,
        acceptance=('Keep the protected carrier unchanged.',), allowed_paths=(_FILE,),
        resources=Resources(seconds=70, substituted_calls=0))


def _call(name, **arguments):
    return {'tool_calls': [{'name': name, 'arguments': arguments}]}


def test_sdk_application_test_removal_leaves_protected_tests_intact(tmp_path, monkeypatch):
    request = _request(tmp_path)
    retired = tmp_path / 'tests/test_extraction.py'
    protected = tmp_path / 'tests/test_domain_contract.py'
    retired.parent.mkdir()
    retired.write_text('def test_old_extraction(): pass\n')
    protected.write_text('def test_public_domain_contract(): pass\n')
    git(tmp_path, 'add', 'tests')
    git(tmp_path, 'commit', '--quiet', '-m', 'test-scope fixture')
    request = ImplementationRequest.model_validate({**request.model_dump(), 'allowed_paths': (),
        'parent': git(tmp_path, 'rev-parse', 'HEAD').decode().strip(), 'application_test_edits': True})
    actions = iter([
        _call('remove_development_test', file_path='/workspace/tests/test_domain_contract.py'),
        _call('remove_development_test', file_path='/workspace/tests/test_extraction.py'),
        _call('write_file', file_path='/workspace/tests/development/test_evidence.py', content='def test_evidence(): pass\n'),
        _call('verify_workspace'),
        {'content': 'Replaced the development test.'},
    ])
    monkeypatch.setattr(socket.socket, 'connect', lambda *_: pytest.fail('Unexpected provider connection'))

    request_number = 0

    def substitute(body, _):
        nonlocal request_number
        request_number += 1
        packet = constrained_request('coding', body, request.coding_profile)
        assert any(item['function']['name'] == 'remove_development_test' for item in packet['tools'])
        return f'fixture-{request_number}', _stream(next(actions), 'deepseek-v4-pro', request_number).encode()

    deadline = monotonic() + request.resources.seconds
    with isolated(tmp_path, request.parent, resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])) as sandbox:
        result = sdk_coding.run_deep_agents(sandbox, request, [], deadline, substitute)
        assert sandbox.run('test', '!', '-e', 'tests/test_extraction.py', deadline=deadline).exit_code == 0, result.events
        assert sandbox.run('test', '-f', 'tests/test_domain_contract.py', deadline=deadline).exit_code == 0
        assert sandbox.run('test', '-f', 'tests/development/test_evidence.py', deadline=deadline).exit_code == 0
    assert result.succeeded


@pytest.mark.parametrize('expanded', [False, True])
def test_sdk_compacts_then_verifies_a_scoped_edit_without_synthetic_tools(tmp_path, monkeypatch, expanded):
    request = _request(tmp_path)
    if expanded:
        request = request.model_copy(update={'expanded_context': True, 'research_feedback': True})
    monkeypatch.setattr(sdk_coding, '_EXPANDED_SUMMARY_TRIGGER' if expanded else '_SUMMARY_TRIGGER', 900)
    monkeypatch.setattr(sdk_coding, '_EXPANDED_SUMMARY_KEEP' if expanded else '_SUMMARY_KEEP', 600)

    def no_socket(*args, **kwargs):
        pytest.fail('The SDK attempted an actual provider connection')

    monkeypatch.setattr(socket.socket, 'connect', no_socket)
    monkeypatch.setattr(socket.socket, 'connect_ex', no_socket)
    actions = iter([
        _call('execute', command='false'),
        _call('read_file', file_path=f'/workspace/{_FILE}'),
        _call('edit_file', file_path=f'/workspace/{_PROTECTED}', old_string='7', new_string='8'),
        _call('edit_file', file_path=f'/workspace/{_FILE}', old_string='VALUE = 1', new_string='VALUE = 2'),
        _call('verify_workspace'),
        {'content': 'Changed and checked the fixture.'},
    ])
    wire = []
    summaries = []

    def substitute(body, _):
        packet = constrained_request('coding', body, request.coding_profile, expanded_context=expanded)
        index = len(wire)
        wire.append(packet)
        if not packet.get('tools'):
            summaries.append(index)
            response = {'content': 'Earlier inspection covered the fixture and the protected carrier.'}
        else:
            system = packet['messages'][0]['content']
            assert _OBJECTIVE in system
            assert any(tool['function']['name'] == 'write_todos' for tool in packet['tools'])
            assert not any(tool['function']['name'] in {'execute', 'task', 'invalid'} for tool in packet['tools'])
            response = next(actions)
        payload = _stream(response, 'deepseek-v4-pro', index)
        if index == 1:
            payload = payload.replace('"prompt_tokens": 100', '"prompt_tokens": 1500').replace(
                '"total_tokens": 120', '"total_tokens": 1520')
        return f'fixture-{index}', payload.encode()

    image = resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])
    deadline = monotonic() + request.resources.seconds
    with isolated(tmp_path, request.parent, image) as sandbox:
        result = sdk_coding.run_deep_agents(sandbox, request, [], deadline, substitute)
        assert sandbox.run('head', '-n', '1', _FILE, deadline=deadline).output.strip() == 'VALUE = 2'
        assert sandbox.run('cat', _PROTECTED, deadline=deadline).output.strip() == 'PROTECTED = 7'

    assert result.succeeded and summaries
    assert all(_OBJECTIVE in packet['messages'][0]['content'] for packet in wire if packet.get('tools'))
    assert sum(row['sdk_phase'] == 'compact' for row in result.requests) == len(summaries)
    assert any(row['type'] == 'workspace_verified' for row in result.events)
    assert any(row['type'] == 'tool_denied' and row['tool'] == 'execute' for row in result.events)
    denied = [message for packet in wire for message in packet['messages'] if message.get('tool_call_id') == 'call_0_0']
    assert denied and all('listed file' in message['content'] for message in denied)


def test_sdk_file_tools_reject_a_symlink_seed_and_run_with_no_process_authority(tmp_path, monkeypatch):
    request = _request(tmp_path, symlink=True)
    monkeypatch.setenv('PCG_SDK_SENTINEL', 'owner-only')
    image = resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])
    deadline = monotonic() + 20
    with isolated(tmp_path, request.parent, image) as sandbox:
        details = json.loads(subprocess.check_output(['docker', 'inspect', sandbox.identity]))[0]
        assert details['HostConfig']['NetworkMode'] == 'none'
        assert details['HostConfig']['ReadonlyRootfs']
        assert details['Config']['User'] == '10001:10001'
        assert sandbox.run('sh', '-ec', 'test -z "$PCG_SDK_SENTINEL"; test ! -e /var/run/docker.sock',
                           deadline=deadline).exit_code == 0
        with pytest.raises(ValueError, match='regular files'):
            SdkWorkspace(sandbox, request, deadline)


def test_sdk_returns_a_structured_blocker_without_using_remaining_authority(tmp_path):
    request = _request(tmp_path)
    requests = []

    def substitute(body, _):
        assert not requests
        requests.append(body)
        return 'fixture', _stream(_call('report_blocker', reason='The proposed contrast has no implementable edit.'),
                                  'deepseek-v4-pro', 0).encode()

    with isolated(tmp_path, request.parent, resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])) as sandbox:
        result = sdk_coding.run_deep_agents(sandbox, request, [], monotonic() + 20, substitute)
    assert result.blocker == 'The proposed contrast has no implementable edit.'
    assert len(result.requests) == 1 and not result.succeeded


def test_native_opencode_keeps_planning_parallel_calls_and_path_permissions(tmp_path):
    from private_client_graph.rsi.opencode import run_opencode

    sdk_request = _request(tmp_path)
    request = sdk_request.model_copy(update={'harness': 'opencode', 'coding_request_limit': 120,
        'resources': CodingResources(seconds=2400, substituted_calls=0)})
    reads = [_call('read', filePath=f'/work/repo/{_FILE}', limit=2)] * 7
    fixtures = [*reads, {'tool_calls': [
        {'name': 'edit', 'arguments': {'filePath': f'/work/repo/{_FILE}',
                                       'oldString': 'VALUE = 1', 'newString': 'VALUE = 2'}},
        {'name': 'edit', 'arguments': {'filePath': f'/work/repo/{_PROTECTED}',
                                       'oldString': 'PROTECTED = 7', 'newString': 'PROTECTED = 8'}},
    ]}, {'content': 'Edited the scoped file.'}]
    packets = []

    def substitute(body, _):
        index = len(packets)
        packet = constrained_request('coding', body, request.coding_profile)
        assert f'Authorized coding requests after this request: {119 - index}.' in packet['messages'][0]['content']
        if packet['tools']:
            offered = {item['function']['name'] for item in packet['tools']}
            assert {'read', 'edit', 'todowrite'} <= offered
        assert packet.get('parallel_tool_calls') is not False
        packets.append(packet)
        return f'fixture-{index}', _stream(fixtures[index], 'deepseek-v4-pro', index).encode()

    deadline = monotonic() + 45
    with isolated(tmp_path, request.parent, resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])) as sandbox:
        result = run_opencode(sandbox, request, [], deadline, substitute)
        assert sandbox.run('head', '-n', '1', _FILE, deadline=deadline).output.strip() == 'VALUE = 2'
        assert sandbox.run('cat', _PROTECTED, deadline=deadline).output.strip() == 'PROTECTED = 7'
    assert result.succeeded and len(packets) == len(fixtures)


@pytest.mark.parametrize('harness', ['opencode', 'deep-agents'])
def test_native_rfi_resumes_the_same_session_and_workspace(tmp_path, harness):
    from private_client_graph.rsi.contracts import ImplementationRfi, RfiDecision
    from private_client_graph.rsi.opencode import run_opencode

    request = _request(tmp_path).model_copy(update={'harness': harness, 'research_feedback': True})
    finding = ImplementationRfi(constraint='The marker convention is ambiguous.',
        evidence=[{'path': _FILE, 'line': 1, 'observation': 'The implementation uses a numeric marker.'}],
        why_clarification_is_needed='The selected convention must remain compatible with its callers.',
        can_continue=False)
    finding_json = finding.model_dump(mode='json')
    if harness == 'opencode':
        def write(old, new):
            return _call('edit', filePath=f'/work/repo/{_FILE}', oldString=old, newString=new)

        rfi = {'content': json.dumps({'implementation_rfi': finding_json})}
        runner = run_opencode
    else:
        def write(old, new):
            return _call('edit_file', file_path=f'/workspace/{_FILE}', old_string=old, new_string=new)

        rfi = _call('request_information', rfi=finding_json)
        runner = sdk_coding.run_deep_agents
    actions = iter([write('VALUE = 1', 'VALUE = 2'), rfi, write('VALUE = 2', 'VALUE = 3'),
                    {'content': 'Completed in the original workspace.'}])
    packets, questions = [], []

    def substitute(body, _):
        index = len(packets)
        packets.append(constrained_request('coding', body, request.coding_profile))
        return f'fixture-{index}', _stream(next(actions), 'deepseek-v4-pro', index).encode()

    def ask(observed):
        questions.append(observed)
        assert observed == finding
        assert sandbox.run('head', '-n', '1', _FILE, deadline=deadline).output.strip() == 'VALUE = 2'
        return RfiDecision(disposition='clarify', response='Use the existing numeric convention.',
                           rationale='The approved contract is unchanged.')

    deadline = monotonic() + 35
    with isolated(tmp_path, request.parent, resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])) as sandbox:
        result = runner(sandbox, request, [], deadline, substitute, ask_research=ask)
        assert sandbox.run('head', '-n', '1', _FILE, deadline=deadline).output.strip() == 'VALUE = 3'
    assert result.succeeded and result.rfi is None and len(result.sessions) == 1
    assert len(packets) == 4 and questions == [finding]
    assert 'Use the existing numeric convention.' in str(packets[2]['messages'])
    assert 'VALUE = 2' in str(packets[2]['messages'])


@pytest.mark.parametrize(('harness', 'needs_reformat'), [('opencode', False), ('opencode', True), ('deep-agents', False)])
def test_collaborative_inquiry_reads_sealed_parent_without_workspace_write_authority(tmp_path, harness, needs_reformat):
    from private_client_graph.rsi.opencode import run_opencode

    initial = _request(tmp_path)
    request = ImplementationRequest(parent=initial.parent, model=initial.model, harness=harness,
        coding_profile='native-v1', coding_request_limit=6, intervention=_OBJECTIVE,
        acceptance=initial.acceptance, resources=initial.resources, expanded_context=True,
        research_feedback=True, investigation=True, investigation_question='Which callers depend on the marker?')
    finding = {
        'constraint': 'The parent uses a numeric fixture marker. ' * 40 + 'The final code caveat is retained.',
        'evidence': [{'path': _FILE, 'line': line, 'observation': f'Line {line} documents the marker.'}
                     for line in range(1, 7)],
        'why_clarification_is_needed': 'The marker can change under the frozen criteria.',
        'alternatives': ['Retain numeric values.', 'Inspect the caller.', 'Keep the existing field.', 'Decline.'],
        'can_continue': True,
    }
    terminal = 'The inspection is complete.\n\n' + '```json\n' + json.dumps({'implementation_rfi': finding}) + '\n```'
    read, report = ((_call('read', filePath=f'/work/repo/{_FILE}', limit=2),
                      {'content': terminal})
                    if harness == 'opencode' else
                    (_call('read_file', file_path=f'/workspace/{_FILE}', limit=2),
                     _call('request_information', rfi=finding)))
    responses = [read]
    if needs_reformat:
        conflicting = json.dumps({'implementation_rfi': dict(finding, can_continue=False)})
        responses.append({'content': f'{terminal}\n{conflicting}'})
    responses.append(report)
    delivered = []

    def substitute(body, _deadline):
        index = len(delivered)
        packet = constrained_request('coding', body, request.coding_profile, expanded_context=True)
        assert 'Which callers depend on the marker?' in str(packet['messages'])
        offered = {row['function']['name'] for row in packet.get('tools', [])}
        if harness == 'deep-agents':
            assert not offered & {'edit_file', 'write_file', 'execute', 'verify_workspace'}
        if needs_reformat and index == 2:
            assert 'Reformat the existing observations and code references' in str(packet['messages'])
        delivered.append(packet)
        return f'fixture-{index}', _stream(responses[index], 'deepseek-v4-pro', index).encode()

    image = resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])
    deadline = monotonic() + 40
    with isolated(tmp_path, request.parent, image, read_only=True) as sandbox:
        assert sandbox.run('touch', 'must-not-exist', deadline=deadline).exit_code != 0
        runner = run_opencode if harness == 'opencode' else sdk_coding.run_deep_agents
        result = runner(sandbox, request, [], deadline, substitute)
        assert sandbox.run('head', '-n', '1', _FILE, deadline=deadline).output.strip() == 'VALUE = 1'
    observed = getattr(result, 'architecture_finding', None)
    assert observed is not None and observed.model_dump(mode='json') == finding
    assert len(delivered) == len(responses) and len(result.sessions) == 1
    assert 'VALUE = 1' in str(delivered[-1]['messages'])
