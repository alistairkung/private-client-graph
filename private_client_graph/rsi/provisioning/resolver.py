"""Trusted package resolver and wheel downloader for supported Linux CPU profiles."""

from hashlib import sha256
import json
from pathlib import Path
from pathlib import PurePosixPath
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from time import monotonic
from uuid import uuid4

from .contracts import (Artifact, PackageBuildInput, PackageProfileRequest,
                        ProvisionedPackageProfile, ResourceLimits)
from .artifacts import verify_wheelhouse
from .policy import PACKAGE_SOURCE, request_digest, resolve_profile

_LOCKED_REQUIREMENT = re.compile(
    r'^([A-Za-z0-9_.-]+)==([A-Za-z0-9][A-Za-z0-9.!+_-]*)'
    r'(?P<hashes>(?:\s+--hash=sha256:[a-f0-9]{64})+)$')
# The resolver's glibc floor permits all older compatible CPython wheels.
_PLATFORMS = {
    architecture: (
        f'{architecture}-manylinux_2_28',
        tuple(f'manylinux_2_{version}_{architecture}' for version in range(28, 16, -1))
        + (f'manylinux2014_{architecture}',),
    )
    for architecture in ('x86_64', 'aarch64')
}


class ResolvedWheels:
    """Bytes and artifact metadata returned for an offline installation."""

    def __init__(self, lockfile: bytes, artifacts: tuple[Artifact, ...], wheelhouse: Path):
        self.lockfile = lockfile
        self.artifacts = artifacts
        self.wheelhouse = wheelhouse
        self.lockfile_sha256 = sha256(lockfile).hexdigest()


def publish_build_input(request: PackageProfileRequest, resolved: ResolvedWheels,
                        directory: Path, *, base_image: str,
                        base_image_reference: str) -> PackageBuildInput:
    """Publish verified inputs and immutable OCI labels for the trusted builder."""
    resolve_profile(request)
    if not re.fullmatch(r'[a-f0-9]{64}', base_image):
        raise ValueError('Base image must be an immutable SHA-256 digest')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9./_:-]*@sha256:[a-f0-9]{64}',
                        base_image_reference):
        raise ValueError('Base image reference must be pinned by an OCI SHA-256 digest')
    if sha256(resolved.lockfile).hexdigest() != resolved.lockfile_sha256:
        raise ValueError('Dependency lockfile changed after resolution')
    _verify_resolved_artifacts(request, resolved)
    directory.mkdir(parents=True, exist_ok=False, mode=0o700)
    directory.chmod(0o700)
    wheelhouse = directory / 'wheelhouse'
    shutil.copytree(resolved.wheelhouse, wheelhouse)
    request_file = directory / 'request.json'
    lockfile = directory / 'requirements.txt'
    manifest = directory / 'build.json'
    request_file.write_bytes(_canonical_json(request.model_dump(mode='json')))
    lockfile.write_bytes(resolved.lockfile)
    request_sha256 = request_digest(request)
    document = {
        'candidate_commit': request.candidate_commit,
        'candidate_tree': request.candidate_tree,
        'request_sha256': request_sha256,
        'lockfile_sha256': resolved.lockfile_sha256,
        'base_image': base_image,
        'base_image_reference': base_image_reference,
        'artifacts': [artifact.model_dump(mode='json') for artifact in resolved.artifacts],
    }
    manifest.write_bytes(_canonical_json(document))
    _restrict_directory_tree(directory)
    labels = {
        'org.private-client-graph.rsi.request-sha256': request_sha256,
        'org.private-client-graph.rsi.lock-sha256': resolved.lockfile_sha256,
        'org.private-client-graph.rsi.base-image': base_image,
        'org.private-client-graph.rsi.candidate-commit': request.candidate_commit,
        'org.private-client-graph.rsi.candidate-tree': request.candidate_tree,
    }
    return PackageBuildInput(
        request_file=str(request_file), lockfile=str(lockfile), wheelhouse=str(wheelhouse),
        manifest=str(manifest), request_sha256=request_sha256,
        lockfile_sha256=resolved.lockfile_sha256, base_image=base_image,
        base_image_reference=base_image_reference, labels=labels,
    )


def write_profile_receipt(profile: ProvisionedPackageProfile, directory: Path) -> Path:
    """Write the canonical post-build profile receipt for the trusted registry."""
    target = directory / 'profile.json'
    if target.exists() or target.is_symlink():
        raise ValueError('Profile receipt already exists or is a symlink')
    target.write_bytes(_canonical_json(profile.model_dump(mode='json')))
    target.chmod(0o600)
    return target


