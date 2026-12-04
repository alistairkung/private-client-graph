"""Controlled case execution with owner-committed model assets and a local service."""

from contextlib import ExitStack
from hashlib import sha256
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Literal

from pydantic import model_validator

from private_client_graph.models.source import Source
from private_client_graph.research.retained_inputs import value_digest

from .contracts import Commit, Contract, Digest
from .execution import Admission, Observation, execute
from .provisioning._vector_worker import request as vector_request
from .provisioning.model_assets import ModelReference, approved_model_manifest, stage_model_assets
from .provisioning.vector_service import (
    VectorHit, VectorServiceIdentity, open_synthetic_vector_service, synthetic_vector_service_identity,
)
from .registry import read_admission


class CapabilitySelection(Contract):
    model: ModelReference | None = None
    vector_service: Literal['exact-vector-v1'] | None = None

    @model_validator(mode='after')
    def require_capability(self):
        if self.model is None and self.vector_service is None:
            raise ValueError('Select an approved case capability')
        return self


class CapabilityBinding(Contract):
    """Binds the exact admission and capabilities an owner can authorize for a case."""

    admission: Admission
    selection: CapabilitySelection
    model_manifest_sha256: Digest | None
    vector_identity: VectorServiceIdentity | None

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


class VectorUse(Contract):
    request_sha256: Digest
    disposition: Literal['completed', 'declined', 'worker_failure']
    hits: tuple[VectorHit, ...] = ()


class CapabilityObservation(Contract):
    binding_sha256: Digest
    observation: Observation
    model_bytes_mounted: int
    service_opened: bool
    searches: tuple[VectorUse, ...]


def prepare_capabilities(repository: Path, registry: Path, candidate: Commit,
                         selection: CapabilitySelection) -> CapabilityBinding:
    admission = read_admission(repository, registry, candidate)
    manifest = approved_model_manifest(selection.model) if selection.model is not None else None
    return CapabilityBinding(
        admission=admission,
        selection=selection,
        model_manifest_sha256=sha256(manifest.to_bytes()).hexdigest() if manifest is not None else None,
        vector_identity=synthetic_vector_service_identity() if selection.vector_service else None,
    )


def execute_bound_case(repository: Path, registry: Path, binding: CapabilityBinding,
                       authorized_digest: Digest, sources: list[Source], model: str,
                       deadline: float, responses: tuple[dict, ...] = (), *,
                       owner_assets: Path | None = None, docker_socket: Path | None = None) -> CapabilityObservation:
    """Rehearse one bound Case with substituted responses and disposable capabilities."""
    if binding.digest != authorized_digest or binding != prepare_capabilities(
            repository, registry, binding.admission.candidate, binding.selection):
        raise ValueError('Case capabilities differ from the approved binding or the retained admission')
    if monotonic() >= deadline:
        raise TimeoutError('Case deadline reached before capability setup')
    if (binding.selection.model is not None) != (owner_assets is not None):
        raise ValueError('Supply model bytes only for an authorized model selection')
    if (binding.vector_identity is not None) != (docker_socket is not None):
        raise ValueError('Supply the owner service socket only for an authorized vector service')
    searches: list[VectorUse] = []
    substitutions = iter(responses)
    with ExitStack() as resources:
        model_assets = None
        asset_bytes = 0
        if binding.selection.model is not None and owner_assets is not None:
            _verify_model_platform(binding.admission, binding.selection.model)
            workspace = Path(resources.enter_context(TemporaryDirectory(prefix='rsi-case-assets-')))
            staged = resources.enter_context(stage_model_assets(binding.selection.model, owner_assets, workspace))
            if staged.manifest_sha256 != binding.model_manifest_sha256:
                raise ValueError('Staged model manifest differs from the authorized binding')
            model_assets, asset_bytes = staged, staged.asset_bytes
        service = None
        if docker_socket is not None:
            service = resources.enter_context(open_synthetic_vector_service(docker_socket))
            if service.identity != binding.vector_identity:
                raise ValueError('Vector service differs from the authorized binding')

        def search(payload: dict) -> list[dict]:
            if service is None:
                raise ValueError('No vector service is authorized')
            digest = value_digest(payload)
            try:
                if set(payload) != {'vector', 'top_k'} or monotonic() >= deadline:
                    raise ValueError('Vector request differs from the bounded case protocol')
                vector, top_k = vector_request({'kind': 'search', **payload})
            except ValueError:
                searches.append(VectorUse(request_sha256=digest, disposition='declined'))
                raise
            try:
                hits = service.search(vector, top_k, case_deadline=deadline)
            except (RuntimeError, ValueError, OSError):
                searches.append(VectorUse(request_sha256=digest, disposition='worker_failure'))
                raise ValueError('The authorized vector worker did not deliver a usable result') from None
            searches.append(VectorUse(request_sha256=digest, disposition='completed', hits=hits))
            return [hit.model_dump(mode='json') for hit in hits]

        if monotonic() >= deadline:
            raise TimeoutError('Case deadline reached during capability setup')
        observation = execute(
            repository, binding.admission, sources, model, len(responses), deadline,
            lambda _: next(substitutions), model_assets=model_assets,
            vector_search=search if service is not None else None,
        )
    return CapabilityObservation(
        binding_sha256=binding.digest, observation=observation, model_bytes_mounted=asset_bytes,
        service_opened=service is not None, searches=tuple(searches),
    )

def _verify_model_platform(admission: Admission, reference: ModelReference) -> None:
    image = f'sha256:{admission.image}'
    observed = subprocess.check_output(
        ['docker', 'image', 'inspect', '--format', '{{.Id}} {{.Os}}/{{.Architecture}}', image],
        text=True, timeout=10,
    ).strip()
    manifest = approved_model_manifest(reference)
    if observed != f'{image} {manifest.platform}':
        raise ValueError('The admitted candidate image does not match the model asset platform')
