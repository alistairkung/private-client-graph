"""Trusted package resolver and wheel downloader for supported Linux CPU profiles."""

from dataclasses import dataclass
from hashlib import sha256
import json
from math import ceil
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

from .artifacts import normalize_package_name, verify_wheelhouse, wheel_sha256
from .contracts import (Artifact, PackageBuildInput, PackageProfileRequest,
                        ProvisionedPackageProfile, ResourceLimits)
from .policy import PACKAGE_SOURCE, request_digest, resolve_profile

_LABEL_PREFIX = 'org.private-client-graph.rsi.'
_RECIPE_LABEL = _LABEL_PREFIX + 'recipe-sha256'
_MAX_WHEEL_MEMBERS = 20_000
_MAX_METADATA_ENTRY_BYTES = 1024**2
_MAX_WHEEL_METADATA_BYTES = 4 * 1024**2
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


@dataclass(frozen=True)
class _ImageInfo:
    identity: str
    architecture: str
    layers: tuple[str, ...]
    labels: dict[str, str]
    size_bytes: int


def publish_build_input(request: PackageProfileRequest, resolved: ResolvedWheels,
                        directory: Path, *, base_image: str,
                        base_image_reference: str) -> PackageBuildInput:
    """Publish verified inputs and immutable OCI labels for the trusted builder."""
    resolve_profile(request)
    if not re.fullmatch(r'[a-f0-9]{64}', base_image):
        raise ValueError('Base image must be an immutable SHA-256 digest')
    _validate_immutable_reference(base_image_reference)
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
    labels = _recipe_labels(request, request_sha256, resolved.lockfile_sha256, base_image)
    dockerfile = _derived_dockerfile(base_image_reference, labels).encode()
    (directory / 'Dockerfile').write_bytes(dockerfile)
    document = {
        'candidate_commit': request.candidate_commit,
        'candidate_tree': request.candidate_tree,
        'request_sha256': request_sha256,
        'lockfile_sha256': resolved.lockfile_sha256,
        'base_image': base_image,
        'base_image_reference': base_image_reference,
        'dockerfile_sha256': sha256(dockerfile).hexdigest(),
        'artifacts': [artifact.model_dump(mode='json') for artifact in resolved.artifacts],
    }
    recipe = _canonical_json(document)
    manifest.write_bytes(recipe)
    _restrict_directory_tree(directory)
    labels[_RECIPE_LABEL] = sha256(recipe).hexdigest()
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
    resolve_profile(request)
    _validate_immutable_reference(base_image_reference)
    if directory.exists() or directory.is_symlink():
        raise ValueError('Profile publication directory already exists')
    directory.parent.mkdir(parents=True, exist_ok=True)
    docker_executable = _docker_path(docker)
    base = _inspect_image(
        docker_executable, base_image_reference, runner=runner,
        timeout=_remaining_seconds(deadline))
    if resolved is None:
        wheelhouse = directory.parent / f'{directory.name}.wheelhouse'
        if wheelhouse.exists() or wheelhouse.is_symlink():
            raise ValueError('Provisioning wheelhouse path already exists')
        resolved = resolve_and_download(request, wheelhouse, architecture=base.architecture,
                                        runner=runner, deadline=deadline)
    build_input = publish_build_input(request, resolved, directory,
                                      base_image=base.identity,
                                      base_image_reference=base_image_reference)
    image = _build_image(docker_executable, directory, build_input, deadline, runner=runner)
    derived = _inspect_image(docker_executable, image, runner=runner,
                             timeout=_remaining_seconds(deadline))
    _verify_derived_image(base, derived, image, build_input.labels)
    installed_bytes = _measure_overlay(docker_executable, image, runner=runner,
                                       timeout=_remaining_seconds(deadline))
    published = ResolvedWheels(Path(build_input.lockfile).read_bytes(), resolved.artifacts,
                               Path(build_input.wheelhouse))
    if published.lockfile_sha256 != build_input.lockfile_sha256:
        raise ValueError('Published dependency lock changed during the build')
    profile = seal_profile(request, published, base_image=base.identity, image=derived.identity,
                           installed_bytes=installed_bytes, build_seconds=0,
                           recipe_sha256=build_input.labels[_RECIPE_LABEL],
                           image_bytes=derived.size_bytes)
    # Include verification of the retained wheel bytes in the measured build time.
    elapsed = ceil(request.resources.build_seconds - _remaining_seconds(deadline))
    profile = profile.model_copy(update={'build_seconds': elapsed})
    write_profile_receipt(profile, directory)
    return profile


