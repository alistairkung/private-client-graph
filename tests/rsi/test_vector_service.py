from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from private_client_graph.rsi.provisioning import _vector_worker as protocol
from private_client_graph.rsi.provisioning import vector_service
from private_client_graph.rsi.sandbox import OutputLimit
from tools.rsi import rehearse_vector_service


def components(x, y):
    return [x, y] + [0] * (protocol.DIMENSIONS - 2)


@pytest.fixture
def local_worker(monkeypatch):
    """Drive the real frame loop over pipes with Docker control in a test double."""
    def install(failure=None):
        events = []
        mounts = {}
        monkeypatch.setattr(vector_service, '_local_docker', lambda *_: ['trusted-docker'])

        def docker(_, command, *args, check=True):
            events.append(command)
            if command == 'image':
                volume = '{}' if failure == 'image_volumes' else 'null'
                return SimpleNamespace(stdout=f'sha256:{vector_service._IMAGE} linux/arm64 {volume}\n')
            if command == 'create':
                _check_container_flags(args)
                for item, value in zip(args, args[1:]):
                    if item != '--mount':
                        continue
                    kind, source, destination, mode = value.split(',')
                    assert kind == 'type=bind' and mode == 'readonly'
                    path = Path(source.removeprefix('src='))
                    assert path.stat().st_mode & 0o777 == 0o444
                    mounts[destination.removeprefix('dst=')] = path
                assert set(mounts) == {'/service-config.json', '/service-seed.bin'}
                script = args[args.index('-c') + 1]
                assert sha256(script.encode()).hexdigest() == vector_service._WORKER_SHA256
                assert args[-2:] == (vector_service._SEED_SHA256, vector_service._CONFIG_SHA256)
                install.script = script
            if command == 'rm':
                assert args[0] == '-fv'
                if failure == 'auto_remove_race' and events.count('rm') == 1:
                    return SimpleNamespace(
                        returncode=1, stderr=f'removal of container {args[1]} is already in progress',
                    )
                return SimpleNamespace(returncode=0)

        def start(args, **kwargs):
            events.append('start')
            assert args[1:4] == ['start', '--attach', '--interactive']
            script = install.script
            for mount, source in mounts.items():
                script = script.replace(repr(mount), repr(str(source)))
            if failure == 'mount_hash':
                seed = mounts['/service-seed.bin']
                seed.unlink()
                seed.write_bytes(b'0' * 6400)
            if failure == 'ready_timeout':
                script = 'from time import sleep; sleep(20)'
            if failure == 'oversize':
                script = "print('x' * 65536, flush=True)"
            return subprocess.Popen(
                [sys.executable, '-I', '-S', '-B', '-c', script,
                 vector_service._SEED_SHA256, vector_service._CONFIG_SHA256],
                **kwargs,
            )

        monkeypatch.setattr(vector_service, '_docker', docker)
        monkeypatch.setattr(vector_service, 'subprocess', SimpleNamespace(
            Popen=start, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL,
        ))
        return events

    return install


def _check_container_flags(args):
    assert {'--pull=never', '--interactive', '--rm', '--network=none', '--ipc=none', '--read-only',
            '--cap-drop=ALL', '--security-opt=no-new-privileges', '--user=10001:10001',
            '--log-driver=none', '--memory=512m', '--memory-swap=512m', '--pids-limit=32',
            '--cpus=1', '--no-healthcheck', '--entrypoint=/usr/bin/timeout', '--signal=KILL',
            '15s', '-I', '-S', '-B'} <= set(args)
    assert '--privileged' not in args and '--publish' not in args and '--volume' not in args


def test_replay_reports_identity_scores_and_ties(local_worker):
    events = local_worker()
    report = rehearse_vector_service.rehearse(Path('/unused.sock'))
    assert report['paid_calls'] == 0
    assert report['configuration']['request_seconds'] == 5
    first, second = report['runs']
    assert first == second
    assert first['identity']['platform'] == 'linux/arm64'
    assert first['identity']['seed_bytes'] == 6400
    assert first['results'][0][1]['cosine'] == pytest.approx(0.6)
    assert first['results'][1][1:3] == [
        {'id': 'synthetic-east', 'cosine': 0.0}, {'id': 'synthetic-west', 'cosine': 0.0},
    ]
    assert events == ['image', 'create', 'start', 'rm'] * 2


@pytest.mark.parametrize(('failure', 'exception', 'events'), [
    ('image_volumes', ValueError, ['image']),
    ('mount_hash', ValueError, ['image', 'create', 'start', 'rm']),
    ('ready_timeout', TimeoutError, ['image', 'create', 'start', 'rm']),
    ('oversize', OutputLimit, ['image', 'create', 'start', 'rm']),
])
def test_replay_fails_closed_and_removes_created_workers(local_worker, failure, exception, events):
    observed = local_worker(failure)
    with pytest.raises(exception):
        rehearse_vector_service.rehearse(Path('/unused.sock'))
    assert observed == events


@pytest.mark.parametrize('field', ['_WORKER_SHA256', '_CONFIG_SHA256', '_SEED_SHA256'])
def test_owner_rejects_commitment_drift_before_docker(local_worker, monkeypatch, field):
    observed = local_worker()
    monkeypatch.setattr(vector_service, field, '0' * 64)
    with pytest.raises(ValueError, match='approved digest'):
        rehearse_vector_service.rehearse(Path('/unused.sock'))
    assert not observed


@pytest.mark.parametrize(('query', 'limit'), [
    ([1, 0], 1), (components(1, 0), True), (components(1, 0), 11),
    (components(float('nan'), 0), 1), (components(True, 0), 1),
    (components(0.5, 0), 1),
])
def test_owner_rejects_invalid_requests_without_dispatch(local_worker, query, limit):
    local_worker()
    with vector_service.open_synthetic_vector_service(Path('/unused.sock')) as service:
        with pytest.raises(ValueError):
            service.search(query, top_k=limit)
        assert service.search(components(1, 0), top_k=1)[0].id == 'synthetic-east'


def test_owner_enforces_per_run_query_limit(local_worker):
    local_worker()
    with vector_service.open_synthetic_vector_service(Path('/unused.sock')) as service:
        for _ in range(protocol.MAX_QUERIES):
            assert len(service.search(components(1, 0), top_k=1)) == 1
        with pytest.raises(ValueError, match='query ceiling'):
            service.search(components(1, 0), top_k=1)


def test_auto_remove_race_preserves_the_caller_error(local_worker):
    events = local_worker('auto_remove_race')
    with pytest.raises(ValueError, match='Caller stopped'):
        with vector_service.open_synthetic_vector_service(Path('/unused.sock')):
            raise ValueError('Caller stopped')
    assert events == ['image', 'create', 'start', 'rm', 'rm']


def test_wire_and_seed_schemas_reject_ambiguous_inputs():
    with pytest.raises(ValueError, match='distinct keys'):
        protocol.packet(b'{"kind":"search","kind":"search"}\n')
    row = protocol.ROW.pack(b'synthetic-duplicate', *components(1, 0))
    with pytest.raises(ValueError, match='duplicate document ID'):
        protocol.read_seed(row * 2)
    with pytest.raises(ValueError, match='row count'):
        protocol.read_seed(row * (protocol.MAX_VECTORS + 1))
