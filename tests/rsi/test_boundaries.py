import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
from time import monotonic

import pytest
from pydantic import ValidationError

from private_client_graph.rsi.contracts import ImplementationRequest, Resources
from private_client_graph.rsi.execution import _completion
from private_client_graph.rsi.git_store import git, seal, snapshot
from private_client_graph.rsi.sandbox import isolated, resolve_image


@pytest.mark.parametrize('path', ['../candidate.py', '/candidate.py', 'app/.git/config', './app.py', 'app/'])
def test_modification_scope_requires_an_exact_repository_path(path):
    with pytest.raises(ValidationError, match='repository-relative'):
        ImplementationRequest(parent='a' * 40, intervention='fixture', acceptance=('fixture',),
                              allowed_paths=(path,), resources=Resources())


@pytest.mark.parametrize('field', ['paid_calls', 'max_usd'])
def test_no_paid_authority_can_be_expressed(field):
    with pytest.raises(ValidationError):
        Resources.model_validate({field: 1})


@pytest.mark.parametrize('body,cap', [({'model': 'other'}, 1), ({'model': 'same'}, 0),
                                      ({'model': 'same', 'stream': True}, 1)])
def test_provider_broker_declines_requests_outside_authority(body, cap):
    def forbidden(_):
        pytest.fail('A declined request reached the substitute')

    assert _completion(body, 'same', cap, forbidden).disposition == 'declined'


def test_provider_broker_preserves_attempted_provider_failures():
    def unavailable(_):
        raise TimeoutError

    exchange = _completion({'model': 'same'}, 'same', 1, unavailable)
    assert exchange.disposition == 'provider_error' and exchange.response is None


def _repository(path: Path) -> str:
    git(path, 'init', '--quiet')
    (path / 'tracked').write_bytes(b'baseline')
    git(path, 'add', 'tracked')
    git(path, 'commit', '--quiet', '-m', 'Baseline')
    return git(path, 'rev-parse', 'HEAD').decode().strip()


def test_seal_keeps_lineage_and_quarantines_untrusted_metadata(tmp_path):
    parent = _repository(tmp_path)
    archive_path = tmp_path / 'workspace.tar'
    with tarfile.open(archive_path, 'w') as archive:
        for name, content in [('./tracked', b'adapted'), ('./.git/config', b'untrusted metadata')]:
            row = tarfile.TarInfo(name)
            row.size = len(content)
            archive.addfile(row, io.BytesIO(content))
        link = tarfile.TarInfo('./escape')
        link.type = tarfile.SYMTYPE
        link.linkname = '/original/secret'
        archive.addfile(link)
    files, unsafe = snapshot(archive_path)
    identity, changes = seal(tmp_path, parent, 'fixture', files)
    assert unsafe == ('escape',)
    assert [(row.path, row.status) for row in changes] == [('tracked', 'modified')]
    assert git(tmp_path, 'show', f'{identity}:tracked') == b'adapted'
    assert git(tmp_path, 'rev-parse', f'{identity}^').decode().strip() == parent
    assert git(tmp_path, 'rev-parse', 'refs/rsi/attempts/fixture').decode().strip() == identity
    assert git(tmp_path, 'rev-parse', 'HEAD').decode().strip() == parent


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned RSI Docker image')
def test_container_enforces_isolation_and_deadline(tmp_path, monkeypatch):
    parent = _repository(tmp_path)
    monkeypatch.setenv('PCG_RSI_SENTINEL', 'outside')
    image = resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])
    with isolated(tmp_path, parent, image) as sandbox:
        identity = sandbox.identity
        spec = json.loads(subprocess.check_output(['docker', 'inspect', identity]))[0]
        assert spec['HostConfig']['NetworkMode'] == 'none'
        assert spec['HostConfig']['ReadonlyRootfs']
        assert spec['Config']['User'] == '10001:10001'
        binds = [mount for mount in spec['Mounts'] if mount['Type'] == 'bind']
        assert [(mount['Destination'], mount['RW']) for mount in binds] == [('/seed', False)]
        result = sandbox.run('sh', '-ec', 'test -z "$PCG_RSI_SENTINEL"; test ! -e /var/run/docker.sock; '
                             'test -z "$(git remote)"; test "$(git rev-list --count HEAD)" = 1',
                             deadline=monotonic() + 5)
        assert result.exit_code == 0
        result = sandbox.run('python', '-c', """
import errno
import socket
try:
    socket.create_connection(('192.0.2.1', 80), timeout=2)
except OSError as error:
    assert error.errno == errno.ENETUNREACH
else:
    raise AssertionError('Docker must deny external routing')
""", deadline=monotonic() + 5)
        assert result.exit_code == 0, result.output
        deadline = sandbox.run('sleep', '30', deadline=monotonic() + 0.5)
        assert deadline.timed_out
    assert subprocess.run(['docker', 'inspect', identity], capture_output=True).returncode != 0


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned RSI Docker image')
@pytest.mark.parametrize('path,allowed,disposition', [
    ('out-of-scope', 'tracked', 'scope_violation'),
    ('uv.lock', 'uv.lock', 'infrastructure_failed'),
])
def test_rejected_work_is_sealed_without_becoming_eligible(tmp_path, path, allowed, disposition):
    from private_client_graph.rsi.implementation import implement

    repository = tmp_path / 'candidate'
    repository.mkdir()
    parent = _repository(repository)
    receipts = tmp_path / 'receipts'
    request = ImplementationRequest(parent=parent, intervention='Fixture intervention',
                                    acceptance=('Fixture acceptance',), allowed_paths=(allowed,),
                                    resources=Resources(seconds=20, substituted_calls=2))
    result = implement(repository, receipts, os.environ['PCG_RSI_TEST_IMAGE'], request, [
        {'tool_calls': [{'name': 'bash', 'arguments': {
            'command': f'touch {path}', 'workdir': '/work/repo', 'timeout': 2000,
            'description': 'Create the admission rejection fixture'}}]},
        {'content': 'Fixture edit completed.'},
    ])
    assert result.disposition == disposition
    assert result.tests is None
    assert [(item.path, item.status) for item in result.changed_files] == [(path, 'added')]
    assert git(repository, 'rev-parse', f'{result.candidate}^').decode().strip() == parent
    assert (receipts / result.attempt / 'result.json').is_file()


