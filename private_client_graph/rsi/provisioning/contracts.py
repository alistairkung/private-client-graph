"""Serializable requests and receipts for candidate dependency profiles."""

from typing import Annotated

from pydantic import Field, StringConstraints, field_validator

from ..contracts import Commit, Contract, Digest

PackageName = Annotated[str, StringConstraints(pattern=r'^[a-z0-9]+(?:[-_.][a-z0-9]+)*$',
                                               min_length=1, max_length=128)]
Version = Annotated[str, StringConstraints(pattern=r'^[0-9][A-Za-z0-9.!+_-]{0,63}$')]
ImageReference = Digest


class ResourceLimits(Contract):
    """Hard limits applied by the trusted resolver and image builder."""

    package_count: int = Field(default=24, ge=1, le=64)
    wheel_bytes: int = Field(default=256 * 1024 * 1024, ge=1, le=1024 * 1024 * 1024)
    installed_bytes: int = Field(default=1024 * 1024 * 1024, ge=1,
                                 le=4 * 1024 * 1024 * 1024)
    build_seconds: int = Field(default=300, ge=1, le=900)


class PackageSelection(Contract):
    """A candidate's request for one exactly pinned allowlisted distribution."""

    name: PackageName
    version: Version

    @field_validator('name', mode='before')
    @classmethod
    def normalize_name(cls, value: str) -> str:
        return str(value).lower().replace('_', '-').replace('.', '-')


class PackageProfileRequest(Contract):
    """Immutable identity and permitted capabilities for a package-only profile."""

    candidate_commit: Commit
    candidate_tree: Commit
    packages: tuple[PackageSelection, ...] = Field(min_length=1, max_length=64)
    model_assets: tuple[str, ...] = Field(default=(), max_length=16)
    local_services: tuple[str, ...] = Field(default=(), max_length=16)
    resources: ResourceLimits = Field(default_factory=ResourceLimits)

    @field_validator('packages')
    @classmethod
    def require_unique_packages(cls, packages: tuple[PackageSelection, ...]):
        normalized = [package.name.lower().replace('_', '-').replace('.', '-')
                      for package in packages]
        if len(set(normalized)) != len(normalized):
            raise ValueError('Package selections must be unique after name normalization')
        return packages

    @field_validator('model_assets', 'local_services')
    @classmethod
    def require_unique_capabilities(cls, values: tuple[str, ...]):
        if len(set(values)) != len(values):
            raise ValueError('Capability requests must be unique')
        return values


class Artifact(Contract):
    """A verified wheel resolved from the approved package index."""

    name: PackageName
    version: Version
    filename: str = Field(min_length=1, max_length=255)
    sha256: Digest
    size_bytes: int = Field(gt=0)
    source: str = Field(pattern=r'^https://pypi\.org/simple/$')


class ProvisionedPackageProfile(Contract):
    """Owner-side receipt binding candidate, dependencies, image and accounting."""

    candidate_commit: Commit
    candidate_tree: Commit
    request_sha256: Digest
    lockfile_sha256: Digest
    base_image: ImageReference
    image: ImageReference
    package_source: str = Field(default='https://pypi.org/simple/',
                                pattern=r'^https://pypi\.org/simple/$')
    artifacts: tuple[Artifact, ...]
    wheel_bytes: int = Field(ge=0)
    installed_bytes: int = Field(ge=0)
    build_seconds: int = Field(ge=0)
    recipe_sha256: Digest | None = Field(default=None, exclude_if=lambda value: value is None)
    image_bytes: int | None = Field(default=None, gt=0, exclude_if=lambda value: value is None)
    model_assets: tuple[str, ...] = ()
    local_services: tuple[str, ...] = ()

    @property
    def digest(self) -> str:
        """Canonical content commitment for registries to verify at admission."""
        from hashlib import sha256
        import json

        payload = json.dumps(self.model_dump(mode='json'), sort_keys=True,
                             separators=(',', ':')).encode()
        return sha256(payload).hexdigest()


class PackageBuildInput(Contract):
    """Owner-only paths and OCI labels for an offline derived-image build."""

    request_file: str
    lockfile: str
    wheelhouse: str
    manifest: str
    request_sha256: Digest
    lockfile_sha256: Digest
    base_image: ImageReference
    base_image_reference: str
    labels: dict[str, str]
