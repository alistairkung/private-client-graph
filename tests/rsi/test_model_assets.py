"""Deterministic coverage for owner model selection, staging and replay."""

from hashlib import sha256
import json
import os
from pathlib import Path
import stat

import pytest

from private_client_graph.rsi.provisioning import model_assets
from tools.rsi import rehearse_model


@pytest.fixture
def asset_fixture(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    source = tmp_path / 'source'
    source.mkdir()
    original = model_assets.approved_model_manifest(model_assets.model_catalogue()[0])
    payloads = {asset.filename: str(index).encode() for index, asset in enumerate(original.assets)}
    artifacts = tuple(model_assets.ModelAsset(
        filename=asset.filename,
        publisher_path=asset.publisher_path,
        size_bytes=len(payloads[asset.filename]),
        max_bytes=4,
        sha256=sha256(payloads[asset.filename]).hexdigest(),
    ) for asset in original.assets)
    manifest = model_assets.ModelManifest(
        reference=original.reference, license=original.license, format=original.format,
        total_limit_bytes=2, assets=artifacts,
    )
    monkeypatch.setattr(model_assets, '_APPROVED_MODEL', manifest)
    for name, payload in payloads.items():
        (source / name).write_bytes(payload)
    return source, manifest, payloads


@pytest.mark.parametrize('override', [
    {'capability': 'arbitrary-capability'},
    {'repository': 'unreviewed/model'},
    {'revision': '0' * 40},
])
def test_only_exact_catalogue_reference_is_approved(override):
    reference, = model_assets.model_catalogue()
    assert model_assets.approved_model_manifest(reference).reference == reference
    request = model_assets.ModelReference(**(reference.model_dump() | override))

    with pytest.raises(ValueError, match='approved catalogue'):
        model_assets.approved_model_manifest(request)


def test_staging_mount_contains_only_verified_snapshots(tmp_path, asset_fixture):
    source, manifest, payloads = asset_fixture

    with model_assets.stage_model_assets(manifest.reference, source, tmp_path) as staged:
        assert {entry.name: entry.read_bytes() for entry in staged.directory.iterdir()} == payloads
        assert stat.S_IMODE(staged.directory.stat().st_mode) == 0o555
        assert stat.S_IMODE(staged.manifest_file.stat().st_mode) == 0o444
        assert all(stat.S_IMODE(entry.stat().st_mode) == 0o444
                   for entry in staged.directory.iterdir())
        manifest_bytes = staged.manifest_file.read_bytes()
        assert manifest_bytes == manifest.to_bytes()
        assert staged.manifest_sha256 == sha256(manifest_bytes).hexdigest()
        assert staged.asset_bytes == 2
        (source / 'tokenizer.json').write_bytes(b'z')
        assert (staged.directory / 'tokenizer.json').read_bytes() == payloads['tokenizer.json']

    assert not staged.directory.exists()
    assert not staged.manifest_file.exists()


@pytest.mark.parametrize(('damage', 'error'), [
    ('extra', 'unlisted files'),
    ('missing', 'missing or inaccessible'),
    ('symlink', 'missing or inaccessible'),
    ('fifo', 'regular file'),
    ('directory', 'regular file'),
    ('oversize', 'approved size'),
    ('tamper', 'SHA-256 mismatch'),
])
def test_admission_rejects_unverified_source(tmp_path, asset_fixture, damage, error):
    source, manifest, _ = asset_fixture
    tokenizer = source / 'tokenizer.json'
    tokenizer.unlink()
    match damage:
        case 'extra':
            (source / 'extra').touch()
        case 'symlink':
            tokenizer.symlink_to(source / 'model_qint8_arm64.onnx')
        case 'fifo':
            os.mkfifo(tokenizer)
        case 'directory':
            tokenizer.mkdir()
        case 'oversize':
            with tokenizer.open('wb') as stream:
                stream.truncate(24_000_001)
        case 'tamper':
            tokenizer.write_bytes(b'z')

    with pytest.raises(ValueError, match=error):
        with model_assets.stage_model_assets(manifest.reference, source, tmp_path):
            pytest.fail('Unverified assets were published')
    assert not list(tmp_path.glob('model-*'))


def test_admission_rejects_symlinked_source_directory(tmp_path, asset_fixture):
    source, manifest, _ = asset_fixture
    link = tmp_path / 'link'
    link.symlink_to(source, target_is_directory=True)

    with pytest.raises(ValueError, match='real source directory'):
        with model_assets.stage_model_assets(manifest.reference, link, tmp_path):
            pytest.fail('Symlinked source was published')


@pytest.mark.parametrize('workspace_problem', ['shared', 'symlink', 'missing', 'other-owner'])
def test_admission_requires_an_owner_only_workspace(tmp_path, asset_fixture, monkeypatch,
                                                   workspace_problem):
    source, manifest, _ = asset_fixture
    workspace = tmp_path / 'workspace'
    match workspace_problem:
        case 'shared':
            workspace.mkdir(mode=0o755)
        case 'symlink':
            workspace.symlink_to(tmp_path, target_is_directory=True)
        case 'other-owner':
            workspace.mkdir(mode=0o700)
            monkeypatch.setattr(os, 'geteuid', lambda: workspace.stat().st_uid + 1)

    with pytest.raises(ValueError, match='owner-only model workspace'):
        with model_assets.stage_model_assets(manifest.reference, source, workspace):
            pytest.fail('A workspace outside owner control received verified assets')


@pytest.mark.parametrize(('per_file', 'total', 'error'), [
    (2, 1, 'total byte limit'),
    (1, 3, 'exceeds its byte limit'),
])
def test_admission_enforces_per_file_and_total_limits(tmp_path, asset_fixture, monkeypatch,
                                                       per_file, total, error):
    source, manifest, _ = asset_fixture
    first, second = manifest.assets
    oversized = first.model_copy(update={'size_bytes': 2, 'max_bytes': per_file})
    monkeypatch.setattr(model_assets, '_APPROVED_MODEL', manifest.model_copy(update={
        'total_limit_bytes': total, 'assets': (oversized, second),
    }))

    with pytest.raises(ValueError, match=error):
        with model_assets.stage_model_assets(manifest.reference, source, tmp_path):
            pytest.fail('Model bytes exceeded the manifest limit')


@pytest.mark.parametrize(('drift', 'error'), [
    (None, None),
    ('image', 'image ID or platform'),
    ('demo', 'retained rehearsal digest'),
    ('manifest_sha256', 'manifest differs'),
    ('asset_bytes', 'byte count differs'),
    ('active_interfaces', 'active network interface'),
    ('vector_sha256', 'vector bytes differ'),
    ('rankings', 'Retrieval results differ'),
])
def test_rehearsal_checks_runtime_mounts_and_replay(tmp_path, asset_fixture, monkeypatch,
                                                    drift, error):
    source, manifest, _ = asset_fixture
    demo = tmp_path / 'demo.py'
    demo.write_bytes(b'drift' if drift == 'demo' else b'reviewed')
    demo_hash = sha256(b'reviewed').hexdigest()
    monkeypatch.setattr(rehearse_model, '_DEMO_SHA256', demo_hash)
    monkeypatch.setattr(rehearse_model, '_DEMO_BYTES', len(b'reviewed'))
    monkeypatch.setattr(rehearse_model, '_local_docker', lambda *_: ['docker'])
    runs = []

    def docker_output(_, *arguments):
        if arguments[0] == 'image':
            platform = 'linux/amd64' if drift == 'image' else rehearse_model._PLATFORM
            return f'{rehearse_model._RETAINED_IMAGE} {platform}'
        assert arguments[0] == 'run'
        assert {'--network=none', '--pull=never', '--read-only', '--user=10001:10001',
                '--cap-drop=ALL', '--security-opt=no-new-privileges', '--memory=512m',
                '--memory-swap=512m', '--cpus=1', '--pids-limit=32',
                rehearse_model._RETAINED_IMAGE, '-S'} <= set(arguments)
        mounts = [arguments[index + 1].split(',') for index, arg in enumerate(arguments)
                  if arg == '--mount']
        assert len(mounts) == 3
        assert all(mode == 'readonly' for _, _, _, mode in mounts)
        mounted = {target.removeprefix('dst='): Path(source.removeprefix('src='))
                   for _, source, target, _ in mounts}
        assert set(mounted) == {'/demo/assets', '/demo/demo.py', '/demo/model.json'}
        manifest_bytes = mounted['/demo/model.json'].read_bytes()
        assert manifest_bytes == manifest.to_bytes()
        result = {
            'manifest_sha256': sha256(manifest_bytes).hexdigest(),
            'asset_bytes': 2,
            'active_interfaces': ['lo'],
            'vector_sha256': rehearse_model._VECTOR_SHA256,
            'rankings': {'query': ['first', 'second']},
            'resources': {'run': len(runs)},
        }
        if runs and drift in result:
            result[drift] = None
        runs.append(result)
        return json.dumps(result)

    monkeypatch.setattr(rehearse_model, '_docker_output', docker_output)
    if error is not None:
        with pytest.raises(ValueError, match=error):
            rehearse_model.rehearse(source, demo, tmp_path / 'docker.sock')
    else:
        report = rehearse_model.rehearse(source, demo, tmp_path / 'docker.sock')
        assert report['runs'] == runs
        assert report['paid_calls'] == 0
        assert report['manifest_sha256'] == sha256(manifest.to_bytes()).hexdigest()
        assert report['runtime']['image'] == rehearse_model._RETAINED_IMAGE
