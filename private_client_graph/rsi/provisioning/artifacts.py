"""Validation and offline installation of trusted, resolved wheel artifacts."""

from hashlib import file_digest
from pathlib import Path, PurePosixPath
import shutil
import re
import subprocess

from .contracts import Artifact, ResourceLimits

_WHEEL_NAME = re.compile(r'^[A-Za-z0-9_.+-]+\.whl$')
_PACKAGE_NAME = re.compile(r'[-_.]+')


def verify_wheelhouse(wheelhouse: Path, artifacts: tuple[Artifact, ...],
                      limits: ResourceLimits) -> int:
    """Verify exact files and return total compressed bytes, failing closed."""
    if not wheelhouse.is_dir() or wheelhouse.is_symlink():
        raise ValueError('Wheelhouse must be a real directory')
    if len(artifacts) > limits.package_count:
        raise ValueError('Resolved package count exceeds the authorized profile limit')
    expected = {artifact.filename for artifact in artifacts}
    if len({name.lower() for name in expected}) != len(artifacts):
        raise ValueError('Wheel filenames must be unique')
    if {entry.name for entry in wheelhouse.iterdir()} != expected:
        raise ValueError('Wheelhouse is missing wheels or contains unlisted artifacts')
    total = 0
    for artifact in artifacts:
        if not _WHEEL_NAME.fullmatch(artifact.filename):
            raise ValueError('Only wheel files are permitted')
        relative = PurePosixPath(artifact.filename)
        if relative.name != artifact.filename or relative.is_absolute():
            raise ValueError('Artifact filenames must be simple wheel basenames')
        if artifact.source != 'https://pypi.org/simple/':
            raise ValueError('Artifact source is not the approved package index')
        path = wheelhouse / artifact.filename
        if not path.is_file() or path.is_symlink():
            raise ValueError(f'Wheel is missing or not a regular file: {artifact.filename}')
        size = path.stat().st_size
        if size != artifact.size_bytes:
            raise ValueError(f'Wheel hash or size mismatch: {artifact.filename}')
        total += size
        if total > limits.wheel_bytes:
            raise ValueError('Wheelhouse exceeds the authorized byte limit')
    for artifact in artifacts:
        if wheel_sha256(wheelhouse / artifact.filename) != artifact.sha256:
            raise ValueError(f'Wheel hash or size mismatch: {artifact.filename}')
    return total


def wheel_sha256(path: Path) -> str:
    with path.open('rb') as wheel:
        return file_digest(wheel, 'sha256').hexdigest()


def install_offline(wheelhouse: Path, requirements: Path, destination: Path,
                    artifacts: tuple[Artifact, ...], limits: ResourceLimits,
                    *, runner=subprocess.run) -> None:
    """Install only verified pinned wheels, with network access disabled."""
    verify_wheelhouse(wheelhouse, artifacts, limits)
    if not requirements.is_file() or requirements.is_symlink():
        raise ValueError('A regular hash-locked requirements file is required')
    if not destination.is_dir() or destination.is_symlink():
        raise ValueError('Installation destination must be a real directory')
    uv = shutil.which('uv')
    if uv is None:
        raise RuntimeError('Trusted uv executable is required for offline installation')
    result = runner(
        [uv, 'pip', 'install', '--offline', '--no-index', '--no-config',
         '--no-deps', '--require-hashes', '--target', str(destination),
         '--find-links', str(wheelhouse), '--requirements', str(requirements)],
        check=False, capture_output=True, text=True, timeout=limits.build_seconds,
        env={'PATH': ':'.join({str(Path(uv).parent), '/usr/local/bin', '/usr/bin', '/bin'}),
             'UV_CACHE_DIR': '/tmp/rsi-uv-cache', 'UV_OFFLINE': '1',
             'UV_NO_CONFIG': '1', 'PYTHONNOUSERSITE': '1'},
    )
    if result.returncode:
        raise RuntimeError('Offline wheel installation failed')
    installed_bytes = 0
    for path in destination.rglob('*'):
        if path.is_symlink():
            raise ValueError('Installed profile cannot contain symlinks')
        if path.is_file():
            installed_bytes += path.stat().st_size
            if installed_bytes > limits.installed_bytes:
                raise ValueError('Installed packages exceed the authorized byte limit')


def normalize_package_name(name: str) -> str:
    return _PACKAGE_NAME.sub('-', name).lower()
