"""File tools over the RSI worker, with a check at the point of filesystem access."""

from base64 import b64encode
from dataclasses import replace
from pathlib import PurePosixPath
from threading import RLock
from time import monotonic
from typing import TypeVar, cast

from deepagents.backends.protocol import (
    BackendProtocol, EditResult, ExecuteResponse, FileDownloadResponse, FileUploadResponse,
    FileInfo, GlobResult, GrepMatch, GrepResult, LsResult, ReadResult, WriteResult,
)
from deepagents.backends.sandbox import BaseSandbox

from .contracts import ImplementationRequest
from .sandbox import Sandbox
from .scope import SOURCED_PROMPT, application_edit_path, development_test_path, retry_edit_path

_ROOT = PurePosixPath('/work/repo')
_LIMIT = 24_000
_Entry = TypeVar('_Entry', FileInfo, GrepMatch)
_CHECK_TREE = '''
import os, stat, sys
for directory, dirs, files in os.walk('/work/repo'):
    if directory == '/work/repo' and '.git' in dirs:
        dirs.remove('.git')
    for name in dirs + files:
        info = os.lstat(os.path.join(directory, name))
        if not (stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
            sys.exit(1)
'''
_CREATE = '''
import base64, pathlib, sys
target = pathlib.Path(sys.argv[1])
target.parent.mkdir(parents=True, exist_ok=True)
with target.open('xb') as stream:
    stream.write(base64.b64decode(sys.argv[2], validate=True))
'''
_REMOVE_TEST = '''
import pathlib, sys
target = pathlib.Path(sys.argv[1])
if target.is_symlink() or not target.is_file():
    sys.exit(1)
target.unlink()
'''


class _DockerCommands(BaseSandbox):
    """Only SDK-generated filesystem commands reach this sandbox backend."""

    def __init__(self, sandbox: Sandbox, deadline: float):
        self.sandbox = sandbox
        self.deadline = deadline

    @property
    def id(self) -> str:
        return self.sandbox.identity

    def execute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        cutoff = self.deadline if timeout is None else min(self.deadline, monotonic() + timeout)
        result = self.sandbox.run('sh', '-c', command, deadline=cutoff)
        return ExecuteResponse(output=result.output, exit_code=result.exit_code,
                               truncated=result.timed_out or result.output_limited)

    def upload_files(self, files: list[tuple[str, bytes]]) -> list[FileUploadResponse]:
        return [FileUploadResponse(path=path, error='permission_denied') for path, _ in files]

    def download_files(self, paths: list[str]) -> list[FileDownloadResponse]:
        return [FileDownloadResponse(path=path, error='permission_denied') for path in paths]


class SdkWorkspace(BackendProtocol):
    """Expose files and scoped development-test removal without model shell access."""

    def __init__(self, sandbox: Sandbox, request: ImplementationRequest, deadline: float):
        self._sandbox = sandbox
        self._request = request
        self._deadline = deadline
        self._commands = _DockerCommands(sandbox, deadline)
        self.lock = RLock()
        if sandbox.run('python', '-I', '-c', _CHECK_TREE, deadline=deadline).exit_code != 0:
            raise ValueError('SDK coding requires a workspace containing regular files and directories')

    def ls(self, path: str) -> LsResult:
        target = _path(path)
        if target is None:
            return LsResult(error='List a visible directory under /workspace.')
        result = self._commands.ls(str(target))
        return replace(result, entries=[entry for row in result.entries or () if (entry := _visible(row))])

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        target = _path(file_path)
        if target is None or target == _ROOT:
            return ReadResult(error='Read a visible file under /workspace, or list the directory first.')
        return self._commands.read(str(target), offset=offset, limit=min(limit, 240))

    def grep(self, pattern: str, path: str | None = None, glob: str | None = None, *,
             max_count: int | None = None) -> GrepResult:
        target = _path(path or '/')
        if target is None or (glob and not _search_pattern(glob)):
            return GrepResult(error='Search under /workspace using a relative file pattern.')
        result = self._commands.grep(pattern, str(target), glob, max_count=min(max_count or 80, 80))
        return replace(result, matches=[match for row in result.matches or () if (match := _visible(row))])

    def glob(self, pattern: str, path: str | None = None) -> GlobResult:
        target = _path(path or '/')
        if target is None or not _search_pattern(pattern):
            return GlobResult(error='Search under /workspace using a relative file pattern.')
        result = self._commands.glob(pattern, str(target))
        matches = [match for row in result.matches or () if (match := _visible(row))]
        return replace(result, matches=matches[:80], truncated=result.truncated or len(matches) > 80)

    def edit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        with self.lock:
            target = self._write_target(file_path)
            if target is None:
                return EditResult(error='Edit an application file within the frozen modification scope.')
            if len(old_string.encode()) + len(new_string.encode()) > _LIMIT:
                return EditResult(error='Edit a smaller section of the file.')
            result = self._commands.edit(str(target), old_string, new_string, replace_all)
            return replace(result, path=file_path if result.path else None)

    def write(self, file_path: str, content: str) -> WriteResult:
        with self.lock:
            target = self._write_target(file_path)
            if target is None or self._request.edit_scope == 'sourced_prompt_append':
                return WriteResult(error='Create a new file within the frozen modification scope, or edit an existing file.')
            data = content.encode()
            if len(data) > _LIMIT:
                return WriteResult(error='Create a smaller file and extend it with focused edits.')
            outcome = self._sandbox.run('python', '-I', '-c', _CREATE, str(target), b64encode(data).decode(),
                                        deadline=self._deadline)
            if outcome.exit_code != 0:
                return WriteResult(error='The file could not be created. Use edit_file for existing files.')
            return WriteResult(path=file_path)

    def remove_development_test(self, file_path: str) -> str:
        with self.lock:
            target = self._write_target(file_path)
            if (not self._request.application_test_edits or target is None
                    or not development_test_path(target.relative_to(_ROOT).as_posix())):
                return 'Only authorized application development tests can be removed.'
            outcome = self._sandbox.run('python', '-I', '-c', _REMOVE_TEST, str(target), deadline=self._deadline)
            if outcome.exit_code != 0:
                return 'The development test is not an existing regular file.'
            return f'Removed the development test {file_path}.'

    def _write_target(self, path: str) -> PurePosixPath | None:
        if self._request.investigation:
            return None
        target = _path(path)
        if target is None or target == _ROOT:
            return None
        relative = target.relative_to(_ROOT).as_posix()
        if not application_edit_path(self._request, relative):
            return None
        if self._request.edit_scope == 'sourced_prompt_append':
            return target if relative == SOURCED_PROMPT else None
        if self._request.edit_scope == 'retry_pilot':
            return target if retry_edit_path(relative) else None
        if self._request.allowed_paths and relative not in self._request.allowed_paths:
            return None
        return target


def _path(path: str) -> PurePosixPath | None:
    parts = PurePosixPath(path).parts
    if ('\\' in path or any(ord(char) < 32 for char in path)
            or any(part.startswith('.') for part in parts)
            or (parts and parts[0] == '//')):
        return None
    return _ROOT.joinpath(*[part for part in parts if part != '/'])


def _search_pattern(pattern: str) -> bool:
    path = PurePosixPath(pattern)
    return not path.is_absolute() and not any(part.startswith('.') for part in path.parts)


def _visible(row: _Entry) -> _Entry | None:
    absolute = PurePosixPath(row['path'])
    if not absolute.is_relative_to(_ROOT):
        return None
    relative = '/' + absolute.relative_to(_ROOT).as_posix()
    if _path(relative) is None:
        return None
    return cast(_Entry, {**row, 'path': relative})