def provision_profile(request: PackageProfileRequest, directory: Path, *,
                      base_image_reference: str, docker: str = 'docker',
                      resolved: ResolvedWheels | None = None,
                      runner=subprocess.run) -> ProvisionedPackageProfile:
    """Resolve, install offline, label and seal one immutable derived image.

    Run this only in owner-controlled provisioning infrastructure with network
    egress restricted to PyPI index and wheel hosts, a bounded resolver volume,
    and a bounded image store. Docker itself builds with networking disabled.
    """
    started = monotonic()
    deadline = started + request.resources.build_seconds
    _validate_immutable_reference(base_image_reference)
    if directory.exists() or directory.is_symlink():
        raise ValueError('Profile publication directory already exists')
    directory.parent.mkdir(parents=True, exist_ok=True)
    docker_executable = shutil.which(docker) if '/' not in docker else docker
    if docker_executable is None:
        raise RuntimeError('Trusted Docker CLI is required for image provisioning')
    architecture, base_image = _inspect_base_image(
        docker_executable, base_image_reference, runner=runner,
        timeout=_remaining_seconds(deadline))
    if resolved is None:
        wheelhouse = directory.parent / f'{directory.name}.wheelhouse'
        if wheelhouse.exists() or wheelhouse.is_symlink():
            raise ValueError('Provisioning wheelhouse path already exists')
        resolved = resolve_and_download(request, wheelhouse, architecture=architecture,
                                        runner=runner, deadline=deadline)
    else:
        _verify_resolved_artifacts(request, resolved)
    build_input = publish_build_input(request, resolved, directory,
                                      base_image=base_image,
                                      base_image_reference=base_image_reference)
    context = directory
    dockerfile = directory / 'Dockerfile'
    dockerfile.write_text(_derived_dockerfile(build_input), encoding='utf-8')
    _restrict_directory_tree(context)
    image_tag = f'rsi-profile:{request_digest(request)[:16]}-{uuid4().hex[:8]}'
    iidfile = directory / 'image.iid'
    command = [docker_executable, 'build', '--network=none', '--quiet',
               '--pull=false', '--resource=memory=1g', '--resource=cpu-quota=100000',
               '--iidfile', str(iidfile), '--tag', image_tag]
    for key, value in sorted(build_input.labels.items()):
        command.extend(('--label', f'{key}={value}'))
    command.extend(('-f', str(dockerfile), str(context)))
    with TemporaryDirectory(prefix='rsi-buildx-', dir=directory.parent) as buildx_root:
        Path(buildx_root).chmod(0o700)
        docker_environment = _trusted_environment((docker_executable,))
        docker_environment['BUILDX_CONFIG'] = buildx_root
        _run(runner, command, docker_environment, _remaining_seconds(deadline))
    image = iidfile.read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', image):
        raise RuntimeError('Docker builder did not return an immutable image ID')
    image_digest = image.removeprefix('sha256:')
    _verify_image_labels(docker_executable, image, build_input.labels, runner=runner,
                         timeout=_remaining_seconds(deadline))
    installed_bytes = _measure_overlay(docker_executable, image, runner=runner,
                                       timeout=_remaining_seconds(deadline))
    _remaining_seconds(deadline)
    if installed_bytes > request.resources.installed_bytes:
        raise ValueError('Installed packages exceed the authorized byte limit')
    profile = seal_profile(request, resolved, base_image=base_image,
                           image=image_digest, installed_bytes=installed_bytes,
                           build_seconds=int(monotonic() - started))
    write_profile_receipt(profile, directory)
    return profile


def _validate_immutable_reference(reference: str) -> None:
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9./_:-]*@sha256:[a-f0-9]{64}', reference):
        raise ValueError('Base image reference must be pinned by an OCI SHA-256 digest')


def _inspect_base_image(docker: str, reference: str, *, runner=subprocess.run,
                        timeout: int = 20) -> tuple[str, str]:
    result = runner([docker, 'image', 'inspect', '--format',
                     '{{.Os}}|{{.Architecture}}|{{.Id}}', reference],
                    check=False, capture_output=True, text=True, timeout=timeout,
                    env=_trusted_environment((docker,)))
    if result.returncode:
        raise RuntimeError('Pinned base image is not available in the trusted image store')
    values = result.stdout.strip().split('|')
    if len(values) != 3 or values[0] != 'linux':
        raise ValueError('Base image must be a Linux runtime image')
    architecture = {'amd64': 'x86_64', 'arm64': 'aarch64'}.get(values[1])
    if architecture is None:
        raise ValueError('Base image CPU architecture is not supported')
    image_id = values[2]
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', image_id):
        raise ValueError('Docker did not report an immutable base image identity')
    return architecture, image_id.removeprefix('sha256:')


