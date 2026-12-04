from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest

from private_client_graph.research.artifacts import write_json_once
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi import profile_receipt, registry
from private_client_graph.rsi.contracts import ImplementationRequest, ImplementationResult, ProcessResult, Resources
from private_client_graph.rsi.git_store import git, seal
from private_client_graph.rsi.provisioning import (
    Artifact, PackageProfileRequest, PackageSelection, ResolvedWheels, publish_build_input,
    seal_profile, write_profile_receipt,
)
from private_client_graph.rsi.provisioning.resolver import _ImageInfo, _RECIPE_LABEL

_BASE_IMAGE = '1' * 64
_DERIVED_IMAGE = '2' * 64
_BASE_REFERENCE = 'pcg-rsi@sha256:' + '8' * 64


def _publication(tmp_path, monkeypatch, commit, tree):
    request = PackageProfileRequest(
        candidate_commit=commit, candidate_tree=tree,
        packages=(PackageSelection(name='numpy', version='2.2.6'),),
    )
    source = tmp_path / 'wheels'
    source.mkdir()
    path = source / 'numpy-2.2.6-py3-none-any.whl'
    with ZipFile(path, 'w') as wheel:
        wheel.writestr('numpy-2.2.6.dist-info/METADATA', 'Name: numpy\nVersion: 2.2.6\n')
    artifact = Artifact(name='numpy', version='2.2.6', filename=path.name,
                        sha256=sha256(path.read_bytes()).hexdigest(), size_bytes=path.stat().st_size,
                        source='https://pypi.org/simple/')
    lock = f'numpy==2.2.6 --hash=sha256:{artifact.sha256}\n'.encode()
    resolved = ResolvedWheels(lock, (artifact,), source)
    publication = tmp_path / 'publication'
    inputs = publish_build_input(request, resolved, publication, base_image=_BASE_IMAGE,
                                 base_image_reference=_BASE_REFERENCE)
    profile = seal_profile(request, resolved, base_image=_BASE_IMAGE, image=_DERIVED_IMAGE,
                           installed_bytes=100, build_seconds=1, image_bytes=1000,
                           recipe_sha256=inputs.labels[_RECIPE_LABEL])
    write_profile_receipt(profile, publication)
    (publication / 'image.iid').write_text(f'sha256:{_DERIVED_IMAGE}\n')
    base_layers = ('sha256:' + 'a' * 64,)
    images = {
        _BASE_REFERENCE: _ImageInfo(_BASE_IMAGE, 'aarch64', base_layers, {}, 900),
        f'sha256:{_DERIVED_IMAGE}': _ImageInfo(_DERIVED_IMAGE, 'aarch64', base_layers + ('sha256:' + 'b' * 64,),
                                             inputs.labels, 1000),
    }
    monkeypatch.setattr(profile_receipt, '_inspect_image', lambda docker, image: images[image])
    return publication, profile, images


@pytest.mark.parametrize(('filename', 'replacement', 'error'), [
    ('Dockerfile', 'FROM scratch\n', 'retained Dockerfile'),
    ('image.iid', 'sha256:' + 'f' * 64, 'retained image ID'),
    ('build.json', '{}', 'retained build recipe'),
])
def test_read_profile_rejects_changed_retained_recipe(tmp_path, monkeypatch, filename, replacement, error):
    publication, _, _ = _publication(tmp_path, monkeypatch, 'a' * 40, 'b' * 40)
    (publication / filename).write_text(replacement)
    with pytest.raises(ValueError, match=error):
        profile_receipt.read_profile(publication)


def test_read_profile_checks_the_committed_manifest_bytes(tmp_path, monkeypatch):
    publication, _, _ = _publication(tmp_path, monkeypatch, 'a' * 40, 'b' * 40)
    manifest = publication / 'build.json'
    manifest.write_bytes(manifest.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='committed build recipe'):
        profile_receipt.read_profile(publication)


@pytest.mark.parametrize(('reference', 'changes', 'error'), [
    (_BASE_REFERENCE, {'identity': 'f' * 64}, 'pinned base image reference differs'),
    (f'sha256:{_DERIVED_IMAGE}', {'layers': ('unrelated', 'extra')}, 'immutable OCI image does not match'),
    (f'sha256:{_DERIVED_IMAGE}', {'labels': {}}, 'immutable OCI image does not match'),
    (f'sha256:{_DERIVED_IMAGE}', {'size_bytes': 1234}, 'immutable OCI image size differs'),
])
def test_read_profile_rejects_changed_oci_metadata(tmp_path, monkeypatch, reference, changes, error):
    publication, _, images = _publication(tmp_path, monkeypatch, 'a' * 40, 'b' * 40)
    images[reference] = replace(images[reference], **changes)
    with pytest.raises(ValueError, match=error):
        profile_receipt.read_profile(publication)


def test_read_profile_preserves_legacy_owner_receipt(tmp_path, monkeypatch):
    publication, profile, images = _publication(tmp_path, monkeypatch, 'a' * 40, 'b' * 40)
    manifest = publication / 'build.json'
    legacy_build = json.loads(manifest.read_bytes())
    del legacy_build['dockerfile_sha256']
    manifest.write_text(json.dumps(legacy_build))
    legacy = profile.model_copy(update={'recipe_sha256': None, 'image_bytes': None})
    (publication / 'profile.json').write_text(legacy.model_dump_json())
    reference = f'sha256:{_DERIVED_IMAGE}'
    del images[reference].labels[_RECIPE_LABEL]
    assert profile_receipt.read_profile(publication) == legacy


