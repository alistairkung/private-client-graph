"""Deterministic scope checks on the actual sealed Git changes."""
import ast
from pathlib import Path
import re

from .contracts import Change, Commit, ImplementationRequest
from .git_store import git

ENTRY = 'private_client_graph/candidate.py'
SOURCED_PROMPT = 'private_client_graph/extraction/semantic.py'
_TEST_MODULE = re.compile(r'^tests/(?:development/)?test_[a-z0-9_]+\.py$')
_TRANSPORT_FUNCTIONS = ('main', '_complete', '_write')
_APPLICATION_ROOTS = ('private_client_graph/', 'tests/', 'web/')
_APPLICATION_TEST_FILES = ('tests/test_candidate.py', 'tests/test_extraction.py')
_DEVELOPMENT_TEST_MODULE = re.compile(r'^tests/development/test_[a-z0-9_]+\.py$')
APPLICATION_TEST_GUIDANCE = (
    'You may add, revise or remove application tests in tests/test_candidate.py, tests/test_extraction.py '
    'or tests/development/test_*.py when the change supports the committed intervention. Explain why the '
    'test changes are needed. Respect any explicit restriction on test edits in the commitment. Independent '
    'acceptance, benchmark tests, fixtures and domain-contract tests are protected.'
)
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
    if request.edit_scope == 'sourced_prompt_append':
        if len(changes) != 1 or changes[0].path != SOURCED_PROMPT or changes[0].status != 'modified':
            return ['Confirmed intervention may only modify the sourced extraction prompt file']
        if not _only_sourced_prompt_append(repository, request.parent, candidate):
            return ['Confirmed intervention must append to the sourced prompt while preserving existing instructions and code']
        return []
    if request.allowed_paths:
        return [f'Outside permitted scope: {change.path}' for change in changes
                if change.path not in request.allowed_paths]
    return [f'Outside permitted application scope: {change.path}' for change in changes
            if not application_edit_path(request, change.path)]


def application_path(path: str) -> bool:
    return (path.startswith(_APPLICATION_ROOTS) and not path.startswith(_PROTECTED_ROOTS)
            and path not in _PROTECTED_FILES)


def development_test_path(path: str) -> bool:
    return path in _APPLICATION_TEST_FILES or _DEVELOPMENT_TEST_MODULE.fullmatch(path) is not None


def application_edit_path(request: ImplementationRequest, path: str) -> bool:
    return application_path(path) and (
        not request.application_test_edits or not path.startswith('tests/') or development_test_path(path)
    )


def retry_edit_path(path: str) -> bool:
    return path == ENTRY or _TEST_MODULE.fullmatch(path) is not None


def native_edit_permissions(request: ImplementationRequest) -> dict[str, str]:
    allowed: tuple[str, ...]
    if request.edit_scope == 'sourced_prompt_append':
        allowed = (SOURCED_PROMPT,)
    elif request.edit_scope == 'retry_pilot':
        allowed = (ENTRY, 'tests/test_*.py', 'tests/development/test_*.py')
    elif request.application_test_edits:
        allowed = ('private_client_graph/*', 'web/*', *_APPLICATION_TEST_FILES, 'tests/development/test_*.py')
    else:
        allowed = request.allowed_paths or tuple(root + '*' for root in _APPLICATION_ROOTS)
    protected = (*_PROTECTED_FILES, *(root + '*' for root in _PROTECTED_ROOTS))
    if request.application_test_edits:
        protected += ('tests/development/*/*',)
    return {'*': 'deny', **dict.fromkeys(allowed, 'allow'), **dict.fromkeys(protected, 'deny')}


def _retry_pilot_problems(repository: Path, parent: Commit, candidate: Commit,
                          changes: tuple[Change, ...]) -> list[str]:
    problems = [f'Outside permitted scope: {change.path}' for change in changes
                if not retry_edit_path(change.path) or (change.path != ENTRY and change.status == 'deleted')]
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


def _only_sourced_prompt_append(repository: Path, parent: Commit, candidate: Commit) -> bool:
    try:
        before = ast.parse(git(repository, 'show', f'{parent}:{SOURCED_PROMPT}'))
        after = ast.parse(git(repository, 'show', f'{candidate}:{SOURCED_PROMPT}'))
        original = _prompt_suffix(before)
        revised = _prompt_suffix(after)
    except (SyntaxError, ValueError):
        return False
    old_text, new_text = original.value, revised.value
    if not isinstance(old_text, str) or not isinstance(new_text, str):
        return False
    original.value = revised.value = ''
    return (new_text.startswith(old_text) and bool(new_text[len(old_text):].strip())
            and ast.dump(before) == ast.dump(after))


def _prompt_suffix(tree: ast.Module) -> ast.Constant:
    prompts = [statement.value for statement in tree.body if isinstance(statement, ast.Assign)
               and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name)
               and statement.targets[0].id == 'SOURCED_EXTRACTION_PROMPT']
    if (len(prompts) != 1 or not isinstance(prompts[0], ast.JoinedStr) or not prompts[0].values
            or not isinstance(prompts[0].values[-1], ast.Constant)):
        raise ValueError('Expected a single sourced prompt with a literal final section')
    return prompts[0].values[-1]
