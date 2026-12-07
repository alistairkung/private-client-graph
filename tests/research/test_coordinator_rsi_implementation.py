from contextlib import contextmanager
from io import BytesIO
import json
import tarfile

import httpx
import pytest

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.coordinator.agent import run_study
from private_client_graph.research.coordinator.authority import RSI_IMPLEMENTATION, ProviderLimits, available, implementation_budget
from private_client_graph.research.coordinator import rsi_implementation
from private_client_graph.research.coordinator.rsi_contracts import RsiImplementationGrant
from private_client_graph.research.coordinator.rsi_implementation import ImplementationTransport
from private_client_graph.research.coordinator.study import study_directory, verify_study
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi import implementation
from private_client_graph.rsi.contracts import ImplementationRequest, ProcessResult, Resources
from private_client_graph.rsi.git_store import git
from private_client_graph.rsi.opencode import CodingRun
from private_client_graph.rsi.scope import ENTRY
from private_client_graph.rsi.test_authority import (
    AcceptanceScenario, ApplicationRegression, IndependentAcceptance, TestAuthority as OwnerTestAuthority,
    TrustedTestReceipt,
)

from test_research_coordinator import approval, call


_IMAGE = '5' * 64
_BODY = {'model': 'deepseek-v4-pro', 'messages': [{'role': 'user', 'content': 'Synthetic implementation.'}]}
_APPLICATION = 'private_client_graph/extraction/new_stage.py'
_BASELINE_ENTRY = b'''
def analyze(sources, client):
    return None

def main():
    return None

def _complete(request):
    return request

def _write(packet):
    return packet
'''


def _owner_grant(tmp_path, *, documents=None):
    repository = tmp_path / 'candidate'
    repository.mkdir()
    git(repository, 'init', '--quiet')
    entry = repository / ENTRY
    entry.parent.mkdir()
    entry.write_bytes(_BASELINE_ENTRY)
    for name, content in (documents or {}).items():
        path = repository / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    git(repository, 'add', '.')
    git(repository, 'commit', '--quiet', '-m', 'baseline')
    parent = git(repository, 'rev-parse', 'HEAD').decode().strip()
    tree = git(repository, 'rev-parse', 'HEAD^{tree}').decode().strip()
    return RsiImplementationGrant(repository=repository, parent_tree=tree, image=_IMAGE, attempts=2,
        request=ImplementationRequest(parent=parent, intervention='Try the bounded synthetic change',
            acceptance=('Keep an empty extraction empty',), model='rsi/deepseek-v4-pro',
            resources=Resources(substituted_calls=0)),
        test_authority=OwnerTestAuthority(baseline=parent, baseline_tree=tree, regression_tests=3,
            acceptance={'empty': AcceptanceScenario(
                sources=({'id': 'synthetic-note', 'title': 'Note', 'text': 'No relationships.'},),
                responses=((),), outcome='scored', prediction={'relationships': []})}))


def _no_provider(_):
    raise AssertionError('No native Case or Evaluation provider is expected')


