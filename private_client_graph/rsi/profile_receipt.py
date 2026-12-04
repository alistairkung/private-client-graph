"""Validate that a derived runtime came from a trusted package publication."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from .implementation import private_root
from .provisioning.artifacts import normalize_package_name, verify_wheelhouse
from .provisioning.contracts import PackageProfileRequest, ProvisionedPackageProfile
from .provisioning.policy import request_digest, resolve_profile
from .provisioning.resolver import _parse_hash_lock

_PREFIX = 'org.private-client-graph.rsi.'


def read_profile(publication: Path) -> ProvisionedPackageProfile:
    """Bind the lock, actual wheel bytes and immutable OCI labels to the recipe."""
    root = private_root(publication)
    profile = ProvisionedPackageProfile.model_validate_json(_retained(root / 'profile.json'))
    request = PackageProfileRequest.model_validate_json(_retained(root / 'request.json'))
    resolve_profile(request)
    dependency_lock = _retained(root / 'requirements.txt')
    build = json.loads(_retained(root / 'build.json'))
    recipe = {
        'request_sha256': request_digest(request),
        'lockfile_sha256': sha256(dependency_lock).hexdigest(),
        'candidate_commit': request.candidate_commit,
        'candidate_tree': request.candidate_tree,
        'base_image': profile.base_image,
    }
    if any(build.get(key) != value or getattr(profile, key) != value for key, value in recipe.items()):
        raise ValueError('The package receipt does not match the retained build recipe')
    artifacts = [item.model_dump(mode='json') for item in profile.artifacts]
    if build.get('artifacts') != artifacts:
        raise ValueError('The package receipt differs from the retained build artifacts')
    lock = _parse_hash_lock(dependency_lock)
    selected = {(normalize_package_name(item.name), item.version): item.sha256 for item in profile.artifacts}
    requested = {(normalize_package_name(item.name), item.version) for item in request.packages}
    if (len(selected) != len(profile.artifacts) or selected.keys() != lock.keys() or not requested <= selected.keys()
            or any(digest not in lock[key] for key, digest in selected.items())):
        raise ValueError('The package receipt does not cover the complete hash lock')
    if (profile.installed_bytes > request.resources.installed_bytes
            or profile.build_seconds > request.resources.build_seconds
            or profile.model_assets != request.model_assets or profile.local_services != request.local_services):
        raise ValueError('Provisioned package usage differs from authorized limits')
    if verify_wheelhouse(root / 'wheelhouse', profile.artifacts, request.resources) != profile.wheel_bytes:
        raise ValueError('The wheelhouse differs from the retained package receipt')

    labels = _image_labels(profile.image)
    expected = {
        'request-sha256': profile.request_sha256,
        'lock-sha256': profile.lockfile_sha256,
        'base-image': profile.base_image,
        'candidate-commit': profile.candidate_commit,
        'candidate-tree': profile.candidate_tree,
    }
    if any(labels.get(_PREFIX + key) != value for key, value in expected.items()):
        raise ValueError('The immutable OCI image does not match the owner package publication')
    return profile


def _retained(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError('Package publication requires regular retained files')
    return path.read_bytes()


def _image_labels(image: str) -> dict[str, str]:
    return json.loads(subprocess.check_output([
        'docker', 'image', 'inspect', '--format', '{{json .Config.Labels}}', f'sha256:{image}',
    ], text=True, timeout=10)) or {}
