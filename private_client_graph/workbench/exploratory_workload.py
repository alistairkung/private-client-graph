"""Read one explicitly released, source-only workload from private custody."""

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import TypeAdapter

from private_client_graph.research.exploratory_release import (
    Digest, ExploratoryManifest, ExploratoryRelease, ExploratoryWorkload,
)
from private_client_graph.research.exploratory_reference import ConsensusReference, read_reference


_DIGEST = TypeAdapter(Digest)


def mount_exploratory_workload(app: FastAPI, prefix: str) -> bool:
    """Mount the private viewer when a committed release is configured."""
    directory = os.getenv('PCG_EXPLORATORY_WORKLOAD_DIR')
    digest = os.getenv('PCG_EXPLORATORY_MANIFEST_SHA256')
    reference = os.getenv('PCG_EXPLORATORY_REFERENCE_FILE')
    reference_digest = os.getenv('PCG_EXPLORATORY_REFERENCE_SHA256')
    if all(value is None for value in (directory, digest, reference, reference_digest)):
        return False
    if not directory or not digest:
        raise ValueError('Exploratory Workbench requires a directory and manifest digest.')
    if (reference is None) != (reference_digest is None):
        raise ValueError('The exploratory reference requires both its file and exact commitment.')
    release = ExploratoryRelease(Path(directory), _DIGEST.validate_python(digest))

    @app.get(f'{prefix}/exploratory-workload', response_model=ExploratoryManifest)
    def metadata() -> ExploratoryManifest:
        return _read_released_workload(release).manifest

    @app.get(f'{prefix}/exploratory-workload/sources', response_model=ExploratoryWorkload)
    def sources() -> ExploratoryWorkload:
        return _read_released_workload(release)

    if reference is not None and reference_digest is not None:
        _mount_reference(app, prefix, release, Path(reference), _DIGEST.validate_python(reference_digest))
    return True


def _mount_reference(app: FastAPI, prefix: str, release: ExploratoryRelease, path: Path, digest: str) -> None:
    @app.get(f'{prefix}/exploratory-workload/reference', response_model=ConsensusReference)
    def reference() -> ConsensusReference:
        workload = _read_released_workload(release)
        try:
            return read_reference(path, digest, workload_id=workload.manifest.workload_id,
                                  source_file_sha256=workload.manifest.source_file_sha256,
                                  sources=list(workload.sources))
        except (ValueError, OSError):
            raise HTTPException(409, 'The exploratory reference could not be verified.') from None


def _read_released_workload(release: ExploratoryRelease) -> ExploratoryWorkload:
    # Exceptions from local custody, such as a permission failure or invalid
    # input fields, can contain private paths or Source text.
    try:
        return release.read()
    except (ValueError, OSError):
        raise HTTPException(409, 'The released exploratory workload could not be verified.') from None
