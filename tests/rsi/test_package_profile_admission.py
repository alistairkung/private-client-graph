from contextlib import contextmanager
from hashlib import sha256

import pytest

from private_client_graph.research.artifacts import write_json_once
from private_client_graph.rsi import profile_receipt, registry
from private_client_graph.rsi.contracts import ImplementationRequest, ImplementationResult, ProcessResult, Resources
from private_client_graph.rsi.git_store import git, seal
from private_client_graph.rsi.provisioning.contracts import (
    Artifact, PackageProfileRequest, PackageSelection, ProvisionedPackageProfile,
)
from private_client_graph.rsi.provisioning.policy import request_digest


def test_provisioned_candidate_is_retested_and_bound_to_the_image(tmp_path, monkeypatch):
    repository = tmp_path / 'repository'
    repository.mkdir()
    git(repository, 'init', '--quiet')
    git(repository, 'commit', '--quiet', '--allow-empty', '-m', 'baseline')
    parent = git(repository, 'rev-parse', 'HEAD').decode().strip()
    baseline_image, derived_image = '1' * 64, '2' * 64
    monkeypatch.setattr(registry, 'resolve_image', lambda image: image)
    root = tmp_path / 'registry'
    parent_tree = git(repository, 'rev-parse', 'HEAD^{tree}').decode().strip()
    registry.register_baseline(repository, root, parent, parent_tree, f'sha256:{baseline_image}')

    attempt = '3' * 32
    commit, changes = seal(repository, parent, attempt, {'candidate.py': ('100644', b'import numpy\n')})
    request = ImplementationRequest(parent=parent, intervention='Use a vector operation',
                                    acceptance=('Run offline tests',), allowed_paths=('candidate.py',),
                                    resources=Resources(substituted_calls=0))
    result = ImplementationResult(parent=parent, candidate=commit, attempt=attempt, disposition='tests_failed',
                                  summary='Optional package is absent from the parent image', changed_files=changes,
                                  tests=ProcessResult(exit_code=1, output='Missing NumPy'), events=(), sessions=(),
                                  limitations=(), substituted_calls=0, harness_usage=(), image=baseline_image)
    receipts = tmp_path / 'receipts'
    registry.private_root(receipts)
    write_json_once(receipts / attempt / 'request.json', request.model_dump(mode='json'))
    write_json_once(receipts / attempt / 'result.json', result.model_dump(mode='json'))
    tree = git(repository, 'rev-parse', f'{commit}^{{tree}}').decode().strip()
    provision_request = PackageProfileRequest(
        candidate_commit=commit, candidate_tree=tree,
        packages=(PackageSelection(name='numpy', version='2.2.6'),),
    )
    wheel = b'fixture wheel bytes'
    artifact = Artifact(name='numpy', version='2.2.6', filename='numpy-2.2.6-py3-none-any.whl',
                        sha256=sha256(wheel).hexdigest(), size_bytes=len(wheel),
                        source='https://pypi.org/simple/')
    lock = f'numpy==2.2.6 --hash=sha256:{artifact.sha256}\n'.encode()
    profile = ProvisionedPackageProfile(
        candidate_commit=commit, candidate_tree=tree, request_sha256=request_digest(provision_request),
        lockfile_sha256=sha256(lock).hexdigest(), base_image=baseline_image, image=derived_image,
        artifacts=(artifact,), wheel_bytes=len(wheel), installed_bytes=100, build_seconds=1)
    publication = tmp_path / 'publication'
    publication.mkdir(mode=0o700)
    (publication / 'wheelhouse').mkdir()
    (publication / 'wheelhouse' / artifact.filename).write_bytes(wheel)
    (publication / 'requirements.txt').write_bytes(lock)
    (publication / 'request.json').write_text(provision_request.model_dump_json())
    (publication / 'build.json').write_text(profile.model_dump_json())
    (publication / 'profile.json').write_text(profile.model_dump_json())
    labels = {'org.private-client-graph.rsi.' + key: value for key, value in {
        'request-sha256': profile.request_sha256, 'lock-sha256': profile.lockfile_sha256,
        'base-image': baseline_image, 'candidate-commit': commit, 'candidate-tree': tree,
    }.items()}
    monkeypatch.setattr(profile_receipt, '_image_labels',
                        lambda image: labels if image == derived_image else {})
    used = []

    class Sandbox:
        def run(self, *command, deadline):
            assert command == ('uv', 'run', '--locked', '--offline', 'pytest')
            assert deadline > 0
            return ProcessResult(exit_code=0, output='All tests passed on the derived image')

    @contextmanager
    def isolated(repo, candidate, image):
        used.append((repo, candidate, image))
        yield Sandbox()

    monkeypatch.setattr(registry, 'isolated', isolated)
    receipt_path = publication / 'profile.json'
    receipt_path.write_text(profile.model_copy(update={'image': '9' * 64}).model_dump_json())
    with pytest.raises(ValueError, match='OCI image does not match'):
        registry.register_provisioned_implementation(repository, root, receipts, attempt, publication)
    assert used == []
    receipt_path.write_text(profile.model_dump_json())
    admitted = registry.register_provisioned_implementation(repository, root, receipts, attempt, publication)
    assert used == [(repository, commit, f'sha256:{derived_image}')]
    assert admitted.package_profile_sha256 == profile.digest
    assert registry.read_admission(repository, root, commit) == admitted
    tests_receipt = root / 'profile-tests' / f'{profile.digest}.json'
    tests_receipt.write_text(ProcessResult(exit_code=0, output='Modified').model_dump_json())
    with pytest.raises(ValueError, match='retained tests differ'):
        registry.read_admission(repository, root, commit)


def test_cross_image_pairing_requires_an_explicit_recorded_profile_comparison(monkeypatch):
    pytest.importorskip('private_client_graph.research.benchmark_v5')
    from private_client_graph.rsi import evaluation_v5

    before = {'admission': {'candidate': 'parent', 'image': 'base'},
              'request': {'model': 'recorded', 'resources': {}},
              'assessment': {'graph_f1': {'f1': 0.5}}}
    after = {'admission': {'candidate': 'child', 'parent': 'parent', 'image': 'profile',
                           'package_profile_sha256': 'receipt'},
             'request': before['request'], 'assessment': {'graph_f1': {'f1': 0.75}}}
    monkeypatch.setattr(evaluation_v5, 'compare_reports', lambda *_: {'comparable': True})
    with pytest.raises(ValueError, match='explicit approval'):
        evaluation_v5.compare(before, after)
    result = evaluation_v5.compare(before, after, allow_profile_change=True)
    assert result['graph_f1_delta'] == 0.25
    assert result['package_profiles']['candidate'] == {'image': 'profile', 'receipt_sha256': 'receipt'}
    with pytest.raises(ValueError, match='recorded package-profile comparison'):
        evaluation_v5.compare({**before, 'live_plan': 'pilot'}, {**after, 'live_plan': 'pilot'},
                              allow_profile_change=True)
