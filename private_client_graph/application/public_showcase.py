"""Serve an integrity-checked showcase projection with no Workbench dependency."""
from functools import lru_cache
import json
from pathlib import Path

from private_client_graph.published import publication_digest

SHOWCASE = Path(__file__).resolve().parents[1] / 'published' / 'architecture-showcase.v1.json'
SHOWCASE_EXPERIMENT = 'd46b93dfb1a9545d9ee97bf4171b6f4d'


@lru_cache(maxsize=1)
def _load(path: Path, identity: tuple[int, int, int]) -> dict:
    snapshot = json.loads(path.read_bytes())
    if (snapshot['schema_version'] != 1 or snapshot['workspace']['id'] != SHOWCASE_EXPERIMENT
            or snapshot['integrity'] != publication_digest(snapshot)):
        raise ValueError('Invalid public showcase snapshot')
    return snapshot


def read_showcase() -> dict:
    value = SHOWCASE.stat()
    return _load(SHOWCASE, (value.st_ino, value.st_mtime_ns, value.st_size))
