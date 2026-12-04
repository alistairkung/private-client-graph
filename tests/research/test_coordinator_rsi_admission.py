from contextlib import contextmanager
import json

import pytest

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationRequest, preflight_evaluation, submit_evaluation, verify_evaluation,
)
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, load_cases, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, LiveAuthority, put_record, read_record
from private_client_graph.research.coordinator.agent import run_study
from private_client_graph.research.coordinator.authority import Budget, available
from private_client_graph.research.coordinator.rsi_contracts import GraphPublication, RsiRecordedGrant
from private_client_graph.research.coordinator.study import study_directory, verify_study
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi import registry
from private_client_graph.rsi.contracts import ImplementationRequest, ImplementationResult, ProcessResult, Resources
from private_client_graph.rsi.execution import Observation
from private_client_graph.rsi.git_store import git, seal
from tests.rsi.test_package_profile_admission import _BASE_IMAGE, _DERIVED_IMAGE, _publication

from test_benchmark_v5_case import DocumentaryProvider, request
from test_research_coordinator import approval, call


def _no_provider(_):
    raise AssertionError('Recorded RSI admission must never call a provider')


def _development_observation(root):
    root.mkdir(mode=0o700)
    case_id = submit_case(root, preflight_case(request()), request_key='rsi-case')
    continue_case(root, case_id, DocumentaryProvider())
    snapshot = publish_snapshot(root, SnapshotSelection(case_ids=(case_id,), rationale='Recorded RSI proof'))
    case, = load_cases(root, snapshot)
    sources = [item.model_dump(mode='json') for item in case.reference.sources]
    prediction = SourcedExtractionResult.model_validate({'relationships': [{
        'source_name': 'Marta Bell', 'relationship_type': 'trustee_of', 'target_name': 'Alder Trust',
        'source_id': 'deed', 'supporting_text': 'Marta Bell is trustee of Alder Trust.',
    }]})
    observation = Observation(sources_sha256=value_digest(sources), prediction=prediction, outcome='scored', exchanges=())
    return snapshot, {case_id: observation}


def _owner_grant(tmp_path, monkeypatch, snapshot, observations):
    repository = tmp_path / 'candidate'
    repository.mkdir()
    git(repository, 'init', '--quiet')
    git(repository, 'commit', '--quiet', '--allow-empty', '-m', 'baseline')
    parent = git(repository, 'rev-parse', 'HEAD').decode().strip()
    parent_tree = git(repository, 'rev-parse', 'HEAD^{tree}').decode().strip()
    monkeypatch.setattr(registry, 'resolve_image', lambda reference: reference)
    admissions = tmp_path / 'registry'
    registry.register_baseline(repository, admissions, parent, parent_tree, f'sha256:{_BASE_IMAGE}')

    attempt = '3' * 32
    candidate, changes = seal(repository, parent, attempt, {'candidate.py': ('100644', b'import numpy\n')})
    tree = git(repository, 'rev-parse', f'{candidate}^{{tree}}').decode().strip()
    receipts = tmp_path / 'receipts'
    receipts.mkdir(mode=0o700)
    implementation_request = ImplementationRequest(parent=parent, intervention='Use the candidate profile',
        acceptance=('Pass offline tests',), allowed_paths=('candidate.py',), resources=Resources(substituted_calls=0))
    implementation_result = ImplementationResult(parent=parent, candidate=candidate, attempt=attempt,
        disposition='tests_failed', summary='NumPy is unavailable in the base image', changed_files=changes,
        tests=ProcessResult(exit_code=1, output='Missing NumPy'), events=(), sessions=(), limitations=(),
        substituted_calls=0, harness_usage=(), image=_BASE_IMAGE)
    retained = [value.model_dump(mode='json') for value in (implementation_request, implementation_result)]
    put_record(receipts / attempt / 'request.json', retained[0])
    put_record(receipts / attempt / 'result.json', retained[1])

    publication, profile, _ = _publication(tmp_path, monkeypatch, candidate, tree)

    class OfflineTests:
        def run(self, *command, deadline):
            assert command == ('uv', 'run', '--locked', '--offline', 'pytest')
            return ProcessResult(exit_code=0, output='Offline tests passed on the committed image')

    @contextmanager
    def isolated(repo, commit, image):
        assert (repo, commit, image) == (repository, candidate, f'sha256:{_DERIVED_IMAGE}')
        yield OfflineTests()

    monkeypatch.setattr(registry, 'isolated', isolated)
    admission = registry.register_provisioned_implementation(repository, admissions, receipts, attempt, publication)
    graph = GraphPublication(admission=value_digest(admission.model_dump(mode='json')),
                             snapshot=snapshot.digest, observations=observations)
    graph_file = receipts / 'graphs.json'
    value = graph.model_dump(mode='json')
    put_record(graph_file, value)
    return RsiRecordedGrant(repository=repository, registry=admissions, implementation_receipts=receipts,
        implementation_attempt=attempt, implementation=value_digest(retained), publication=publication,
        profile=profile.digest, graphs=graph_file, graph_receipt=value_digest(value))


