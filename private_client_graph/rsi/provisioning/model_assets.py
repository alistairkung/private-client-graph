"""Owner-side admission of public, immutable model assets for offline rehearsal."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field

from ..contracts import Commit, Contract, Digest

_MAX_MODEL_BYTES = 24_000_000


class ModelReference(Contract):
    """A catalogue selection with no caller-supplied URL or artifact names."""

    capability: str = Field(pattern=r'^[a-z][a-z0-9-]{0,63}$')
    repository: str = Field(pattern=r'^[\w.-]+/[\w.-]+$', max_length=128)
    revision: Commit


class ModelAsset(Contract):
    filename: str = Field(pattern=r'^[a-z0-9_][a-z0-9_.-]{0,127}$')
    publisher_path: str
    size_bytes: int = Field(gt=0, le=_MAX_MODEL_BYTES)
    max_bytes: int = Field(gt=0, le=_MAX_MODEL_BYTES)
    sha256: Digest


class ModelManifest(Contract):
    reference: ModelReference
    source: Literal['https://huggingface.co'] = 'https://huggingface.co'
    license: str
    format: str
    platform: Literal['linux/arm64'] = 'linux/arm64'
    total_limit_bytes: int = Field(gt=0, le=_MAX_MODEL_BYTES)
    assets: tuple[ModelAsset, ...] = Field(min_length=1, max_length=16)

    def to_bytes(self) -> bytes:
        """Canonical manifest; the retained demo consumes its asset fields."""
        document = {
            'schema': 1,
            **self.reference.model_dump(),
            'source': self.source,
            'license': self.license,
            'format': self.format,
            'platform': self.platform,
            'total_limit_bytes': self.total_limit_bytes,
            'file_limit_bytes': max(asset.max_bytes for asset in self.assets),
            'assets': {
                asset.filename: {
                    'path': asset.publisher_path,
                    'bytes': asset.size_bytes,
                    'max_bytes': asset.max_bytes,
                    'sha256': asset.sha256,
                }
                for asset in self.assets
            },
        }
        return json.dumps(document, sort_keys=True, separators=(',', ':')).encode()


_APPROVED_MODEL = ModelManifest(
    reference=ModelReference(
        capability='offline-text-embedding',
        repository='sentence-transformers/all-MiniLM-L6-v2',
        revision='1110a243fdf4706b3f48f1d95db1a4f5529b4d41',
    ),
    license='Apache-2.0',
    format='ONNX qint8 ARM64',
    total_limit_bytes=_MAX_MODEL_BYTES,
    assets=(
        ModelAsset(
            filename='model_qint8_arm64.onnx',
            publisher_path='onnx/model_qint8_arm64.onnx',
            size_bytes=23_026_053,
            max_bytes=24_000_000,
            sha256='4278337fd0ff3c68bfb6291042cad8ab363e1d9fbc43dcb499fe91c871902474',
        ),
        ModelAsset(
            filename='tokenizer.json',
            publisher_path='tokenizer.json',
            size_bytes=466_247,
            max_bytes=500_000,
            sha256='be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037',
        ),
    ),
)


@dataclass(frozen=True)
class StagedModelAssets:
    directory: Path
    manifest_file: Path
    manifest_sha256: str
    asset_bytes: int


def model_catalogue() -> tuple[ModelReference, ...]:
    return (_APPROVED_MODEL.reference,)


def approved_model_manifest(reference: ModelReference) -> ModelManifest:
    if reference != _APPROVED_MODEL.reference:
        raise ValueError('Model reference is not in the approved catalogue')
    return _APPROVED_MODEL


@contextmanager
def stage_model_assets(reference: ModelReference, source_directory: Path,
                       owner_workspace: Path) -> Iterator[StagedModelAssets]:
    """Stage verified snapshots for a read-only mount from an owner-only workspace."""
    manifest = approved_model_manifest(reference)
    _require_owner_workspace(owner_workspace)
    assets = _verified_assets(manifest, source_directory)
    manifest_bytes = manifest.to_bytes()
    with TemporaryDirectory(prefix='model-', dir=owner_workspace) as staging:
        root = Path(staging)
        directory = root / 'assets'
        directory.mkdir()
        for name, payload in assets.items():
            _write_read_only(directory / name, payload)
        directory.chmod(0o555)
        manifest_file = root / 'model.json'
        _write_read_only(manifest_file, manifest_bytes)
        yield StagedModelAssets(directory, manifest_file, sha256(manifest_bytes).hexdigest(),
                                sum(map(len, assets.values())))


def _require_owner_workspace(workspace: Path) -> None:
    try:
        info = workspace.lstat()
    except OSError as exc:
        raise ValueError('An existing owner-only model workspace is required') from exc
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) & 0o077):
        raise ValueError('An existing owner-only model workspace is required')


def _verified_assets(manifest: ModelManifest, source_directory: Path) -> dict[str, bytes]:
    expected = {asset.filename: asset for asset in manifest.assets}
    if len(expected) != len(manifest.assets):
        raise ValueError('Model manifest contains duplicate filenames')
    if sum(asset.size_bytes for asset in manifest.assets) > manifest.total_limit_bytes:
        raise ValueError('Model manifest exceeds the total byte limit')
    try:
        directory_fd = os.open(source_directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise ValueError('Model assets require a real source directory') from exc
    try:
        with os.scandir(directory_fd) as entries:
            if any(entry.name not in expected for entry in entries):
                raise ValueError('Model source directory contains unlisted files')
        return {name: _read_exact_asset(directory_fd, asset)
                for name, asset in expected.items()}
    finally:
        os.close(directory_fd)


def _read_exact_asset(directory_fd: int, asset: ModelAsset) -> bytes:
    if asset.size_bytes > asset.max_bytes:
        raise ValueError(f'Model asset exceeds its byte limit: {asset.filename}')
    try:
        fd = os.open(asset.filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=directory_fd)
    except OSError as exc:
        raise ValueError(f'Model asset is missing or inaccessible: {asset.filename}') from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size != asset.size_bytes:
            raise ValueError(
                f'Model asset must be a regular file of the approved size: {asset.filename}'
            )
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            payload = stream.read(asset.size_bytes + 1)
    finally:
        os.close(fd)
    if len(payload) != asset.size_bytes or sha256(payload).hexdigest() != asset.sha256:
        raise ValueError(f'Model asset size or SHA-256 mismatch: {asset.filename}')
    return payload


def _write_read_only(path: Path, payload: bytes) -> None:
    path.write_bytes(payload)
    path.chmod(0o444)