def _derived_dockerfile(build_input: PackageBuildInput) -> str:
    labels = '\n'.join(f'LABEL {key}="{value}"' for key, value
                       in sorted(build_input.labels.items()))
    return (
        f'FROM {build_input.base_image_reference}\n'
        'USER root\n'
        'RUN --mount=type=bind,source=wheelhouse,target=/tmp/rsi-wheelhouse,ro '
        '--mount=type=bind,source=requirements.txt,target=/tmp/rsi-requirements.txt,ro '
        'uv pip install --offline --no-index --no-config --no-deps '
        '--require-hashes --target /opt/rsi-deps --find-links /tmp/rsi-wheelhouse '
        '--requirements /tmp/rsi-requirements.txt '
        '&& printf \'import sys; sys.path.insert(1, "/opt/rsi-deps")\\n\' '
        '> /opt/venv/lib/python3.11/site-packages/rsi-profile-deps.pth\n'
        f'{labels}\n'
        'USER 10001:10001\n'
    )


def _verify_image_labels(docker: str, image: str, expected: dict[str, str], *, runner,
                         timeout: int = 20) -> None:
    result = runner([docker, 'image', 'inspect', '--format', '{{json .Config.Labels}}', image],
                    check=False, capture_output=True, text=True, timeout=timeout,
                    env=_trusted_environment((docker,)))
    if result.returncode:
        raise RuntimeError('Cannot inspect derived image labels')
    labels = json.loads(result.stdout)
    if any(labels.get(key) != value for key, value in expected.items()):
        raise ValueError('Derived image labels do not match the provisioned request')


def _measure_overlay(docker: str, image: str, *, runner, timeout: int = 30) -> int:
    result = runner([docker, 'run', '--rm', '--network=none', '--read-only',
                     '--entrypoint', '/usr/bin/du', image, '-sb', '/opt/rsi-deps'],
                    check=False, capture_output=True, text=True, timeout=timeout,
                    env=_trusted_environment((docker,)))
    if result.returncode:
        raise RuntimeError('Cannot measure the installed dependency layer')
    match = re.match(r'^(\d+)\s+/opt/rsi-deps\s*$', result.stdout.strip())
    if match is None:
        raise ValueError('Dependency layer size output is invalid')
    return int(match.group(1))