def test_recorded_rsi_reuses_native_dispatch_capacity_and_evaluation(tmp_path, monkeypatch):
    root = tmp_path / 'study'
    snapshot, observations = _development_observation(root)
    grant = _owner_grant(tmp_path, monkeypatch, snapshot, observations)
    plan = approval(root, rsi_recorded=grant)
    calls = iter([
        call('admit_recorded_rsi', phase='graph'),
        call('admit_recorded_rsi', phase='implementation'),
        call('admit_recorded_rsi', phase='provisioning'),
        call('admit_recorded_rsi', phase='graph'),
        call('admit_recorded_rsi', phase='graph'),
        call('finish', reason='no_useful_action', interpretation='Recorded admission replayed.'),
    ])

    def recorded_reason(packet):
        reply = next(calls)
        tool = reply.tool_calls[0]['function']['name']
        assert tool in {entry['function']['name'] for entry in packet.tools}
        return reply

    run_study(root, reason=recorded_reason, case_provider=_no_provider, candidate=_no_provider, judge=_no_provider)
    directory = study_directory(root)
    turns = directory / 'turns'
    rejected = read_record(turns / '000000' / 'outcome.json')
    assert rejected['status'] == 'rejected'
    assert 'implementation' in rejected['reason']
    first = read_record(turns / '000003' / 'outcome.json')
    replay = read_record(turns / '000004' / 'outcome.json')
    assert first['status'] == 'accepted', first
    assert first == replay
    verified = verify_study(root)
    jobs = verified['rsi_admissions']
    assert jobs['provisioning']['image'] == _DERIVED_IMAGE
    assert jobs['provisioning']['implementation'] == jobs['implementation']['commitment']
    assert jobs['graph']['admission'] == jobs['provisioning']['admission']
    assert jobs['graph']['publication'] == grant.graph_receipt
    report = verify_evaluation(root, jobs['graph']['run_id'])
    assert report.graph_f1 == report.proof_completion == 1.0
    assert report.operations['evidence'] == {}
    assert jobs['graph']['result'] == value_digest(report.model_dump(mode='json'))
    canonical = preflight_evaluation(root, EvaluationRequest(snapshot=snapshot.digest, execution_mode='live',
        protected_rsi_graph=jobs['graph']['publication'], judge_calls=1, max_usd=1, task_cap=1))
    assert canonical.run.maximum_attempts == 0
    assert canonical.run.max_calls == 1
    with pytest.raises(ValueError, match='cannot spend Coordinator capacity'):
        submit_evaluation(root, canonical, request_key='uncommitted-study-judge', authority=LiveAuthority(
            plan_digest=canonical.digest, task_cap=1, approval_reference='unsafe standalone judge approval'))
    assert len(tuple((root / jobs['graph']['run_id'] / 'sessions').glob('*.json'))) == 1
    for phase in ('implementation', 'provisioning', 'graph'):
        key = f'rsi-recorded-{phase}.json'
        assert read_record(directory / 'capacity' / key)['bound'] == Budget().model_dump(mode='json')
        assert read_record(directory / 'settled' / key) == Budget().model_dump(mode='json')
    assert available(root, plan).attempts == plan.spec.attempts - 6

    settlement = directory / 'settled' / 'rsi-recorded-graph.json'
    original = settlement.read_bytes()
    settlement.write_text(Budget(usd=1).model_dump_json())
    with pytest.raises(JournalIntegrityError, match='shared grant commitment'):
        verify_study(root)
    settlement.write_bytes(original)

    run = root / jobs['graph']['run_id']
    receipt, = (run / 'attempts').glob('*.finished.json')
    original = receipt.read_bytes()
    detached = read_record(receipt)
    detached['response']['raw_response']['rsi_admission'] = 'f' * 64
    receipt.write_text(json.dumps(detached))
    with pytest.raises(JournalIntegrityError, match='Native extraction receipt'):
        verify_study(root)
    receipt.write_bytes(original)

    tampered = read_record(grant.graphs)
    tampered['observations'][next(iter(observations))]['sources_sha256'] = 'f' * 64
    grant.graphs.write_text(GraphPublication.model_validate(tampered).model_dump_json())
    with pytest.raises(ValueError, match='owner commitment'):
        verify_study(root)


def test_unconfigured_study_keeps_rsi_dispatch_outside_its_grant(tmp_path):
    root = tmp_path / 'study'
    plan = approval(root)
    assert 'rsi_recorded' not in plan.spec.model_dump(mode='json')
    assert 'recorded_rsi_admission' not in plan.operations
    replies = iter([
        call('admit_recorded_rsi', phase='implementation'),
        call('finish', reason='no_useful_action', interpretation='The study grant has no RSI receipts.'),
    ])

    def reason(packet):
        assert 'admit_recorded_rsi' not in {entry['function']['name'] for entry in packet.tools}
        return next(replies)

    run_study(root, reason=reason, case_provider=_no_provider, candidate=_no_provider)
    directory = study_directory(root)
    result = read_record(directory / 'turns' / '000000' / 'outcome.json')
    assert result == {'status': 'rejected', 'reason': 'Select a tool offered in the current turn'}
    assert 'rsi_admissions' not in verify_study(root)
    assert not tuple((directory / 'capacity').glob('rsi-recorded-*.json'))