def _stubs(monkeypatch, *, after_delivery=lambda: None, development=0, regression=3, acceptance=True,
           edits=None, model='deepseek-v4-pro', documents=None, use_development=False):
    changes = {_APPLICATION: b'VALUE = "synthetic"\n', 'tests/test_new_stage.py': b'def test_new(): pass\n'}
    if edits is not None:
        changes = edits

    class Sandbox:
        def archive(self, destination):
            briefing = {name: content.encode() for name, content in (documents or {}).items()}
            snapshot = {ENTRY: _BASELINE_ENTRY, **briefing, **changes}
            with tarfile.open(destination, 'w') as archive:
                for path, content in snapshot.items():
                    info = tarfile.TarInfo(path)
                    info.size = len(content)
                    archive.addfile(info, BytesIO(content))

        def run(self, *args, deadline):
            assert args == ('uv', 'run', '--locked', '--offline', 'pytest')
            return ProcessResult(exit_code=development, output='Candidate development report')

    @contextmanager
    def isolate(repository, commit, image):
        assert image == f'sha256:{_IMAGE}'
        yield Sandbox()

    def run_opencode(sandbox, request, fixtures, deadline, live, *, ask_research=None, development=None):
        assert not fixtures and request.model == f'rsi/{model}'
        body = _BODY | {'model': model}
        audit = {}
        local = []
        if request.coding_profile == 'progress-v2':
            from private_client_graph.rsi.opencode import coding_progress

            body = {**_BODY, 'messages': [{'role': 'system', 'content': 'OpenCode fixture'}, *_BODY['messages']],
                    'tools': [{'type': 'function', 'function': {'name': 'edit', 'parameters': {'type': 'object'}}}]}
            progress = coding_progress(request)
            compact = {**body, 'tools': []}
            _, observation = progress.prepare(compact, None)
            assert observation['phase'] == 'local_compact'
            local.append({'body': compact, 'permitted': True, 'progress': observation})
            packet, step = progress.prepare(body, None)
            audit = {'progress': {**step, 'tool_action_blocked': False}}
        elif request.coding_profile == 'native-v1':
            from private_client_graph.rsi.opencode import NativeCodingAuthority

            packet = NativeCodingAuthority(request).prepare(body)
        else:
            packet = body
        attempt, value = live(packet, deadline)
        assert value.endswith(b'data: [DONE]\n\n')
        if use_development:
            assert development is not None
            _, reply = development({'model': 'deepseek-flash', 'messages': [
                {'role': 'user', 'content': 'Application development fixture.'}]}, deadline)
            assert json.loads(reply)['model'] == 'deepseek-flash'
        after_delivery()
        return CodingRun([ProcessResult(exit_code=0, output='')], [], ['fixture-session'],
                         [*local, {'body': body, 'permitted': True, 'attempt': attempt, **audit}])

    def trusted_tests(repository, authority, commitment, target):
        assert target.candidate != authority.baseline and target.image == _IMAGE
        assert git(repository, 'rev-parse', f'{target.candidate}^{{tree}}').decode().strip() == target.tree
        return TrustedTestReceipt(commitment=commitment, target=target,
            application=ApplicationRegression(baseline=authority.baseline, baseline_tree=authority.baseline_tree,
                candidate=target.candidate, image=target.image, exit_code=0, passed_tests=regression),
            acceptance=IndependentAcceptance(scenarios={name: acceptance for name in authority.scenarios}))

    monkeypatch.setattr(implementation, 'resolve_image', lambda image: image)
    monkeypatch.setattr(implementation, 'isolated', isolate)
    monkeypatch.setattr(implementation, 'run_opencode', run_opencode)
    monkeypatch.setattr(rsi_implementation, 'run_trusted_tests', trusted_tests)


def _mock_provider(root, dispatched, *, budget=implementation_budget(2)):
    def send(request):
        directory = study_directory(root)
        job = directory / RSI_IMPLEMENTATION
        authorization = read_record(job / 'authority.json')['authorization']
        packet = json.loads(request.content)
        digest = value_digest(packet)
        reservations = (directory.parent / 'reservations').glob(f'{authorization}-*.json')
        record, = (row for path in reservations if (row := read_record(path))['request_sha256'] == digest)
        assert read_record(directory / 'capacity' / f'{RSI_IMPLEMENTATION}.json')['bound'] == (
            budget.model_dump(mode='json'))
        assert read_record(job / 'receipts' / f"{record['attempt_id']}.request.json") == packet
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
    seal = read_record(directory / RSI_IMPLEMENTATION / 'seal.json')
    tests = read_record(directory / RSI_IMPLEMENTATION / 'trusted-tests.json')
    assert verified['implementation']['trusted_tests'] == seal['trusted_tests'] == value_digest(tests)
    assert tests['target']['tree'] == verified['implementation']['tree']
    assert tests['application']['baseline_tree'] == grant.parent_tree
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


def test_preflight_requires_independent_test_authority(tmp_path):
    grant = _owner_grant(tmp_path).model_copy(update={'test_authority': None})
    with pytest.raises(ValueError, match='trusted test authority'):
        approval(tmp_path / 'study', rsi_implementation=grant)


