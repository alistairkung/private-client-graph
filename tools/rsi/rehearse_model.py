"""Run the retained offline embedding fixture against newly admitted model bytes."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory

from private_client_graph.rsi.provisioning.model_assets import (
    StagedModelAssets,
    model_catalogue,
    stage_model_assets,
)

_RETAINED_IMAGE = 'sha256:7948909fe1b52bf9bc4e903661a698968142b7899bc99994fdf8da5c6140fedf'
_PLATFORM = 'linux/arm64'
_DEMO_SHA256 = '6bf6b5b892cfbce055334923f866c5ae408111a619441211a345ddbdf13d8407'
_DEMO_BYTES = 6616
_VECTOR_SHA256 = '56ff9d2559b778bfd6ede5ac7a3d1f778f497f945060056929bf21fff291cd36'
_CPUS = 1
_MEMORY_MIB = 512
_PIDS = 32
_WORKER_SECONDS = 15
_KILL_GRACE_SECONDS = 2


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, required=True)
    parser.add_argument('--demo', type=Path, required=True)
    parser.add_argument('--docker-socket', type=Path, required=True)
    parser.add_argument('--retained-scratch', action='store_true', required=True,
                        help='Use the pinned standalone rehearsal image')
    args = parser.parse_args()
    try:
        result = rehearse(args.assets, args.demo, args.docker_socket)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'Model rehearsal failed: {exc}\n')
    print(json.dumps(result, indent=2, sort_keys=True))


def rehearse(assets: Path, demo: Path, docker_socket: Path) -> dict:
    with TemporaryDirectory(prefix='rsi-model-rehearsal-') as temporary:
        workspace = Path(temporary)
        with stage_model_assets(model_catalogue()[0], assets, workspace) as staged:
            demo_file = _snapshot_demo(demo, workspace)
            docker = _local_docker(docker_socket, workspace)
            _verify_image(docker)
            runs = [_run_fixture(docker, demo_file, staged) for _ in range(2)]
            _verify_replay(runs[0], runs[1], staged)
            return {
                'mode': 'standalone-retained-scratch',
                'manifest': json.loads(staged.manifest_file.read_bytes()),
                'manifest_sha256': staged.manifest_sha256,
                'runtime': {
                    'image': _RETAINED_IMAGE,
                    'platform': _PLATFORM,
                    'demo_sha256': _DEMO_SHA256,
                    'network': 'none',
                    'memory_bytes': _MEMORY_MIB * 1024 * 1024,
                    'pids': _PIDS,
                    'cpus': _CPUS,
                    'worker_timeout_seconds': _WORKER_SECONDS,
                    'kill_grace_seconds': _KILL_GRACE_SECONDS,
                },
                'paid_calls': 0,
                'runs': runs,
            }


def _snapshot_demo(source: Path, workspace: Path) -> Path:
    with source.open('rb') as stream:
        content = stream.read(_DEMO_BYTES + 1)
    if len(content) != _DEMO_BYTES or sha256(content).hexdigest() != _DEMO_SHA256:
        raise ValueError('Demo source differs from the retained rehearsal digest')
    target = workspace / 'demo.py'
    target.write_bytes(content)
    target.chmod(0o444)
    return target


def _local_docker(socket: Path, workspace: Path) -> list[str]:
    docker = which('docker')
    if docker is None or not socket.is_absolute() or not socket.is_socket():
        raise ValueError('A trusted Docker executable and absolute local Unix socket are required')
    config = workspace / 'docker-config'
    config.mkdir(mode=0o700)
    return [docker, '--config', str(config), '--host', f'unix://{socket}']


def _verify_image(docker: list[str]) -> None:
    expected = f'{_RETAINED_IMAGE} {_PLATFORM}'
    observed = _docker_output(docker, 'image', 'inspect', '--format',
                              '{{.Id}} {{.Os}}/{{.Architecture}}', _RETAINED_IMAGE)
    if observed.strip() != expected:
        raise ValueError('Retained scratch image ID or platform differs from the reviewed rehearsal')


def _run_fixture(docker: list[str], demo: Path, staged: StagedModelAssets) -> dict:
    output = _docker_output(
        docker, 'run', '--rm', '--pull=never', '--platform', _PLATFORM, '--network=none',
        '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
        f'--memory={_MEMORY_MIB}m', f'--memory-swap={_MEMORY_MIB}m',
        f'--cpus={_CPUS}', f'--pids-limit={_PIDS}', '--user=10001:10001',
        '--entrypoint=/usr/bin/timeout',
        '--mount', f'type=bind,src={demo},dst=/demo/demo.py,readonly',
        '--mount', f'type=bind,src={staged.manifest_file},dst=/demo/model.json,readonly',
        '--mount', f'type=bind,src={staged.directory},dst=/demo/assets,readonly',
        _RETAINED_IMAGE, '-k', f'{_KILL_GRACE_SECONDS}s', f'{_WORKER_SECONDS}s',
        '/usr/local/bin/python', '-S', '/demo/demo.py',
    )
    return json.loads(output)


def _docker_output(docker: list[str], *arguments: str) -> str:
    result = subprocess.run(
        [*docker, *arguments], check=False, capture_output=True, text=True, timeout=25,
        env={'PATH': os.defpath},
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f'Docker {arguments[0]} failed')
    return result.stdout


def _verify_replay(first: dict, second: dict, staged: StagedModelAssets) -> None:
    for result in (first, second):
        if result.get('manifest_sha256') != staged.manifest_sha256:
            raise ValueError('Worker manifest differs from the owner admission')
        if result.get('asset_bytes') != staged.asset_bytes:
            raise ValueError('Worker byte count differs from the owner admission')
        if result.get('active_interfaces') != ['lo']:
            raise ValueError('Worker reported an active network interface other than loopback')
        if result.get('vector_sha256') != _VECTOR_SHA256:
            raise ValueError('Embedding vector bytes differ from the retained rehearsal')
    first_replay, second_replay = (
        {key: value for key, value in result.items() if key not in {'interfaces', 'resources'}}
        for result in (first, second)
    )
    if first_replay != second_replay:
        raise ValueError('Retrieval results differ between fresh containers')


if __name__ == '__main__':
    main()
