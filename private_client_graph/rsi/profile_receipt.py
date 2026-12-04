"""Validate that a derived runtime came from a trusted package publication."""
from hashlib import sha256
import json
from pathlib import Path

from .implementation import private_root
from .provisioning.contracts import PackageProfileRequest, ProvisionedPackageProfile
from .provisioning.policy import request_digest, resolve_profile
from .provisioning.resolver import (
    ResolvedWheels, _RECIPE_LABEL, _derived_dockerfile, _inspect_image, _recipe_labels,
    _validate_immutable_reference, _verify_derived_image, _verify_resolved_artifacts,
)


def read_profile(publication: Path) -> ProvisionedPackageProfile:
    """Bind the lock, actual wheel bytes and immutable OCI labels to the recipe."""
    root = private_root(publication)
    profile = ProvisionedPackageProfile.model_validate_json(_retained(root / 'profile.json'))
    request = PackageProfileRequest.model_validate_json(_retained(root / 'request.json'))
    resolve_profile(request)
    dependency_lock = _retained(root / 'requirements.txt')
    labels, reference = _verify_build_recipe(root, profile, request, dependency_lock)
    _verify_package_inputs(root, profile, request, dependency_lock)
    _verify_images(root, profile, reference, labels)
    return profile


def _verify_build_recipe(root: Path, profile: ProvisionedPackageProfile,
                         request: PackageProfileRequest, dependency_lock: bytes
                         ) -> tuple[dict[str, str], str]:
    manifest = _retained(root / 'build.json')
    build = json.loads(manifest)
    if not isinstance(build, dict):
        raise ValueError('The retained build recipe must be a JSON object')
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
    reference = _validate_immutable_reference(build.get('base_image_reference'))
    labels = _recipe_labels(request, recipe['request_sha256'], recipe['lockfile_sha256'], profile.base_image)
    dockerfile = _retained(root / 'Dockerfile')
    if dockerfile != _derived_dockerfile(reference, labels).encode():
        raise ValueError('The retained Dockerfile differs from the approved build recipe')
    if profile.recipe_sha256 is not None:
        if (profile.recipe_sha256 != sha256(manifest).hexdigest() or profile.image_bytes is None
                or build.get('dockerfile_sha256') != sha256(dockerfile).hexdigest()):
            raise ValueError('The package receipt differs from the committed build recipe')
        labels[_RECIPE_LABEL] = profile.recipe_sha256
    elif 'dockerfile_sha256' in build or profile.image_bytes is not None:
        raise ValueError('The package receipt is missing its build recipe commitment')
    return labels, reference


def _verify_package_inputs(root: Path, profile: ProvisionedPackageProfile,
                           request: PackageProfileRequest, dependency_lock: bytes) -> None:
    if (profile.installed_bytes > request.resources.installed_bytes
            or profile.build_seconds > request.resources.build_seconds
            or profile.model_assets != request.model_assets or profile.local_services != request.local_services):
        raise ValueError('Provisioned package usage differs from authorized limits')
    resolved = ResolvedWheels(dependency_lock, profile.artifacts, root / 'wheelhouse')
    if _verify_resolved_artifacts(request, resolved) != profile.wheel_bytes:
        raise ValueError('The wheelhouse differs from the retained package receipt')


def _verify_images(root: Path, profile: ProvisionedPackageProfile,
                   reference: str, labels: dict[str, str]) -> None:
    image = f'sha256:{profile.image}'
    if _retained(root / 'image.iid').decode().strip() != image:
        raise ValueError('The retained image ID differs from the package receipt')
    base = _inspect_image('docker', reference)
    if base.identity != profile.base_image:
        raise ValueError('The pinned base image reference differs from the package receipt')
    derived = _inspect_image('docker', image)
    _verify_derived_image(base, derived, image, labels)
    if profile.image_bytes is not None and derived.size_bytes != profile.image_bytes:
        raise ValueError('The immutable OCI image size differs from the package receipt')


def _retained(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError('Package publication requires regular retained files')
    return path.read_bytes()