def test_provisioned_candidate_is_retested_and_bound_to_the_image(tmp_path, monkeypatch):
    repository = tmp_path / 'repository'
    repository.mkdir()
    git(repository, 'init', '--quiet')
    git(repository, 'commit', '--quiet', '--allow-empty', '-m', 'baseline')
    parent = git(repository, 'rev-parse', 'HEAD').decode().strip()
    monkeypatch.setattr(registry, 'resolve_image', lambda image: image)
    root = tmp_path / 'registry'
    parent_tree = git(repository, 'rev-parse', 'HEAD^{tree}').decode().strip()
    registry.register_baseline(repository, root, parent, parent_tree, f'sha256:{_BASE_IMAGE}')

    attempt = '3' * 32
    commit, changes = seal(repository, parent, attempt, {'candidate.py': ('100644', b'import numpy\n')})
    request = ImplementationRequest(parent=parent, intervention='Use a vector operation',
                                    acceptance=('Run offline tests',), allowed_paths=('candidate.py',),
                                    resources=Resources(substituted_calls=0))
    result = ImplementationResult(parent=parent, candidate=commit, attempt=attempt, disposition='tests_failed',
                                  summary='Optional package is absent from the parent image', changed_files=changes,
                                  tests=ProcessResult(exit_code=1, output='Missing NumPy'), events=(), sessions=(),
                                  limitations=(), substituted_calls=0, harness_usage=(), image=_BASE_IMAGE)
    receipts = tmp_path / 'receipts'
    registry.private_root(receipts)
    write_json_once(receipts / attempt / 'request.json', request.model_dump(mode='json'))
    write_json_once(receipts / attempt / 'result.json', result.model_dump(mode='json'))
    tree = git(repository, 'rev-parse', f'{commit}^{{tree}}').decode().strip()
    publication, profile, _ = _publication(tmp_path, monkeypatch, commit, tree)
    used = []
    failed = ProcessResult(exit_code=1, output='Initial offline test failed')
    passed = ProcessResult(exit_code=0, output='All tests passed on the derived image')
    runs = iter((failed, failed, passed))

    class Sandbox:
        def run(self, *command, deadline):
            assert command == ('uv', 'run', '--locked', '--offline', 'pytest')
            assert deadline > 0
            return next(runs)

    @contextmanager
    def isolated(repo, candidate, image):
        used.append((repo, candidate, image))
        yield Sandbox()

    monkeypatch.setattr(registry, 'isolated', isolated)
    receipt_path = publication / 'profile.json'
    receipt_path.write_text(profile.model_copy(update={'image': '9' * 64}).model_dump_json())
    with pytest.raises(ValueError, match='retained image ID'):
        registry.register_provisioned_implementation(repository, root, receipts, attempt, publication)
    assert used == []
    receipt_path.write_text(profile.model_dump_json())
    for _ in range(2):
        with pytest.raises(ValueError, match='failed offline tests'):
            registry.register_provisioned_implementation(repository, root, receipts, attempt, publication)
    test_root = root / 'profile-tests' / profile.digest
    failure_digest = value_digest(failed.model_dump(mode='json'))
    assert ProcessResult.model_validate_json((test_root / f'{failure_digest}.json').read_bytes()) == failed
    admitted = registry.register_provisioned_implementation(repository, root, receipts, attempt, publication)
    assert used == [(repository, commit, f'sha256:{_DERIVED_IMAGE}')] * 3
    assert admitted.package_profile_sha256 == profile.digest
    assert registry.read_admission(repository, root, commit) == admitted

    child_attempt = '4' * 32
    child, changes = seal(repository, commit, child_attempt, {'candidate.py': ('100644', b'import numpy as np\n')})
    child_request = request.model_copy(update={'parent': commit})
    child_result = result.model_copy(update={
        'attempt': child_attempt, 'parent': commit, 'candidate': child, 'changed_files': changes,
        'tests': passed, 'disposition': 'passed', 'image': _DERIVED_IMAGE,
    })
    write_json_once(receipts / child_attempt / 'request.json', child_request.model_dump(mode='json'))
    write_json_once(receipts / child_attempt / 'result.json', child_result.model_dump(mode='json'))
    inherited = registry.register_implementation(repository, root, receipts, child_attempt)
    assert (inherited.image, inherited.package_profile_sha256, inherited.package_profile_test_sha256) == (
        admitted.image, admitted.package_profile_sha256, admitted.package_profile_test_sha256)
    assert registry.read_admission(repository, root, child) == inherited

    tests_receipt = test_root / f'{admitted.package_profile_test_sha256}.json'
    legacy_test_path = root / 'profile-tests' / f'{profile.digest}.json'
    tests_receipt.rename(legacy_test_path)
    assert registry.read_admission(repository, root, commit) == admitted
    tests_receipt = legacy_test_path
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
