"""Owner-only runner for the pinned synthetic exact-vector service rehearsal."""

from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, StringConstraints

from ..contracts import Contract, Digest
from ..sandbox import Pipe, write_input
from . import _vector_worker as worker

_IMAGE = '4f5d923c9dcea037f57bda425dd209f3ec643da2f0b74227f68d09dab0b3bb36'
_PLATFORM: Literal['linux/arm64'] = 'linux/arm64'
_WORKER_SHA256 = '3e6d1c31e28b1974cec132fbf048c1f55b5279b019e3f7474f11d0e25d0b84db'
_WORKER_BYTES = 32 * 1024
_CONFIG_SHA256 = '5d846e43bc43c3dae9e1ca00203a36130765568fb819a6647f32de59ea007956'
_SEED_SHA256 = '3583b20acb20465c97501057cfc6af353b5f587bab438bb8845c133752495e2c'
_ENV = {'PATH': os.defpath, 'LC_ALL': 'C'}


class VectorServiceIdentity(Contract):
    """Commits the owner replay to a worker image, protocol, and immutable seed."""

    capability: Literal['exact-vector-v1'] = 'exact-vector-v1'
    image_sha256: Digest
    platform: Literal['linux/arm64'] = _PLATFORM
    worker_sha256: Digest
    config_sha256: Digest
    seed_sha256: Digest
    vectors: int
    seed_bytes: int


class VectorHit(Contract):
    id: Annotated[str, StringConstraints(pattern=r'^[a-z0-9][a-z0-9._-]{0,62}$')]
    cosine: float = Field(strict=True, allow_inf_nan=False, ge=-1, le=1)


class _SearchResult(Contract):
    kind: Literal['result']
    hits: tuple[VectorHit, ...] = Field(max_length=worker.MAX_HITS)


class VectorService:
    """Sequential owner transport for one worker lifetime."""

    def __init__(self, identity: VectorServiceIdentity, process: subprocess.Popen,
                 deadline: float, document_ids: frozenset[str]):
        self.identity = identity
        self._process = process
        self._deadline = deadline
        self._document_ids = document_ids
        self._remaining = worker.MAX_QUERIES
        assert process.stdout is not None
        self._output = Pipe(process.stdout, deadline, worker.FRAME_BYTES * (worker.MAX_QUERIES + 1))

    def search(self, vector: list[float] | tuple[float, ...], top_k: int, *,
               case_deadline: float | None = None) -> tuple[VectorHit, ...]:
        if self._remaining == 0:
            raise ValueError('Vector-service query ceiling reached')
        query, limit = worker.request({'kind': 'search', 'vector': vector, 'top_k': top_k})
        now = monotonic()
        deadline = min(self._deadline, now + worker.REQUEST_SECONDS)
        if case_deadline is not None:
            deadline = min(deadline, case_deadline)
        if now >= deadline:
            raise TimeoutError('Vector-service deadline reached before dispatch')
        self._remaining -= 1
        assert self._process.stdin is not None
        write_input(self._process.stdin,
                    worker.frame({'kind': 'search', 'vector': query, 'top_k': limit}), deadline)
        result = _SearchResult.model_validate(self._receive(deadline))
        ids = {hit.id for hit in result.hits}
        if (len(result.hits) != min(limit, len(self._document_ids))
                or len(ids) != len(result.hits) or not ids <= self._document_ids):
            raise ValueError('Vector service returned unexpected document IDs')
        if list(result.hits) != sorted(result.hits, key=lambda hit: (-hit.cosine, hit.id)):
            raise ValueError('Vector service returned hits out of rank order')
        return result.hits

    def _ready(self, deadline: float) -> None:
        if self._receive(deadline) != {
            'kind': 'ready',
            'config_sha256': self.identity.config_sha256,
            'seed_sha256': self.identity.seed_sha256,
        }:
            raise ValueError('Vector service reported an unexpected configuration or seed')

    def _receive(self, deadline: float) -> dict:
        self._output.deadline = deadline
        return worker.packet(self._output.line(max_bytes=worker.FRAME_BYTES))

    def _finish(self) -> None:
        assert self._process.stdin is not None
        self._process.stdin.close()
        self._output.deadline = self._deadline
        if self._output.line(max_bytes=worker.FRAME_BYTES):
            raise ValueError('Vector service emitted an unsolicited frame')
        if self._process.wait(timeout=max(0, self._deadline - monotonic())):
            raise RuntimeError('Vector service exited unsuccessfully')


def synthetic_vector_service_identity() -> VectorServiceIdentity:
    return _rehearsal_inputs()[3]


@contextmanager
def open_synthetic_vector_service(docker_socket: Path):
    """Launch the single approved synthetic fixture in a fresh offline worker."""
    script, config, seed, identity = _rehearsal_inputs()
    document_ids = frozenset(worker.read_seed(seed))
    name = 'pcg-rsi-vector-' + uuid4().hex
    with TemporaryDirectory(prefix='rsi-vector-service-') as directory:
        workspace = Path(directory)
        docker = _local_docker(docker_socket, workspace)
        _verify_image(docker, identity)
        mounts = _stage_mounts(workspace, config, seed)
        with _run_worker(docker, name, mounts, script, identity) as (process, started):
            service = VectorService(identity, process, started + worker.SERVICE_SECONDS, document_ids)
            service._ready(started + worker.READY_SECONDS)
            yield service
            service._finish()