def test_wrong_trusted_suite_is_rejected_before_coding_dispatch(tmp_path):
    root = tmp_path / 'study'
    grant = _owner_grant(tmp_path)
    grant = grant.model_copy(update={'test_authority': grant.test_authority.model_copy(
        update={'baseline_tree': 'a' * 40})})
    approval(root, rsi_implementation=grant)
    with httpx.Client(transport=httpx.MockTransport(_no_provider)) as client:
        _run(root, _reason(call('implement_rsi', stage='implementation'), _finish()),
             ImplementationTransport(client, 'fixture-key'))
    outcome = read_record(study_directory(root) / 'turns' / '000000' / 'outcome.json')
    assert outcome['status'] == 'rejected'
    assert 'committed baseline tree' in outcome['reason']
    assert not (study_directory(root) / RSI_IMPLEMENTATION).exists()


@pytest.mark.parametrize(('development', 'regression', 'acceptance', 'disposition'), [
    (1, 3, True, 'passed'),
    (0, 2, True, 'tests_failed'),
    (0, 3, False, 'tests_failed'),
])
def test_only_owner_verdicts_determine_admission(tmp_path, monkeypatch, development, regression, acceptance,
                                                disposition):
    root = tmp_path / 'study'
    approval(root, rsi_implementation=_owner_grant(tmp_path))
    _stubs(monkeypatch, development=development, regression=regression, acceptance=acceptance)
    with httpx.Client(transport=_mock_provider(root, [])) as client:
        _run(root, _reason(call('implement_rsi', stage='implementation'), _finish()),
             ImplementationTransport(client, 'fixture-key'))
    result = verify_study(root)['rsi_implementation']['implementation']
    assert result['disposition'] == disposition
    assert result['development_disposition'] == ('tests_failed' if development else 'passed')


@pytest.mark.parametrize('path', [
    'private_client_graph/graph.py', 'private_client_graph/research/accounting.py', 'uv.lock',
])
def test_default_application_scope_preserves_protected_boundaries(tmp_path, monkeypatch, path):
    root = tmp_path / 'study'
    approval(root, rsi_implementation=_owner_grant(tmp_path))
    _stubs(monkeypatch, edits={_APPLICATION: b'VALUE = 1\n', path: b'protected change\n'})
    monkeypatch.setattr(rsi_implementation, 'run_trusted_tests', _no_provider)
    with httpx.Client(transport=_mock_provider(root, [])) as client:
        _run(root, _reason(call('implement_rsi', stage='implementation'), _finish()),
             ImplementationTransport(client, 'fixture-key'))
    outcome = verify_study(root)['rsi_implementation']['implementation']
    assert outcome['disposition'] == 'scope_violation'
    assert 'trusted_tests' not in outcome


@pytest.mark.parametrize('tamper', ['missing', 'changed', 'foreign_image', 'foreign_tree', 'foreign_authority',
                                    'foreign_acceptance'])
def test_replay_requires_intact_owner_evidence_for_the_exact_runtime(tmp_path, monkeypatch, tamper):
    root = tmp_path / 'study'
    approval(root, rsi_implementation=_owner_grant(tmp_path))
    _stubs(monkeypatch)
    with httpx.Client(transport=_mock_provider(root, [])) as client:
        _run(root, _reason(call('implement_rsi', stage='implementation'), _finish()),
             ImplementationTransport(client, 'fixture-key'))
    job = study_directory(root) / RSI_IMPLEMENTATION
    path = job / 'trusted-tests.json'
    if tamper == 'missing':
        path.unlink()
    else:
        document = read_record(path)
        if tamper == 'changed':
            document['application']['passed_tests'] = 4
        else:
            if tamper == 'foreign_image':
                document['target']['image'] = 'a' * 64
            elif tamper == 'foreign_tree':
                document['target']['tree'] = 'a' * 40
            elif tamper == 'foreign_authority':
                document['commitment'] = 'a' * 64
            else:
                document['acceptance']['scenarios'] = {'other': True}
            seal = read_record(job / 'seal.json')
            seal['trusted_tests'] = value_digest(document)
            (job / 'seal.json').write_text(json.dumps(seal))
        path.write_text(json.dumps(document))
    with pytest.raises(JournalIntegrityError, match='trusted tests'):
        verify_study(root)