def _build_image(docker: str, directory: Path, build_input: PackageBuildInput,
                 deadline: float, *, runner) -> str:
    dockerfile = directory / 'Dockerfile'
    image_tag = f'rsi-profile:{build_input.request_sha256[:16]}-{uuid4().hex[:8]}'
    iidfile = directory / 'image.iid'
    command = [docker, 'build', '--network=none', '--quiet',
               '--pull=false', '--resource=memory=1g', '--resource=cpu-quota=100000',
               '--iidfile', str(iidfile), '--tag', image_tag]
    for key, value in sorted(build_input.labels.items()):
        command.extend(('--label', f'{key}={value}'))
    command.extend(('-f', str(dockerfile), str(directory)))
    with TemporaryDirectory(prefix='rsi-buildx-', dir=directory.parent) as buildx_root:
        Path(buildx_root).chmod(0o700)
        docker_environment = _trusted_environment((docker,))
        docker_environment['BUILDX_CONFIG'] = buildx_root
        _run(runner, command, docker_environment, _remaining_seconds(deadline))
    image = iidfile.read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', image):
        raise RuntimeError('Docker builder did not return an immutable image ID')
    iidfile.chmod(0o600)
    return image


def _validate_immutable_reference(reference: object) -> str:
    if not isinstance(reference, str) or not re.fullmatch(
            r'[A-Za-z0-9][A-Za-z0-9./_:-]*@sha256:[a-f0-9]{64}', reference):
        raise ValueError('Base image reference must be pinned by an OCI SHA-256 digest')
    return reference


def _docker_path(docker: str) -> str:
    executable = shutil.which(docker) if '/' not in docker else docker
    if executable is None:
        raise RuntimeError('Trusted Docker CLI is required for image provisioning')
    return str(Path(executable).absolute())


def _inspect_image(docker: str, reference: str, *, runner=subprocess.run,
                   timeout: float = 10) -> _ImageInfo:
    docker = _docker_path(docker)
    result = runner([docker, 'image', 'inspect', '--format', '{{json .}}', reference],
                    check=False, capture_output=True, text=True, timeout=timeout,
                    env=_trusted_environment((docker,)))
    if result.returncode:
        raise RuntimeError('Pinned image is not available in the trusted image store')
    values = json.loads(result.stdout)
    if values.get('Os') != 'linux':
        raise ValueError('Package profiles require a Linux runtime image')
    architecture = {'amd64': 'x86_64', 'arm64': 'aarch64'}.get(values.get('Architecture'))
    if architecture is None:
        raise ValueError('Base image CPU architecture is not supported')
    image_id = values.get('Id', '')
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', image_id):
        raise ValueError('Docker did not report an immutable image identity')
    layers = tuple(values['RootFS']['Layers'] or ())
    size_bytes = values.get('Size')
    if type(size_bytes) is not int or size_bytes <= 0:
        raise ValueError('Docker did not report an image size')
    return _ImageInfo(image_id.removeprefix('sha256:'), architecture, layers,
                      values['Config']['Labels'] or {}, size_bytes)


def _recipe_labels(request: PackageProfileRequest, request_sha256: str,
                   lockfile_sha256: str, base_image: str) -> dict[str, str]:
    return {_LABEL_PREFIX + key: value for key, value in {
        'request-sha256': request_sha256,
        'lock-sha256': lockfile_sha256,
        'base-image': base_image,
        'candidate-commit': request.candidate_commit,
        'candidate-tree': request.candidate_tree,
    }.items()}