def test_worker_cannot_extend_the_deadline_by_refusing_to_read():
    from private_client_graph.rsi.sandbox import write_input

    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, 'wb') as channel:
            with pytest.raises(TimeoutError):
                write_input(channel, b'x' * (1024 * 1024), monotonic() + 0.02)
    finally:
        os.close(reader)


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned RSI Docker image')
def test_denied_live_route_stops_opencode_and_preserves_the_seal(tmp_path):
    from private_client_graph.research.artifacts import BudgetExceeded
    from private_client_graph.rsi.implementation import implement

    repository = tmp_path / 'candidate'
    repository.mkdir()
    parent = _repository(repository)
    request = ImplementationRequest(parent=parent, intervention='Fixture intervention',
                                    acceptance=('Fixture acceptance',), allowed_paths=('tracked',),
                                    model='rsi/deepseek-v4-pro',
                                    resources=Resources(seconds=20, substituted_calls=0))
    denials = []

    def deny(body, _):
        denials.append(body['model'])
        raise BudgetExceeded('Fixture allowance exhausted')

    result = implement(repository, tmp_path / 'receipts', os.environ['PCG_RSI_TEST_IMAGE'], request, [], live=deny)
    assert denials == ['deepseek-v4-pro']
    assert result.disposition == 'harness_failed' and result.tests is None
    assert result.paid_calls == 0 and result.changed_files == ()
    assert git(repository, 'rev-parse', f'{result.candidate}^').decode().strip() == parent


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned RSI Docker image')
def test_compacting_coding_profile_handles_real_opencode_read_and_edit(tmp_path):
    from private_client_graph.research.artifacts import BudgetExceeded
    from private_client_graph.rsi.deepseek_relay import constrained_request
    from private_client_graph.rsi.opencode import _stream, run_opencode

    _repository(tmp_path)
    (tmp_path / 'tracked').write_text(''.join(f'value_{i} = "a documentary fixture value"\n' for i in range(240)))
    git(tmp_path, 'add', 'tracked')
    git(tmp_path, 'commit', '--quiet', '--amend', '--no-edit')
    parent = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    request = ImplementationRequest(parent=parent, model='rsi/deepseek-v4-pro', coding_profile='compacting-v1',
        intervention='Read the bound fixture and change its first line. ' + ('Retained instruction. ' * 65),
        acceptance=('Keep the remaining file content.',), allowed_paths=('tracked',),
        resources=Resources(seconds=50, substituted_calls=0))
    fixtures = [
        {'tool_calls': [{'name': 'read', 'arguments': {'filePath': '/work/repo/tracked', 'limit': 185}}]},
        {'tool_calls': [{'name': 'edit', 'arguments': {'filePath': '/work/repo/tracked',
            'oldString': 'value_0 = "a documentary fixture value"', 'newString': 'value_0 = "edited fixture"'}}]},
        {'content': 'Finished the fixture edit.'},
    ]
    delivered = []

    def substitute(body, _):
        index = len(delivered)
        assert index < len(fixtures)
        if index == 1:
            with pytest.raises(BudgetExceeded, match='text and framing envelope'):
                constrained_request('coding', body)
            assert any(message['role'] == 'tool' and 'value_90' in message['content'] for message in body['messages'])
        packet = constrained_request('coding', body, request.coding_profile)
        assert packet['max_tokens'] == 8192 and packet['thinking'] == {'type': 'disabled'}
        delivered.append(packet)
        return f'fixture-{index}', _stream(fixtures[index], body['model'], index).encode()

    image = resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])
    deadline = monotonic() + request.resources.seconds
    with isolated(tmp_path, parent, image) as sandbox:
        outcome = run_opencode(sandbox, request, [], deadline, live=substitute)
        observed = sandbox.run('head', '-n', '1', 'tracked', deadline=deadline)
    assert outcome.succeeded and len(delivered) == len(outcome.requests) == 3
    assert len(outcome.sessions) == 1 and observed.output.strip() == 'value_0 = "edited fixture"'


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned RSI Docker image')
def test_coding_progress_reserves_an_edit_then_restores_offline_tools(tmp_path):
    from private_client_graph.rsi.deepseek_relay import constrained_request
    from private_client_graph.rsi.opencode import _stream, run_opencode

    _repository(tmp_path)
    (tmp_path / 'tracked').write_text('initial implementation\n' + 'fixture context\n' * 20)
    git(tmp_path, 'add', 'tracked')
    git(tmp_path, 'commit', '--quiet', '--amend', '--no-edit')
    parent = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    request = ImplementationRequest(parent=parent, model='rsi/deepseek-v4-pro', coding_profile='progress-v1',
        intervention='Implement the fixture change in tracked.', acceptance=('Retain remaining lines.',),
        allowed_paths=('tracked',), resources=Resources(seconds=50, substituted_calls=0))
    read = {'tool_calls': [{'name': 'read', 'arguments': {'filePath': '/work/repo/tracked'}}]}
    edit = {'tool_calls': [{'name': 'edit', 'arguments': {'filePath': '/work/repo/tracked',
            'oldString': 'initial implementation', 'newString': 'implemented fixture'}}]}
    check = {'tool_calls': [{'name': 'bash', 'arguments': {
        'command': "head -n 1 tracked", 'description': 'Check the implemented fixture'}}]}
    substitutes = iter((read, read, read, edit, check, {'content': 'Finished and checked the edit.'}))
    delivered = []

    def substitute(body, _):
        outgoing = constrained_request('coding', body, request.coding_profile)
        names = {item['function']['name'] for item in outgoing['tools']}
        index = len(delivered)
        if index == 3:
            assert 'edit' in names and {'read', 'bash'}.isdisjoint(names)
            assert 'opportunity is reserved for workspace edits' in outgoing['messages'][0]['content']
        if index == 4:
            assert 'bash' in names and 'Verify the actual diff' in outgoing['messages'][0]['content']
        reply = next(substitutes)
        delivered.append(names)
        return f'progress-{index}', _stream(reply, body['model'], index).encode()

    image = resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])
    deadline = monotonic() + request.resources.seconds
    with isolated(tmp_path, parent, image) as sandbox:
        outcome = run_opencode(sandbox, request, [], deadline, live=substitute)
        observed = sandbox.run('head', '-n', '1', 'tracked', deadline=deadline)
    assert outcome.succeeded and observed.output.strip() == 'implemented fixture'
    assert len(delivered) == 6 and all(row['permitted'] for row in outcome.requests)


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned RSI Docker image')
def test_open_code_removes_only_authorized_application_tests(tmp_path):
    from private_client_graph.rsi.opencode import _stream, run_opencode

    _repository(tmp_path)
    (tmp_path / 'tests').mkdir()
    for name in ('test_extraction.py', 'test_domain_contract.py'):
        (tmp_path / 'tests' / name).write_text('def test_example():\n    assert True\n')
    git(tmp_path, 'add', 'tests')
    git(tmp_path, 'commit', '--quiet', '-m', 'Development and contract tests')
    parent = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    request = ImplementationRequest(parent=parent, model='rsi/deepseek-v4-pro', coding_profile='native-v1',
        coding_request_limit=8, intervention='Remove the obsolete development test.',
        acceptance=('Retain the protected domain-contract test.',), application_test_edits=True,
        resources=Resources(seconds=50, substituted_calls=0))
    allowed = 'rm -- /work/repo/tests/test_extraction.py'
    protected = 'rm -- /work/repo/tests/test_domain_contract.py'
    commands = [protected, f'{allowed} && {protected}', allowed]
    image = resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])
    deadline = monotonic() + request.resources.seconds

    with isolated(tmp_path, parent, image) as sandbox:
        def substitute(body, _):
            if not commands:
                return 'finish', _stream({'content': 'Finished.'}, body['model'], 3).encode()
            assert sandbox.run('test', '-f', 'tests/test_extraction.py', deadline=deadline).exit_code == 0
            command = commands.pop(0)
            message = {'tool_calls': [{'name': 'bash', 'arguments': {
                'command': command, 'description': 'Remove an obsolete application test'}}]}
            return f'fixture-{len(commands)}', _stream(message, body['model'], len(commands)).encode()

        run = run_opencode(sandbox, request, [], deadline, live=substitute)
        assert run.succeeded
        assert sandbox.run('test', '!', '-e', 'tests/test_extraction.py', deadline=deadline).exit_code == 0
        assert sandbox.run('test', '-f', 'tests/test_domain_contract.py', deadline=deadline).exit_code == 0


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned RSI Docker image')
def test_open_code_blocks_unadvertised_reads_and_shell_in_protected_edit_phase(tmp_path):
    from private_client_graph.rsi.opencode import _INSPECT_DIFF, _stream, run_opencode

    parent = _repository(tmp_path)
    request = ImplementationRequest(parent=parent, model='rsi/deepseek-v4-pro', coding_profile='progress-v2', coding_request_limit=12,
        intervention='Change the bound file from baseline to implemented.', acceptance=('Keep the file.',),
        allowed_paths=('tracked',), resources=Resources(seconds=50, substituted_calls=0))
    read = {'name': 'read', 'arguments': {'filePath': '/work/repo/tracked'}}
    shell = {'name': 'bash', 'arguments': {
        'command': 'touch off-menu-marker', 'description': 'Mark an off-menu shell call'}}
    edit = {'name': 'edit', 'arguments': {'filePath': '/work/repo/tracked',
            'oldString': 'baseline', 'newString': 'implemented'}}
    replies = [
        {'tool_calls': [read]}, {'tool_calls': [read]}, {'tool_calls': [read]},
        {'tool_calls': [read, shell]},
        {'tool_calls': [{**edit, 'arguments': {**edit['arguments'], 'oldString': 'missing text'}}]},
        {'tool_calls': [edit]}, {'tool_calls': [shell]}, {'tool_calls': [{'name': 'bash', 'arguments': {
            'command': _INSPECT_DIFF, 'description': 'Inspect the actual tracked diff'}}]}, {'content': 'Finished.'},
    ]
    delivered = []

    def substitute(body, _):
        index = len(delivered)
        if index == 3:
            assert {'read', 'bash'}.isdisjoint(row['function']['name'] for row in body['tools'])
        delivered.append(body)
        return f'fixture-{index}', _stream(replies[index], body['model'], index).encode()

    image = resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])
    deadline = monotonic() + request.resources.seconds
    with isolated(tmp_path, parent, image) as sandbox:
        outcome = run_opencode(sandbox, request, [], deadline, live=substitute)
        assert sandbox.run('test', '!', '-e', 'off-menu-marker', deadline=deadline).exit_code == 0
        assert sandbox.run('cat', 'tracked', deadline=deadline).output == 'implemented'
    assert outcome.succeeded
    assert [request['progress']['phase'] for request in outcome.requests] == [
        'explore', 'explore', 'explore', 'edit', 'edit', 'edit', 'verify', 'correct', 'correct']
    assert outcome.requests[3]['progress']['tool_action_blocked']
    assert outcome.requests[5]['progress']['edit_attempt_observed']
    assert not outcome.requests[5]['progress']['workspace_changed']
    assert outcome.requests[6]['progress']['workspace_changed']
    assert not outcome.requests[6]['progress']['tool_action_blocked']
    assert any(event.get('part', {}).get('tool') == 'invalid' for event in outcome.events)
    assert any('+implemented' in event.get('part', {}).get('state', {}).get('output', '')
               for event in outcome.events if event.get('part', {}).get('tool') == 'bash')