@pytest.mark.parametrize(('edit', 'allowed'), [
    ({_APPLICATION: b'VALUE = 1\n'}, False),
    ({ENTRY: _BASELINE_ENTRY.replace(b'return None', b'return []', 1), 'tests/test_retry.py': b'def test_new(): pass\n'},
     True),
    ({ENTRY: _BASELINE_ENTRY.replace(b'def main():', b'def main(other=None):')}, False),
    ({'tests/test_retry.py': b'def test_new(): pass\n'}, False),
])
def test_retry_pilot_scope_is_an_explicit_intervention_option(tmp_path, monkeypatch, edit, allowed):
    root = tmp_path / 'study'
    grant = _owner_grant(tmp_path)
    grant = RsiImplementationGrant.model_validate({
        **grant.model_dump(), 'request': {**grant.request.model_dump(), 'edit_scope': 'retry_pilot'},
        'test_authority': {**grant.test_authority.model_dump(), 'acceptance': 'retry_pilot'},
    })
    approval(root, rsi_implementation=grant)
    _stubs(monkeypatch, edits=edit)
    with httpx.Client(transport=_mock_provider(root, [])) as client:
        _run(root, _reason(call('implement_rsi', stage='implementation'), _finish()),
             ImplementationTransport(client, 'fixture-key'))
    outcome = verify_study(root)['rsi_implementation']['implementation']
    assert outcome['disposition'] == ('passed' if allowed else 'scope_violation')
    assert ('trusted_tests' in outcome) == allowed


def _coding_only_approval(root, grant, harness, monkeypatch):
    request = ImplementationRequest.model_validate({**grant.request.model_dump(), 'harness': harness,
        'coding_profile': 'native-v1', 'coding_request_limit': 4})
    grant = grant.model_copy(update={'request': request, 'attempts': 4})
    budget = implementation_budget(4, 'native-v1')
    monkeypatch.setattr(rsi_implementation, 'resolve_image', lambda image: image)
    return approval(root, rsi_implementation=grant, coding_only_root=root, case_policy=None,
                    attempts=4, max_usd=budget.usd, provider_limits=ProviderLimits(deepseek=budget.usd))


@pytest.mark.parametrize('harness', ['opencode', 'deep-agents'])
def test_coding_only_runs_admission_and_replays_without_reasoning_or_evaluation(tmp_path, monkeypatch, harness):
    root = tmp_path / 'study'
    plan = _coding_only_approval(root, _owner_grant(tmp_path), harness, monkeypatch)
    assert plan.operations == ('rsi_live_implementation',)
    assert not plan.interpretation.attempts
    _stubs(monkeypatch)
    if harness == 'deep-agents':
        from private_client_graph.rsi import sdk_coding

        def sdk_run(sandbox, request, fixtures, deadline, live):
            assert request.harness == 'deep-agents' and not fixtures
            attempt, _ = live(_BODY, deadline)
            return CodingRun([], [], ['sdk-fixture'], [
                {'body': _BODY, 'permitted': True, 'attempt': attempt, 'sdk_phase': 'compact'}])

        monkeypatch.setattr(sdk_coding, 'run_deep_agents', sdk_run)
    dispatched = []
    with httpx.Client(transport=_mock_provider(root, dispatched, budget=plan.spec.budget)) as client:
        transport = ImplementationTransport(client, 'fixture-key')
        _run(root, _no_provider, transport)
        _run(root, _no_provider, transport)

    assert len(dispatched) == 1
    replay = verify_study(root)
    implementation = replay['rsi_implementation']
    assert implementation['implementation']['disposition'] == 'passed'
    assert implementation['implementation']['trusted_tests']
    assert implementation['maximum_reserved_usd'] == str(implementation_budget(1, 'native-v1').usd)
    assert available(root, plan).attempts == 3
    directory = study_directory(root)
    assert not list((directory / 'turns').glob('*')) and not list((directory / 'rounds').glob('*'))


