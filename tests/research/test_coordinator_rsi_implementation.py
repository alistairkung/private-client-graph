from contextlib import contextmanager
from io import BytesIO
import json
import tarfile

import httpx
import pytest

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.coordinator.agent import run_study
from private_client_graph.research.coordinator.authority import RSI_IMPLEMENTATION, available, implementation_budget
from private_client_graph.research.coordinator.rsi_contracts import RsiImplementationGrant
from private_client_graph.research.coordinator.rsi_implementation import ImplementationTransport
from private_client_graph.research.coordinator.study import study_directory, verify_study
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi import implementation
from private_client_graph.rsi.contracts import ImplementationRequest, ProcessResult, Resources
from private_client_graph.rsi.git_store import git
from private_client_graph.rsi.opencode import CodingRun

from test_research_coordinator import approval, call


_IMAGE = '5' * 64
_BODY = {'model': 'deepseek-v4-pro', 'messages': [{'role': 'user', 'content': 'Synthetic implementation.'}]}


def _owner_grant(tmp_path):
    repository = tmp_path / 'candidate'
    repository.mkdir()
    git(repository, 'init', '--quiet')
    git(repository, 'commit', '--quiet', '--allow-empty', '-m', 'baseline')
    parent = git(repository, 'rev-parse', 'HEAD').decode().strip()
    tree = git(repository, 'rev-parse', 'HEAD^{tree}').decode().strip()
    return RsiImplementationGrant(repository=repository, parent_tree=tree, image=_IMAGE, attempts=2,
        request=ImplementationRequest(parent=parent, intervention='Try the bounded synthetic change',
            acceptance=('Run offline tests',), allowed_paths=('candidate.py',), model='rsi/deepseek-v4-pro',
            resources=Resources(substituted_calls=0)))


def _no_provider(_):
    raise AssertionError('No native Case or Evaluation provider is expected')


def _stubs(monkeypatch, *, after_delivery=lambda: None):
    class Sandbox:
        def archive(self, destination):
            content = b'VALUE = "synthetic"\n'
            with tarfile.open(destination, 'w') as archive:
                info = tarfile.TarInfo('candidate.py')
                info.size = len(content)
                archive.addfile(info, BytesIO(content))

        def run(self, *args, deadline):
            assert args == ('uv', 'run', '--locked', '--offline', 'pytest')
            return ProcessResult(exit_code=0, output='Offline tests passed')

    @contextmanager
    def isolate(repository, commit, image):
        assert image == f'sha256:{_IMAGE}'
        yield Sandbox()

    def run_opencode(sandbox, request, fixtures, deadline, live):
        assert not fixtures and request.model == 'rsi/deepseek-v4-pro'
        attempt, value = live(_BODY, deadline)
        assert value.endswith(b'data: [DONE]\n\n')
        after_delivery()
        return CodingRun([ProcessResult(exit_code=0, output='')], [], ['fixture-session'],
                         [{'body': _BODY, 'permitted': True, 'attempt': attempt}])

    monkeypatch.setattr(implementation, 'resolve_image', lambda image: image)
    monkeypatch.setattr(implementation, 'isolated', isolate)
    monkeypatch.setattr(implementation, 'run_opencode', run_opencode)


