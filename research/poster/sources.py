"""Read retained custody and record the digests of the inputs used for the poster."""
import hashlib
import json
from pathlib import Path


class Sources:
    def __init__(self, runs: Path):
        self.runs = runs
        self.digests: dict[str, str] = {}

    def read(self, path: Path, expected: str | None = None):
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if expected is not None and digest != expected:
            raise ValueError(f'Artifact digest differs from its commitment: {path.name}')
        self.digests[path.relative_to(self.runs).as_posix()] = digest
        return json.loads(raw)

    def sealed(self, directory: Path, name: str):
        manifest = (directory / 'SHA256SUMS').read_text()
        seals = dict(line.split(maxsplit=1)[::-1] for line in manifest.splitlines())
        return self.read(directory / name, seals[name])

    def label(self, path: Path) -> str:
        return path.relative_to(self.runs).as_posix()


def select(directory: Path, pattern: str) -> Path:
    matches = sorted(directory.glob(pattern))
    if len(matches) != 1:
        raise ValueError(f'Expected one retained artifact for {directory.name}/{pattern}, found {len(matches)}')
    return matches[0]


def complete_sum(values):
    values = list(values)
    if all(value is not None for value in values):
        return sum(values)
    return None