def _canonical_json(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def _trusted_environment(executables: tuple[str, ...]) -> dict[str, str]:
    trusted_paths = [str(Path(executable).parent) for executable in executables]
    trusted_paths.extend(('/usr/local/bin', '/usr/bin', '/bin'))
    return {'PATH': ':'.join(dict.fromkeys(trusted_paths))}


def _restrict_directory_tree(root: Path) -> None:
    for path in (root, *root.rglob('*')):
        path.chmod(0o700 if path.is_dir() else 0o600)


def seal_profile(request: PackageProfileRequest, resolved: ResolvedWheels,
                 *, base_image: str, image: str, installed_bytes: int,
                 build_seconds: int) -> ProvisionedPackageProfile:
    """Bind the resolved environment and accounting to the candidate source."""
    resolve_profile(request)
    if installed_bytes > request.resources.installed_bytes:
        raise ValueError('Installed packages exceed the authorized byte limit')
    if build_seconds > request.resources.build_seconds:
        raise ValueError('Profile build exceeded the authorized time limit')
    wheel_bytes = sum(artifact.size_bytes for artifact in resolved.artifacts)
    if wheel_bytes > request.resources.wheel_bytes:
        raise ValueError('Wheelhouse exceeds the authorized byte limit')
    if sha256(resolved.lockfile).hexdigest() != resolved.lockfile_sha256:
        raise ValueError('Dependency lockfile changed after resolution')
    _verify_resolved_artifacts(request, resolved)
    return ProvisionedPackageProfile(
        candidate_commit=request.candidate_commit,
        candidate_tree=request.candidate_tree,
        request_sha256=request_digest(request),
        lockfile_sha256=resolved.lockfile_sha256,
        base_image=base_image,
        image=image,
        artifacts=resolved.artifacts,
        wheel_bytes=wheel_bytes,
        installed_bytes=installed_bytes,
        build_seconds=build_seconds,
        model_assets=request.model_assets,
        local_services=request.local_services,
    )


def resolve_and_download(request: PackageProfileRequest, wheelhouse: Path, *,
                         python_version: str = '3.11',
                         architecture: str = 'x86_64',
                         deadline: float | None = None,
                         runner=subprocess.run) -> ResolvedWheels:
    """Resolve exact top-level pins and download compatible wheels from PyPI.

    The caller must execute this function in a trusted provisioning process
    whose network policy permits only the configured PyPI endpoints. The
    returned wheelhouse can be passed to the network-disabled worker builder.
    """
    resolve_profile(request)
    try:
        uv_platform, pip_platforms = _PLATFORMS[architecture]
    except KeyError as error:
        raise ValueError('Unsupported Linux CPU architecture') from error
    wheelhouse.mkdir(parents=True, exist_ok=True, mode=0o700)
    wheelhouse.chmod(0o700)
    if any(wheelhouse.iterdir()):
        raise ValueError('Provisioning requires a fresh empty wheelhouse')
    deadline = deadline or (monotonic() + request.resources.build_seconds)
    with TemporaryDirectory(prefix='rsi-package-resolution-') as temporary:
        root = Path(temporary)
        requirements_in = root / 'requirements.in'
        requirements_lock = root / 'requirements.txt'
        selections = ''.join(f'{item.name}=={item.version}\n' for item in request.packages)
        requirements_in.write_text(selections, encoding='utf-8')
        uv = shutil.which('uv')
        pip = shutil.which('pip3')
        if uv is None or pip is None:
            raise RuntimeError('Trusted uv and pip executables are required')
        environment = {
            'PATH': ':'.join({str(Path(uv).parent), str(Path(pip).parent),
                              '/usr/local/bin', '/usr/bin', '/bin'}),
            'HOME': str(root),
            'UV_CONFIG_FILE': '/dev/null',
            'UV_DEFAULT_INDEX': PACKAGE_SOURCE,
            'UV_NO_CONFIG': '1',
            'UV_PYTHON_DOWNLOADS': 'never',
            'PIP_CONFIG_FILE': '/dev/null',
            'PIP_DISABLE_PIP_VERSION_CHECK': '1',
        }
        _run(runner, [
            uv, 'pip', 'compile', str(requirements_in), '--output-file',
            str(requirements_lock), '--generate-hashes',
            '--only-binary', ':all:',
            '--python-version', python_version, '--python-platform', uv_platform,
            '--default-index', PACKAGE_SOURCE,
        ], environment, _remaining_seconds(deadline))
        hashes = _parse_hash_lock(requirements_lock.read_bytes())
        lockfile = _canonical_hash_lock(hashes)
        requirements_lock.write_bytes(lockfile)
        _run(runner, [
            pip, 'download', '--disable-pip-version-check',
            '--no-input', '--no-deps', '--require-hashes', '--only-binary=:all:',
            *[argument for platform in pip_platforms for argument in ('--platform', platform)],
            '--implementation', 'cp',
            '--python-version', python_version.replace('.', ''), '--abi', 'cp311',
            '--index-url', PACKAGE_SOURCE, '--dest', str(wheelhouse),
            '--requirement', str(requirements_lock),
        ], environment, _remaining_seconds(deadline))
    artifacts = tuple(sorted(
        (_artifact(path, hashes) for path in wheelhouse.iterdir()),
        key=lambda artifact: (artifact.name, artifact.version, artifact.filename),
    ))
    if not artifacts:
        raise ValueError('Resolver produced no wheel artifacts')
    verify_wheelhouse(wheelhouse, artifacts, request.resources)
    return ResolvedWheels(lockfile, artifacts, wheelhouse)


def _run(runner, command: list[str], environment: dict[str, str], timeout: int) -> None:
    result = runner(command, check=False, capture_output=True, text=True,
                    timeout=timeout, env=environment)
    if result.returncode:
        detail = (result.stderr or '').strip()[:1000]
        raise RuntimeError(f'Trusted dependency operation failed: {command[0]}: {detail}')


def _remaining_seconds(deadline: float) -> int:
    remaining = int(deadline - monotonic())
    if remaining < 1:
        raise TimeoutError('Dependency resolution exceeded the authorized time limit')
    return remaining


def _parse_hash_lock(lockfile: bytes) -> dict[tuple[str, str], frozenset[str]]:
    hashes: dict[tuple[str, str], frozenset[str]] = {}
    pending = ''
    for line in lockfile.decode('utf-8').splitlines():
        stripped = line.split('#', 1)[0].strip().removesuffix('\\').strip()
        if not stripped:
            continue
        if stripped.startswith('--hash='):
            pending = f'{pending} {stripped}'.strip()
            continue
        if pending:
            _record_hash_entry(hashes, pending)
        pending = stripped
    if pending:
        _record_hash_entry(hashes, pending)
    if not hashes:
        raise ValueError('Resolver emitted an empty lockfile')
    return hashes


def _record_hash_entry(hashes: dict[tuple[str, str], frozenset[str]], pending: str) -> None:
    match = _LOCKED_REQUIREMENT.fullmatch(pending)
    if match is None:
        raise ValueError('Resolver emitted an unsupported or unhashed requirement line')
    name, version = match.group(1), match.group(2)
    values = frozenset(re.findall(r'--hash=sha256:([a-f0-9]{64})', match.group('hashes')))
    key = (_normalize(name), version)
    if key in hashes:
        raise ValueError('Resolver emitted duplicate package lock entries')
    hashes[key] = values


def _verify_resolved_artifacts(request: PackageProfileRequest,
                               resolved: ResolvedWheels) -> None:
    """Check that every requested pin and lock entry has exactly one wheel."""
    if sha256(resolved.lockfile).hexdigest() != resolved.lockfile_sha256:
        raise ValueError('Dependency lockfile changed after resolution')
    locked_hashes = _parse_hash_lock(resolved.lockfile)
    requested = {(_normalize(item.name), item.version) for item in request.packages}
    if not requested.issubset(locked_hashes):
        raise ValueError('Resolved lock does not contain every requested package pin')
    artifacts: dict[tuple[str, str], Artifact] = {}
    for artifact in resolved.artifacts:
        key = (_normalize(artifact.name), artifact.version)
        if key in artifacts:
            raise ValueError('Resolved profile contains duplicate package wheels')
        package_hashes = locked_hashes.get(key)
        if package_hashes is None or artifact.sha256 not in package_hashes:
            raise ValueError('Profile artifact is not committed by the dependency lock')
        artifacts[key] = artifact
    if set(artifacts) != set(locked_hashes):
        raise ValueError('Resolved profile does not include one wheel for every locked package')
    verify_wheelhouse(resolved.wheelhouse, resolved.artifacts, request.resources)


def _canonical_hash_lock(hashes: dict[tuple[str, str], frozenset[str]]) -> bytes:
    lines = []
    for (name, version), values in sorted(hashes.items()):
        hashes_for_package = ' '.join(f'--hash=sha256:{value}' for value in sorted(values))
        lines.append(f'{name}=={version} {hashes_for_package}')
    return ('\n'.join(lines) + '\n').encode()


def _artifact(path: Path, hashes: dict[tuple[str, str], frozenset[str]]) -> Artifact:
    if not path.is_file() or path.is_symlink() or path.suffix != '.whl':
        raise ValueError('Package resolver returned a non-wheel artifact')
    with ZipFile(path) as wheel:
        members = wheel.namelist()
        if any(PurePosixPath(member).is_absolute()
               or '..' in PurePosixPath(member).parts for member in members):
            raise ValueError('Wheel contains an unsafe archive path')
        metadata_paths = [name for name in members if name.endswith('.dist-info/METADATA')]
        if len(metadata_paths) != 1:
            raise ValueError('Wheel has invalid distribution metadata')
        metadata = wheel.read(metadata_paths[0]).decode('utf-8')
        executable_path_files = [name for name in members if name.endswith('.pth')]
        for path_file in executable_path_files:
            contents = wheel.read(path_file).decode('utf-8')
            if any(line.lstrip().startswith('import ') or line.lstrip().startswith('import\t')
                   for line in contents.splitlines()):
                raise ValueError('Wheel contains executable .pth startup code')
    name = _field(metadata, 'Name')
    version = _field(metadata, 'Version')
    key = (_normalize(name), version)
    digest = sha256(path.read_bytes()).hexdigest()
    if key not in hashes or digest not in hashes[key]:
        raise ValueError('Downloaded wheel is not present in the generated hash lock')
    return Artifact(name=name.lower().replace('_', '-').replace('.', '-'),
                    version=version, filename=path.name, sha256=digest,
                    size_bytes=path.stat().st_size, source=PACKAGE_SOURCE)


def _field(metadata: str, name: str) -> str:
    prefix = f'{name}: '
    matches = [line[len(prefix):].strip() for line in metadata.splitlines()
               if line.startswith(prefix)]
    if len(matches) != 1 or not matches[0]:
        raise ValueError(f'Wheel metadata must contain one {name} field')
    return matches[0]


def _normalize(name: str) -> str:
    return re.sub(r'[-_.]+', '-', name).lower()