def _mock_provider(root, dispatched):
    def send(request):
        directory = study_directory(root)
        job = directory / RSI_IMPLEMENTATION
        authorization = read_record(job / 'authority.json')['authorization']
        reservation, = (directory.parent / 'reservations').glob(f'{authorization}-*.json')
        record = read_record(reservation)
        assert record['attempt_id'] in reservation.name
        assert read_record(directory / 'capacity' / f'{RSI_IMPLEMENTATION}.json')['bound'] == (
            implementation_budget(2).model_dump(mode='json'))
        packet = json.loads(request.content)
        assert read_record(job / 'receipts' / f"{record['attempt_id']}.request.json") == packet
        assert record['request_sha256'] == value_digest(packet)
        assert request.headers['Authorization'] == 'Bearer fixture-key'
        assert b'fixture-key' not in request.content
        dispatched.append(request)
        packet = {'model': 'deepseek-v4-pro', 'choices': [],
                  'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}
        return httpx.Response(200, content=f'data: {json.dumps(packet)}\n\ndata: [DONE]\n\n')
    return httpx.MockTransport(send)


def _reason(*calls, tool_available=True):
    pending = iter(calls)

    def dispatch(packet):
        assert ('implement_rsi' in {entry['function']['name'] for entry in packet.tools}) == tool_available
        return next(pending)
    return dispatch


def _run(root, reason, transport=None):
    return run_study(root, reason=reason, case_provider=_no_provider, candidate=_no_provider, rsi_transport=transport)


def _finish():
    return call('finish', reason='no_useful_action', interpretation='Implementation dispatch reconciled.')


def test_native_implementation_reserves_before_dispatch_and_verifies_replay(tmp_path, monkeypatch):
    root = tmp_path / 'study'
    grant = _owner_grant(tmp_path)
    plan = approval(root, rsi_implementation=grant)
    _stubs(monkeypatch)
    dispatched = []
    with httpx.Client(transport=_mock_provider(root, dispatched)) as client:
        _run(root, _reason(call('implement_rsi', stage='implementation'),
                           call('implement_rsi', stage='implementation'), _finish()),
             ImplementationTransport(client, 'fixture-key'))

    directory = study_directory(root)
    first = read_record(directory / 'turns' / '000000' / 'outcome.json')
    assert first == read_record(directory / 'turns' / '000001' / 'outcome.json')
    assert first['status'] == 'accepted', first
    verified = verify_study(root)['rsi_implementation']
    assert verified == first['result']
    assert verified['implementation']['disposition'] == 'passed'
    assert verified['state'] == 'sealed' and verified['reserved_attempts'] == len(dispatched) == 1
    assert verified['maximum_reserved_usd'] == str(implementation_budget(1).usd)
    assert available(root, plan).attempts == plan.spec.attempts - 4

    job = directory / RSI_IMPLEMENTATION
    path, = (job / 'receipts').glob('*.response.json')
    receipt = read_record(path)
    receipt['body'] += 'tampered'
    path.write_text(json.dumps(receipt))
    with pytest.raises(JournalIntegrityError, match='retained request or response'):
        verify_study(root)


def test_interrupted_implementation_keeps_its_shared_charge_without_redispatch(tmp_path, monkeypatch):
    class Interrupted(BaseException):
        pass

    def stop():
        raise Interrupted

    root = tmp_path / 'study'
    plan = approval(root, rsi_implementation=_owner_grant(tmp_path))
    _stubs(monkeypatch, after_delivery=stop)
    dispatched = []
    with httpx.Client(transport=_mock_provider(root, dispatched)) as client:
        transport = ImplementationTransport(client, 'fixture-key')
        with pytest.raises(Interrupted):
            _run(root, _reason(call('implement_rsi', stage='implementation')), transport)
        _run(root, _reason(_finish()), transport)

    verified = verify_study(root)['rsi_implementation']
    assert verified['state'] == 'interrupted' and verified['implementation'] is None
    assert verified['reserved_attempts'] == len(dispatched) == 1
    assert available(root, plan).attempts == plan.spec.attempts - 3


def test_implementation_requires_grant_and_trusted_transport(tmp_path):
    grant = _owner_grant(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(_no_provider)) as client:
        setups = ((tmp_path / 'missing-provider', {'rsi_implementation': grant}, None),
                  (tmp_path / 'missing-grant', {}, ImplementationTransport(client, 'unused')))
        for root, overrides, transport in setups:
            approval(root, **overrides)
            _run(root, _reason(call('implement_rsi', stage='implementation'), _finish(), tool_available=False), transport)
            directory = study_directory(root)
            outcome = read_record(directory / 'turns' / '000000' / 'outcome.json')
            assert outcome == {'status': 'rejected', 'reason': 'Select a tool offered in the current turn'}
            assert not (directory / RSI_IMPLEMENTATION).exists()



def test_mismatched_parent_tree_cannot_reach_rsi_dispatch(tmp_path):
    root = tmp_path / 'study'
    grant = _owner_grant(tmp_path).model_copy(update={'parent_tree': 'a' * 40})
    approval(root, rsi_implementation=grant)
    with httpx.Client(transport=httpx.MockTransport(_no_provider)) as client:
        _run(root, _reason(call('implement_rsi', stage='implementation'), _finish()),
             ImplementationTransport(client, 'fixture-key'))
    directory = study_directory(root)
    outcome = read_record(directory / 'turns' / '000000' / 'outcome.json')
    assert outcome['status'] == 'rejected'
    assert 'approved parent tree' in outcome['reason']
    assert not (directory / RSI_IMPLEMENTATION).exists()


def test_preflight_reserves_tool_selection_beyond_implementation_and_interpretation(tmp_path):
    grant = _owner_grant(tmp_path)
    implementation_and_interpretation = grant.attempts + 2
    with pytest.raises(ValueError, match='tool selection and protected interpretation'):
        approval(tmp_path / 'shortfall', rsi_implementation=grant, attempts=implementation_and_interpretation)
    plan = approval(tmp_path / 'exact-fit', rsi_implementation=grant, attempts=implementation_and_interpretation + 1)
    assert plan.spec.attempts == grant.attempts + plan.spec.interpretation_turns + 1