def _rehearsal_inputs() -> tuple[bytes, bytes, bytes, VectorServiceIdentity]:
    seed = b''.join(
        worker.ROW.pack(document_id, x, y, *([0] * (worker.DIMENSIONS - 2)))
        for document_id, x, y in (
            (b'synthetic-east', 1, 0),
            (b'synthetic-north', 0, 1),
            (b'synthetic-southeast', 0.6, -0.8),
            (b'synthetic-west', -1, 0),
        )
    )
    config = worker.configuration()
    with Path(worker.__file__).open('rb') as stream:
        script = stream.read(_WORKER_BYTES + 1)
    if len(script) > _WORKER_BYTES or sha256(script).hexdigest() != _WORKER_SHA256:
        raise ValueError('Vector-service worker differs from the approved digest')
    if sha256(config).hexdigest() != _CONFIG_SHA256:
        raise ValueError('Vector-service configuration differs from the approved digest')
    if sha256(seed).hexdigest() != _SEED_SHA256:
        raise ValueError('Vector-service seed differs from the approved digest')
    identity = VectorServiceIdentity(
        image_sha256=_IMAGE, worker_sha256=_WORKER_SHA256,
        config_sha256=_CONFIG_SHA256, seed_sha256=_SEED_SHA256,
        vectors=len(seed) // worker.ROW.size, seed_bytes=len(seed),
    )
    return script, config, seed, identity


def _local_docker(socket: Path, workspace: Path) -> list[str]:
    docker = which('docker')
    if docker is None or not socket.is_absolute() or not socket.is_socket():
        raise ValueError('A trusted Docker executable and absolute local Unix socket are required')
    config = workspace / 'docker-config'
    config.mkdir(mode=0o700)
    return [docker, '--config', str(config), '--host', f'unix://{socket}']


def _verify_image(docker: list[str], identity: VectorServiceIdentity) -> None:
    image = f'sha256:{identity.image_sha256}'
    observed = _docker(docker, 'image', 'inspect', '--format',
                       '{{.Id}} {{.Os}}/{{.Architecture}} {{json (index .Config "Volumes")}}',
                       image).stdout.strip()
    if observed != f'{image} {identity.platform} null':
        raise ValueError('Vector-service image differs from the approved identity or declares volumes')


def _stage_mounts(workspace: Path, config: bytes, seed: bytes) -> list[str]:
    mounts: list[str] = []
    for basename, content in (('service-config.json', config), ('service-seed.bin', seed)):
        file = workspace / basename
        file.write_bytes(content)
        file.chmod(0o444)
        mounts.extend(('--mount', f'type=bind,src={file},dst=/{basename},readonly'))
    return mounts


@contextmanager
def _run_worker(docker: list[str], name: str, mounts: list[str], script: bytes,
                identity: VectorServiceIdentity):
    try:
        _docker(
            docker, 'create', '--interactive', '--rm', '--pull=never', '--name', name,
            '--platform', identity.platform, '--network=none', '--ipc=none',
            '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
            '--user=10001:10001', '--log-driver=none', '--no-healthcheck',
            f'--cpus={worker.CPUS}', f'--memory={worker.MEMORY_MIB}m', f'--memory-swap={worker.MEMORY_MIB}m',
            f'--pids-limit={worker.PIDS}', *mounts,
            '--entrypoint=/usr/bin/timeout', f'sha256:{identity.image_sha256}',
            '--signal=KILL', f'{worker.SERVICE_SECONDS}s',
            '/usr/local/bin/python', '-I', '-S', '-B', '-c', script.decode('utf-8'),
            identity.seed_sha256, identity.config_sha256,
        )
        started = monotonic()
        with subprocess.Popen([*docker, 'start', '--attach', '--interactive', name],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=_ENV) as process:
            try:
                yield process, started
            finally:
                if process.poll() is None:
                    process.kill()
    finally:
        _discard_worker(docker, name)


def _discard_worker(docker: list[str], name: str) -> None:
    deadline = monotonic() + 2
    while True:
        removed = _docker(docker, 'rm', '-fv', name, check=False)
        if removed.returncode == 0 or 'No such container:' in removed.stderr:
            return
        # Docker may already be removing the worker when its attached CLI is interrupted.
        if (f'removal of container {name} is already in progress' not in removed.stderr
                or monotonic() >= deadline):
            raise RuntimeError('Could not discard the vector-service worker')
        sleep(0.05)


def _docker(docker: list[str], *arguments: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run([*docker, *arguments], capture_output=True, text=True,
                                timeout=5, env=_ENV)
    except subprocess.TimeoutExpired:
        raise TimeoutError(f'Docker {arguments[0]} exceeded the control deadline') from None
    if check and result.returncode:
        raise RuntimeError(f'Docker {arguments[0]} failed: {result.stderr.strip()}')
    return result