def _derived_dockerfile(base_image_reference: str, labels: dict[str, str]) -> str:
    label_lines = '\n'.join(f'LABEL {key}="{value}"' for key, value in sorted(labels.items()))
    return (
        f'FROM {base_image_reference}\n'
        'USER root\n'
        'RUN --mount=type=bind,source=wheelhouse,target=/tmp/rsi-wheelhouse,ro '
        '--mount=type=bind,source=requirements.txt,target=/tmp/rsi-requirements.txt,ro '
        'uv pip install --offline --no-index --no-config --no-deps '
        '--require-hashes --target /opt/rsi-deps --find-links /tmp/rsi-wheelhouse '
        '--requirements /tmp/rsi-requirements.txt '
        '&& printf \'import sys; sys.path.insert(1, "/opt/rsi-deps")\\n\' '
        '> /opt/venv/lib/python3.11/site-packages/rsi-profile-deps.pth\n'
        f'{label_lines}\n'
        'USER 10001:10001\n'
    )


def _verify_derived_image(base: _ImageInfo, derived: _ImageInfo, image: str,
                          labels: dict[str, str]) -> None:
    if (f'sha256:{derived.identity}' != image or derived.architecture != base.architecture
            or not base.layers or derived.layers[:-1] != base.layers
            or derived.labels.get(_RECIPE_LABEL) != labels.get(_RECIPE_LABEL)
            or any(derived.labels.get(key) != value for key, value in labels.items())):
        raise ValueError('The immutable OCI image does not match the owner package publication')


def _measure_overlay(docker: str, image: str, *, runner, timeout: float = 30) -> int:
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
                 build_seconds: int, recipe_sha256: str | None = None,
                 image_bytes: int | None = None) -> ProvisionedPackageProfile:
    """Bind the resolved environment and accounting to the candidate source."""
    resolve_profile(request)
    if installed_bytes > request.resources.installed_bytes:
        raise ValueError('Installed packages exceed the authorized byte limit')
    if build_seconds > request.resources.build_seconds:
        raise ValueError('Profile build exceeded the authorized time limit')
    wheel_bytes = _verify_resolved_artifacts(request, resolved)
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
        recipe_sha256=recipe_sha256,
        image_bytes=image_bytes,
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
    wheels = _downloaded_wheels(wheelhouse, request.resources)
    expected_hashes = {digest for allowed in hashes.values() for digest in allowed}
    artifacts = tuple(sorted(
        (_artifact(path, hashes, expected_hashes) for path in wheels),
        key=lambda artifact: (artifact.name, artifact.version, artifact.filename),
    ))
    if not artifacts:
        raise ValueError('Resolver produced no wheel artifacts')
    verify_wheelhouse(wheelhouse, artifacts, request.resources)
    return ResolvedWheels(lockfile, artifacts, wheelhouse)


def _run(runner, command: list[str], environment: dict[str, str], timeout: float) -> None:
    result = runner(command, check=False, capture_output=True, text=True,
                    timeout=timeout, env=environment)
    if result.returncode:
        detail = (result.stderr or '').strip()[:1000]
        raise RuntimeError(f'Trusted dependency operation failed: {command[0]}: {detail}')