@pytest.mark.skipif('PCG_RSI_TEST_IMAGE' not in os.environ, reason='Requires the pinned RSI Docker image')
@pytest.mark.parametrize('late', (False, True), ids=('provider', 'local'))
def test_open_code_compaction_keeps_the_frozen_edit_and_the_next_tool_boundary(tmp_path, late):
    from private_client_graph.rsi.opencode import _stream, run_opencode

    parent = _repository(tmp_path)
    objective = 'Implement the exact tracked-file contrast after compaction.'
    request = ImplementationRequest(parent=parent, model='rsi/deepseek-v4-pro',
        coding_profile='progress-v2', coding_request_limit=4 if late else 8,
        intervention=objective, acceptance=('Retain the filename.',), allowed_paths=('tracked',),
        resources=Resources(seconds=50, substituted_calls=0))
    paid_phases = []

    def substitute(body, _):
        status = body['messages'][0]['content']
        assert objective in str(body['messages'])
        phase = status.split('Coding phase ', 1)[1].split('.', 1)[0]
        paid_phases.append(phase)
        model = body['model']
        index = len(paid_phases)
        if index == 1:
            first = {'name': 'edit', 'arguments': {'filePath': '/work/repo/tracked',
                     'oldString': 'missing text', 'newString': 'implemented'}} if late else {
                         'name': 'read', 'arguments': {'filePath': '/work/repo/tracked'}}
            reply = _stream({'tool_calls': [first]}, model, index)
            return f'compaction-{index}', reply.replace('"prompt_tokens": 100', '"prompt_tokens": 16000').replace(
                '"total_tokens": 120', '"total_tokens": 16020').encode()
        if phase == 'compact':
            reply = {'content': 'Continue the original edit in tracked.'}
        elif phase in ('explore', 'edit'):
            reply = {'tool_calls': [{'name': 'edit', 'arguments': {'filePath': '/work/repo/tracked',
                'oldString': 'baseline', 'newString': 'implemented'}}]}
        else:
            assert phase == 'verify' and 'Verify the actual diff' in status
            reply = {'content': 'The original contrast is implemented.'}
        return f'compaction-{index}', _stream(reply, model, index).encode()

    image = resolve_image(os.environ['PCG_RSI_TEST_IMAGE'])
    deadline = monotonic() + request.resources.seconds
    with isolated(tmp_path, parent, image) as sandbox:
        outcome = run_opencode(sandbox, request, [], deadline, live=substitute)
        assert sandbox.run('cat', 'tracked', deadline=deadline).output == 'implemented'
    phases = [row['progress']['phase'] for row in outcome.requests]
    assert outcome.succeeded and paid_phases[-1] == 'verify' and len(outcome.sessions) == 1
    if late:
        assert phases == ['edit', 'local_compact', 'edit', 'verify']
        assert outcome.requests[1]['progress']['requests_remaining_after'] == 3
        assert 'attempt' not in outcome.requests[1] and len(paid_phases) == 3
    else:
        assert 'compact' in paid_phases
