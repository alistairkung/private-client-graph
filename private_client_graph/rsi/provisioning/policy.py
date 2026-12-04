"""Fail-closed admission policy for the initial CPU package-only profile."""

from hashlib import sha256
import json

from .contracts import PackageProfileRequest

PACKAGE_SOURCE = 'https://pypi.org/simple/'

# A deliberately small neutral catalogue. New packages enter through reviewed
# policy changes; a request cannot select an arbitrary package or source.
CPU_PACKAGES: dict[str, frozenset[str]] = {
    'bm25s': frozenset({'0.3.17'}),
    'faiss-cpu': frozenset({'1.10.0'}),
    'networkx': frozenset({'3.4.2'}),
    'onnxruntime': frozenset({'1.21.0'}),
    'numpy': frozenset({'2.2.6'}),
    'qdrant-client': frozenset({'1.14.2'}),
    'rank-bm25': frozenset({'0.2.2'}),
    'scikit-learn': frozenset({'1.6.1'}),
    'scipy': frozenset({'1.15.3'}),
    'tokenizers': frozenset({'0.21.1'}),
    'transformers': frozenset({'4.51.3'}),
}


def request_digest(request: PackageProfileRequest) -> str:
    payload = json.dumps(request.model_dump(mode='json'), sort_keys=True,
                         separators=(',', ':')).encode()
    return sha256(payload).hexdigest()


def resolve_profile(request: PackageProfileRequest) -> None:
    """Admit only explicitly pinned packages supported by this profile lane.

    Actual artifact resolution/building is an owner-side adapter. Keeping the
    admission boundary pure makes it suitable for deterministic contract tests.
    """
    if request.model_assets:
        raise ValueError('Model assets are not provisioned by the CPU package-only profile')
    if request.local_services:
        raise ValueError('Local services are not provisioned by the CPU package-only profile')
    if len(request.packages) > request.resources.package_count:
        raise ValueError('Package count exceeds the authorized profile limit')
    for package in request.packages:
        name = package.name.lower().replace('_', '-').replace('.', '-')
        versions = CPU_PACKAGES.get(name)
        if versions is None:
            raise ValueError(f'Package is not in the approved CPU catalogue: {name}')
        if package.version not in versions:
            raise ValueError(f'Package version is not approved: {name}=={package.version}')