def _remaining_seconds(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError('Package provisioning exceeded the authorized time limit')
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
    key = (normalize_package_name(name), version)
    if key in hashes:
        raise ValueError('Resolver emitted duplicate package lock entries')
    hashes[key] = values


def _verify_resolved_artifacts(request: PackageProfileRequest,
                               resolved: ResolvedWheels) -> int:
    """Check that every requested pin and lock entry has exactly one wheel."""
    if sha256(resolved.lockfile).hexdigest() != resolved.lockfile_sha256:
        raise ValueError('Dependency lockfile changed after resolution')
    locked_hashes = _parse_hash_lock(resolved.lockfile)
    requested = {(normalize_package_name(item.name), item.version) for item in request.packages}
    if not requested.issubset(locked_hashes):
        raise ValueError('Resolved lock does not contain every requested package pin')
    artifacts: dict[tuple[str, str], Artifact] = {}
    for artifact in resolved.artifacts:
        key = (normalize_package_name(artifact.name), artifact.version)
        if key in artifacts:
            raise ValueError('Resolved profile contains duplicate package wheels')
        package_hashes = locked_hashes.get(key)
        if package_hashes is None or artifact.sha256 not in package_hashes:
            raise ValueError('Profile artifact is not committed by the dependency lock')
        artifacts[key] = artifact
    if set(artifacts) != set(locked_hashes):
        raise ValueError('Resolved profile does not include one wheel for every locked package')
    wheel_bytes = verify_wheelhouse(resolved.wheelhouse, resolved.artifacts, request.resources)
    for key, artifact in artifacts.items():
        name, version = _wheel_package(resolved.wheelhouse / artifact.filename)
        if (normalize_package_name(name), version) != key:
            raise ValueError('Wheel distribution metadata differs from the selected package')
    return wheel_bytes


def _canonical_hash_lock(hashes: dict[tuple[str, str], frozenset[str]]) -> bytes:
    lines = []
    for (name, version), values in sorted(hashes.items()):
        hashes_for_package = ' '.join(f'--hash=sha256:{value}' for value in sorted(values))
        lines.append(f'{name}=={version} {hashes_for_package}')
    return ('\n'.join(lines) + '\n').encode()


def _downloaded_wheels(wheelhouse: Path, limits: ResourceLimits) -> tuple[Path, ...]:
    wheels = tuple(wheelhouse.iterdir())
    if len(wheels) > limits.package_count:
        raise ValueError('Resolved package count exceeds the authorized profile limit')
    if any(not path.is_file() or path.is_symlink() or path.suffix != '.whl' for path in wheels):
        raise ValueError('Package resolver returned a non-wheel artifact')
    if sum(path.stat().st_size for path in wheels) > limits.wheel_bytes:
        raise ValueError('Wheelhouse exceeds the authorized byte limit')
    return wheels


def _artifact(path: Path, hashes: dict[tuple[str, str], frozenset[str]],
              expected_hashes: set[str]) -> Artifact:
    digest = wheel_sha256(path)
    if digest not in expected_hashes:
        raise ValueError('Downloaded wheel is not present in the generated hash lock')
    name, version = _wheel_package(path)
    key = (normalize_package_name(name), version)
    if digest not in hashes.get(key, ()):
        raise ValueError('Downloaded wheel is not present in the generated hash lock')
    return Artifact(name=key[0], version=version, filename=path.name, sha256=digest,
                    size_bytes=path.stat().st_size, source=PACKAGE_SOURCE)


def _wheel_package(path: Path) -> tuple[str, str]:
    with ZipFile(path) as wheel:
        members = wheel.infolist()
        if len(members) > _MAX_WHEEL_MEMBERS:
            raise ValueError('Wheel exceeds the archive member limit')
        if any(PurePosixPath(member.filename).is_absolute()
               or '..' in PurePosixPath(member.filename).parts for member in members):
            raise ValueError('Wheel contains an unsafe archive path')
        metadata = [member for member in members if member.filename.endswith('.dist-info/METADATA')]
        if len(metadata) != 1:
            raise ValueError('Wheel has invalid distribution metadata')
        path_files = [member for member in members if member.filename.endswith('.pth')]
        inspected = [*metadata, *path_files]
        if (any(member.file_size > _MAX_METADATA_ENTRY_BYTES for member in inspected)
                or sum(member.file_size for member in inspected) > _MAX_WHEEL_METADATA_BYTES):
            raise ValueError('Wheel metadata exceeds the inspection byte limit')
        distribution = _read_wheel_text(wheel, metadata[0])
        for path_file in path_files:
            contents = _read_wheel_text(wheel, path_file)
            if any(line.lstrip().startswith('import ') or line.lstrip().startswith('import\t')
                   for line in contents.splitlines()):
                raise ValueError('Wheel contains executable .pth startup code')
    return _field(distribution, 'Name'), _field(distribution, 'Version')


def _read_wheel_text(wheel: ZipFile, member: ZipInfo) -> str:
    with wheel.open(member) as entry:
        return entry.read(member.file_size + 1).decode('utf-8')


def _field(metadata: str, name: str) -> str:
    prefix = f'{name}: '
    matches = [line[len(prefix):].strip() for line in metadata.splitlines()
               if line.startswith(prefix)]
    if len(matches) != 1 or not matches[0]:
        raise ValueError(f'Wheel metadata must contain one {name} field')
    return matches[0]
