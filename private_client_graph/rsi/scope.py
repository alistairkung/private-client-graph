"""Deterministic scope checks on the actual sealed Git changes."""
import ast
from pathlib import Path
import re

from .contracts import Change, Commit, ImplementationRequest
from .git_store import git

ENTRY = 'private_client_graph/candidate.py'
_TEST_MODULE = re.compile(r'^tests/(?:development/)?test_[a-z0-9_]+\.py$')
_TRANSPORT_FUNCTIONS = ('main', '_complete', '_write')
_APPLICATION_ROOTS = ('private_client_graph/', 'tests/', 'web/')
_PROTECTED_ROOTS = tuple(f'private_client_graph/{name}/' for name in
                         ('models', 'persistence', 'published', 'research', 'rsi', 'workbench'))
_PROTECTED_FILES = tuple(f'private_client_graph/{name}.py' for name in
                         ('canonical_state', 'evaluate', 'evaluation', 'graph', 'resolution')) + (
    'private_client_graph/api/auth.py',
    'private_client_graph/api/proposal_upload.py',
    'private_client_graph/api/workspace_pilot.py',
)


def scope_problems(repository: Path, request: ImplementationRequest, candidate: Commit,
                   changes: tuple[Change, ...]) -> list[str]:
    if request.edit_scope == 'retry_pilot':
        return _retry_pilot_problems(repository, request.parent, candidate, changes)
    if request.allowed_paths:
        return [f'Outside permitted scope: {change.path}' for change in changes
                if change.path not in request.allowed_paths]
    return [f'Outside permitted application scope: {change.path}' for change in changes
            if not application_path(change.path)]


def application_path(path: str) -> bool:
    return (path.startswith(_APPLICATION_ROOTS) and not path.startswith(_PROTECTED_ROOTS)
            and path not in _PROTECTED_FILES)


def _retry_pilot_problems(repository: Path, parent: Commit, candidate: Commit,
                          changes: tuple[Change, ...]) -> list[str]:
    problems = [f'Outside permitted scope: {change.path}' for change in changes
                if change.path != ENTRY and not (_TEST_MODULE.fullmatch(change.path) and change.status != 'deleted')]
    entries = [change for change in changes if change.path == ENTRY]
    if not entries or entries[0].status != 'modified':
        problems.append('Admission requires a change to the intervention entry point')
    elif not _interface_matches(repository, parent, candidate):
        problems.append('The sealed candidate changed its protected analyze or transport interface')
    return problems


def _interface_matches(repository: Path, parent: Commit, candidate: Commit) -> bool:
    try:
        before = git(repository, 'show', f'{parent}:{ENTRY}')
        after = git(repository, 'show', f'{candidate}:{ENTRY}')
        before_shape, before_body = _interface(before)
        after_shape, after_body = _interface(after)
        return before_shape == after_shape and before_body != after_body
    except (SyntaxError, ValueError):
        return False


def _interface(source: bytes) -> tuple[str, tuple[str, ...]]:
    tree = ast.parse(source)
    names = ('analyze', *_TRANSPORT_FUNCTIONS)
    definitions = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and node.name in names]
    if len(definitions) != len(names) or {node.name for node in definitions} != set(names):
        raise ValueError('Each protected function must be defined exactly once')
    if any(not isinstance(node, ast.FunctionDef) for node in definitions):
        raise ValueError('The protected functions are synchronous')
    analyze = next(node for node in definitions if node.name == 'analyze')
    body = tuple(ast.dump(statement) for statement in analyze.body)
    analyze.body = []
    return ast.dump(tree), body