def test_sdk_interruption_after_uncertain_receipt_reconciles_without_dispatch(tmp_path, monkeypatch):
    from private_client_graph.research.artifacts import BudgetExceeded
    from private_client_graph.rsi import sdk_coding

    class WorkerInterrupted(BaseException):
        pass

    root = tmp_path / 'study'
    plan = _coding_only_approval(root, _owner_grant(tmp_path), 'deep-agents', monkeypatch)
    _stubs(monkeypatch)
    dispatched = []

    def sdk_run(sandbox, request, fixtures, deadline, live):
        with pytest.raises(BudgetExceeded, match='Unable to reconcile'):
            live(_BODY, deadline)
        raise WorkerInterrupted

    def uncertain(request):
        dispatched.append(request)
        raise httpx.ReadTimeout('Substituted provider lost the response')

    monkeypatch.setattr(sdk_coding, 'run_deep_agents', sdk_run)
    with httpx.Client(transport=httpx.MockTransport(uncertain)) as client:
        with pytest.raises(WorkerInterrupted):
            _run(root, _no_provider, ImplementationTransport(client, 'fixture-key'))
    with httpx.Client(transport=httpx.MockTransport(_no_provider)) as client:
        _run(root, _no_provider, ImplementationTransport(client, 'fixture-key'))

    verified = verify_study(root)['rsi_implementation']
    assert verified['state'] == 'interrupted' and verified['implementation'] is None
    assert verified['reserved_attempts'] == len(dispatched) == 1
    assert available(root, plan).attempts == 3
    status = rsi_implementation.coding_status(root, study_directory(root), plan, RSI_IMPLEMENTATION)
    assert status['requests']['uncertain'] == 1 and status['requests']['remaining'] == 3


def test_coding_only_capacity_gate_rejects_downstream_authority(tmp_path, monkeypatch):
    from private_client_graph.research.coordinator.authority import Budget, CapacityError, reserve_capacity

    root = tmp_path / 'study'
    plan = _coding_only_approval(root, _owner_grant(tmp_path), 'opencode', monkeypatch)
    with pytest.raises(CapacityError, match='exactly one implementation operation'):
        reserve_capacity(root, 'misrouted-evaluation', 'a' * 64, Budget(), protected=Budget(), kind='evaluation')
    assert available(root, plan) == plan.spec.budget


def test_native_opencode_exact_limit_replays_the_paid_requests_and_local_denial(tmp_path, monkeypatch):
    from private_client_graph.research.artifacts import BudgetExceeded
    from private_client_graph.rsi.opencode import NativeCodingAuthority

    root = tmp_path / 'study'
    plan = _coding_only_approval(root, _owner_grant(tmp_path), 'opencode', monkeypatch)
    _stubs(monkeypatch, edits={})

    def coding_at_cap(sandbox, request, fixtures, deadline, live):
        gate = NativeCodingAuthority(request)
        rows = []
        for _ in range(4):
            identity, _ = live(gate.prepare(_BODY), deadline)
            rows.append({'body': _BODY, 'permitted': True, 'attempt': identity})
        with pytest.raises(BudgetExceeded, match='request limit') as denied:
            gate.prepare(_BODY)
        rows.append({'body': _BODY, 'permitted': False, 'denial': str(denied.value)})
        return CodingRun([ProcessResult(exit_code=None, output='')], [], ['fixture-session'], rows)

    monkeypatch.setattr(implementation, 'run_opencode', coding_at_cap)
    dispatched = []
    with httpx.Client(transport=_mock_provider(root, dispatched, budget=plan.spec.budget)) as client:
        _run(root, _no_provider, ImplementationTransport(client, 'fixture-key'))

    replay = verify_study(root)['rsi_implementation']
    assert replay['implementation']['disposition'] == 'harness_failed'
    assert replay['reserved_attempts'] == len(dispatched) == 4
    assert replay['maximum_reserved_usd'] == str(plan.spec.max_usd)
    assert not available(root, plan).attempts
