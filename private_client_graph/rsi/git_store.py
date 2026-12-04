"""Read candidate ancestry and seal bytes without trusting the worker's Git metadata."""
import os
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from .contracts import Change, ChangeStatus


def git(repository: Path, *args: str, data: bytes | None = None,
        index: Path | None = None) -> bytes:
    env = {'PATH': os.defpath + ':/opt/homebrew/bin', 'HOME': '/nonexistent',
           'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
           'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_AUTHOR_NAME': 'PCG RSI',
           'GIT_COMMITTER_NAME': 'PCG RSI', 'GIT_AUTHOR_EMAIL': 'rsi@invalid',
           'GIT_COMMITTER_EMAIL': 'rsi@invalid'}
    if index is not None:
        env['GIT_INDEX_FILE'] = str(index)
    return subprocess.run(['git', '-C', str(repository), '-c', 'core.hooksPath=/dev/null',
                           '-c', 'protocol.file.allow=always', *args],
                          input=data, capture_output=True, check=True, env=env).stdout


def stage(repository: Path, commit: str, destination: Path) -> None:
    if git(repository, 'rev-parse', '--verify', f'{commit}^{{commit}}').decode().strip() != commit:
        raise ValueError('Expected an exact candidate commit')
    destination.mkdir(mode=0o755)
    git(destination, 'init', '--quiet')
    git(destination, 'fetch', '--quiet', '--no-tags', '--no-write-fetch-head', str(repository), commit)
    git(destination, 'checkout', '--quiet', '--detach', commit)
    # The worker receives the selected commit and its ancestors without remotes or credentials.
    for path in (destination / '.git' / 'hooks').glob('*.sample'):
        path.unlink()


def snapshot(archive_path: Path) -> tuple[dict[str, tuple[str, bytes]], tuple[str, ...]]:
    files = {}
    unsafe = set()
    with tarfile.open(archive_path) as archive:
        for entry in archive:
            relative = PurePosixPath(entry.name)
            if relative.is_absolute() or '..' in relative.parts:
                unsafe.add(entry.name)
                continue
            if not relative.parts or relative.parts[0] in ('.git', '.pytest_cache', '.ruff_cache'):
                continue
            name = relative.as_posix()
            if entry.isdir():
                continue
            if (not entry.isfile() or name in files
                    or any(part.casefold() == '.git' for part in relative.parts)):
                unsafe.add(name)
                continue
            stream = archive.extractfile(entry)
            assert stream is not None
            mode = '100755' if entry.mode & 0o111 else '100644'
            files[name] = mode, stream.read()
    return files, tuple(sorted(unsafe))


def seal(repository: Path, parent: str, attempt: str, files: dict[str, tuple[str, bytes]] | None
         ) -> tuple[str, tuple[Change, ...]]:
    with TemporaryDirectory(prefix='rsi-index-') as directory:
        index = Path(directory) / 'index'
        git(repository, 'read-tree', parent, index=index)
        if files is not None:
            git(repository, 'read-tree', '--empty', index=index)
            rows = []
            for name, (mode, data) in sorted(files.items()):
                blob = git(repository, 'hash-object', '-w', '--stdin', data=data).strip()
                rows.append(mode.encode() + b' ' + blob + b'\t' + name.encode() + b'\0')
            git(repository, 'update-index', '-z', '--index-info', data=b''.join(rows), index=index)
        tree = git(repository, 'write-tree', index=index).decode().strip()
    commit = git(repository, 'commit-tree', tree, '-p', parent, '-m',
                 f'RSI implementation attempt {attempt}').decode().strip()
    git(repository, 'update-ref', f'refs/rsi/attempts/{attempt}', commit, '0' * 40)
    return commit, _changes(repository, parent, commit)


def _changes(repository: Path, parent: str, commit: str) -> tuple[Change, ...]:
    fields = git(repository, 'diff-tree', '--name-status', '-z', '-r', '--no-renames',
                 parent, commit).decode().split('\0')
    status: dict[str, ChangeStatus] = {'A': 'added', 'M': 'modified', 'D': 'deleted', 'T': 'modified'}
    return tuple(Change(path=name, status=status[code])
                 for code, name in zip(fields[:-1:2], fields[1:-1:2], strict=True))
