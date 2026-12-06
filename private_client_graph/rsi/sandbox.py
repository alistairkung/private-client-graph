"""A short-lived Docker sandbox with an isolated Git checkout and bounded I/O."""
from contextlib import contextmanager
import os
from pathlib import Path
import selectors
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

from .contracts import ProcessResult
from .provisioning.model_assets import StagedModelAssets
from .git_store import stage

_ARCHIVE_LIMIT = 40 * 1024 * 1024
_OUTPUT_LIMIT = 2 * 1024 * 1024
_WORKSPACE = '/work/repo'


class OutputLimit(Exception):
    pass


class SandboxStopped(Exception):
    pass


class Pipe:
    def __init__(self, file, deadline: float, limit: int = _OUTPUT_LIMIT, stop: Event | None = None):
        self.file = file
        self.deadline = deadline
        self.remaining = limit
        self.buffer = b''
        self.stop = stop

    def read(self) -> bytes:
        _wait_for(self.file, selectors.EVENT_READ, self.deadline, self.stop)
        data = os.read(self.file.fileno(), min(65536, self.remaining + 1))
        self.remaining -= len(data)
        if self.remaining < 0:
            raise OutputLimit('Sandbox output ceiling reached')
        return data

    def line(self, max_bytes: int | None = None) -> bytes:
        while b'\n' not in self.buffer:
            if max_bytes is not None and len(self.buffer) >= max_bytes:
                raise OutputLimit('Sandbox frame ceiling reached')
            data = self.read()
            if not data:
                line, self.buffer = self.buffer, b''
                return line
            self.buffer += data
        line, _, self.buffer = self.buffer.partition(b'\n')
        if max_bytes is not None and len(line) + 1 > max_bytes:
            raise OutputLimit('Sandbox frame ceiling reached')
        return line + b'\n'


def write_input(file, data: bytes, deadline: float) -> None:
    """Keep the owner-side deadline even if a worker stops reading its input."""
    descriptor = file.fileno()
    os.set_blocking(descriptor, False)
    pending = memoryview(data)
    try:
        while pending:
            _wait_for(file, selectors.EVENT_WRITE, deadline)
            try:
                written = os.write(descriptor, pending)
            except BlockingIOError:
                continue
            pending = pending[written:]
    finally:
        os.set_blocking(descriptor, True)


def _wait_for(file, event: int, deadline: float, stop: Event | None = None) -> None:
    with selectors.DefaultSelector() as wait:
        wait.register(file, event)
        while True:
            if stop is not None and stop.is_set():
                raise SandboxStopped
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError('Sandbox deadline reached')
            if wait.select(remaining if stop is None else min(remaining, 0.1)):
                return


class Sandbox:
    def __init__(self, identity: str):
        self.identity = identity

    def exec(self, *command: str, interactive: bool = False, stderr=subprocess.STDOUT,
             env: dict[str, str] | None = None) -> subprocess.Popen:
        options = ['-i'] if interactive else []
        for name, value in (env or {}).items():
            options.extend(('-e', f'{name}={value}'))
        return subprocess.Popen(['docker', 'exec', *options, '-w', _WORKSPACE,
                                 self.identity, *command],
                                stdin=subprocess.PIPE if interactive else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=stderr)

    def run(self, *command: str, deadline: float, env: dict[str, str] | None = None,
            stop: Event | None = None, output_limit: int = _OUTPUT_LIMIT) -> ProcessResult:
        output = bytearray()
        with self.exec(*command, env=env) as process:
            assert process.stdout is not None
            pipe = Pipe(process.stdout, deadline, limit=output_limit, stop=stop)
            try:
                while chunk := pipe.read():
                    output.extend(chunk)
                exit_code = process.wait(timeout=max(0, deadline - monotonic()))
                return ProcessResult(exit_code=exit_code, output=output.decode(errors='replace'))
            except SandboxStopped:
                process.kill()
                return ProcessResult(exit_code=None, output=output.decode(errors='replace'))
            except (TimeoutError, subprocess.TimeoutExpired, OutputLimit) as error:
                process.kill()
                return ProcessResult(exit_code=None, output=output.decode(errors='replace'),
                                     timed_out=not isinstance(error, OutputLimit),
                                     output_limited=isinstance(error, OutputLimit))

    def archive(self, path: Path) -> None:
        with self.exec('tar', '--exclude=./.git', '--exclude=./.pytest_cache', '-cf', '-', '.',
                       stderr=subprocess.DEVNULL) as process, path.open('wb') as output:
            assert process.stdout is not None
            pipe = Pipe(process.stdout, monotonic() + 15, _ARCHIVE_LIMIT)
            try:
                while chunk := pipe.read():
                    output.write(chunk)
                if process.wait(timeout=2):
                    raise ValueError('Candidate workspace could not be archived')
            except (TimeoutError, OutputLimit, subprocess.TimeoutExpired):
                process.kill()
                raise


def resolve_image(image: str) -> str:
    identity = subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', image],
                                       text=True, timeout=10).strip()
    if not identity.startswith('sha256:'):
        raise ValueError('A local immutable OCI image identity is required')
    return identity


@contextmanager
def isolated(repository: Path, commit: str, image: str, *, model_assets: StagedModelAssets | None = None,
             read_only: bool = False):
    name = 'pcg-rsi-' + uuid4().hex
    with TemporaryDirectory(prefix='rsi-sandbox-') as folder:
        checkout = Path(folder) / 'checkout'
        stage(repository, commit, checkout)
        work_mount = (['--mount', f'type=bind,src={checkout},dst=/work/repo,readonly'] if read_only
                      else ['--tmpfs=/work:rw,exec,nosuid,nodev,size=32m,mode=1777'])
        initialize = ('mkdir /tmp/rsi-home' if read_only
                      else 'mkdir /tmp/rsi-home /work/repo; cp -R /seed/. /work/repo')
        assets_mount = []
        if model_assets is not None:
            assets_mount = ['--mount', f'type=bind,src={model_assets.directory},dst=/rsi-model-assets,readonly']
        try:
            subprocess.run([
                'docker', 'run', '--detach', '--pull=never', '--name', name, '--init',
                '--network=none', '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
                '--user=10001:10001', '--log-driver=none', '--memory=1024m', '--cpus=2', '--pids-limit=128',
                '--env=PYTHONPATH=/work/repo',
                *work_mount,
                '--tmpfs=/tmp:rw,exec,nosuid,nodev,size=96m,mode=1777',
                '--mount', f'type=bind,src={checkout},dst=/seed,readonly', *assets_mount,
                image, 'sh', '-ec',
                initialize + '; touch /tmp/rsi-ready; exec sleep infinity',
            ], check=True, capture_output=True, timeout=25)
            deadline = monotonic() + 5
            while monotonic() < deadline:
                ready = subprocess.run(['docker', 'exec', name, 'test', '-f', '/tmp/rsi-ready'],
                                       capture_output=True, timeout=3)
                if ready.returncode == 0:
                    break
                sleep(0.15)
            else:
                raise ValueError('Candidate sandbox did not initialize')
            yield Sandbox(name)
        finally:
            subprocess.run(['docker', 'rm', '-fv', name], capture_output=True, timeout=15)
