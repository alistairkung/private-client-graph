"""Owner-controlled admission of sealed Git objects into candidate execution."""
from pathlib import Path

from private_client_graph.research.artifacts import write_json_once

from .contracts import ImplementationRequest, ImplementationResult
from .execution import Admission
from .git_store import git
from .implementation import private_root
from .sandbox import resolve_image


def register_baseline(repository: Path, registry: Path, commit: str, tree: str, image: str) -> Admission:
    identity = resolve_image(image)[7:]
    admission = Admission(candidate=commit, parent=None, tree=tree, image=identity)
    _verify_git(repository, admission)
    write_json_once(private_root(registry) / f'{commit}.json', admission.model_dump(mode='json'))
    return admission


def register_implementation(repository: Path, registry: Path, receipts: Path, attempt: str) -> Admission:
    if len(attempt) != 32 or any(char not in '0123456789abcdef' for char in attempt):
        raise ValueError('Expected an implementation attempt identity')
    directory = private_root(receipts) / attempt
    result = ImplementationResult.model_validate_json((directory / 'result.json').read_bytes())
    request = ImplementationRequest.model_validate_json((directory / 'request.json').read_bytes())
    sealed = git(repository, 'rev-parse', f'refs/rsi/attempts/{attempt}').decode().strip()
    if (result.attempt != attempt or sealed != result.candidate or result.parent != request.parent
            or result.disposition != 'passed' or result.tests is None or result.tests.exit_code != 0):
        raise ValueError('Admission requires the matching seal and passing implementation receipt')
    parent = read_admission(repository, registry, result.parent)
    if parent.image != result.image:
        raise ValueError('Candidate must retain the parent execution image for a matched comparison')
    admission = Admission(candidate=sealed, parent=result.parent,
                          tree=git(repository, 'rev-parse', f'{sealed}^{{tree}}').decode().strip(),
                          image=result.image, implementation_attempt=attempt)
    _verify_git(repository, admission)
    write_json_once(private_root(registry) / f'{sealed}.json', admission.model_dump(mode='json'))
    return admission


def read_admission(repository: Path, registry: Path, commit: str) -> Admission:
    from pydantic import TypeAdapter
    from .contracts import Commit

    identity = TypeAdapter(Commit).validate_python(commit)
    admission = Admission.model_validate_json((private_root(registry) / f'{identity}.json').read_bytes())
    if admission.candidate != identity:
        raise ValueError('Registered identity differs from the requested commit')
    _verify_git(repository, admission)
    return admission


def _verify_git(repository: Path, admission: Admission) -> None:
    commit = admission.candidate
    parents = git(repository, 'rev-list', '--parents', '-n', '1', commit).decode().split()
    expected = [commit, admission.parent] if admission.parent else [commit]
    tree = git(repository, 'rev-parse', f'{commit}^{{tree}}').decode().strip()
    if parents != expected or admission.tree != tree:
        raise ValueError('Candidate tree or lineage differs from its admission')
