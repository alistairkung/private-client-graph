"""Owner-controlled admission of sealed Git objects into candidate execution."""
from pathlib import Path
from time import monotonic

from private_client_graph.research.artifacts import write_json_once
from private_client_graph.research.retained_inputs import value_digest

from .contracts import ImplementationRequest, ImplementationResult, ProcessResult
from .execution import Admission
from .git_store import git
from .implementation import private_root
from .profile_receipt import read_profile
from .provisioning.contracts import ProvisionedPackageProfile
from .sandbox import isolated, resolve_image


def register_baseline(repository: Path, registry: Path, commit: str, tree: str, image: str) -> Admission:
    identity = resolve_image(image)[7:]
    admission = Admission(candidate=commit, parent=None, tree=tree, image=identity)
    _verify_git(repository, admission)
    write_json_once(private_root(registry) / f'{commit}.json', admission.model_dump(mode='json'))
    return admission


def register_implementation(repository: Path, registry: Path, receipts: Path, attempt: str) -> Admission:
    result = _sealed_attempt(repository, receipts, attempt)
    if result.disposition != 'passed' or result.tests is None or result.tests.exit_code != 0:
        raise ValueError('Admission requires passing implementation tests')
    parent = read_admission(repository, registry, result.parent)
    if parent.image != result.image:
        raise ValueError('Candidate must retain the parent execution image for a matched comparison')
    admission = Admission(candidate=result.candidate, parent=result.parent,
                          tree=_git_tree(repository, result.candidate),
                          image=result.image, implementation_attempt=attempt)
    _verify_git(repository, admission)
    write_json_once(private_root(registry) / f'{result.candidate}.json', admission.model_dump(mode='json'))
    return admission


def register_provisioned_implementation(repository: Path, registry: Path, receipts: Path, attempt: str,
                                        publication: Path, *, seconds: int = 120) -> Admission:
    """Validate and test a sealed implementation with its trusted package profile."""
    profile = read_profile(publication)
    if not 0 < seconds <= 600:
        raise ValueError('Package-profile test time requires a finite owner bound')
    result = _sealed_attempt(repository, receipts, attempt)
    base = read_admission(repository, registry, result.parent)
    tree = _git_tree(repository, result.candidate)
    if (result.disposition not in ('passed', 'tests_failed') or result.tests is None
            or profile.candidate_commit != result.candidate or profile.candidate_tree != tree
            or profile.base_image != result.image or profile.base_image != base.image):
        raise ValueError('The package profile must bind the eligible sealed candidate, tree and parent runtime')

    image = resolve_image(f'sha256:{profile.image}')
    root = private_root(registry)
    deadline = monotonic() + seconds
    with isolated(repository, result.candidate, image) as sandbox:
        tests = sandbox.run('uv', 'run', '--locked', '--offline', 'pytest', deadline=deadline)
    test_receipt = tests.model_dump(mode='json')
    test_digest = value_digest(test_receipt)
    write_json_once(root / 'profile-tests' / f'{profile.digest}.json', test_receipt)
    if tests.exit_code != 0:
        raise ValueError('The sealed candidate failed offline tests with the package profile')
    admission = Admission(candidate=result.candidate, parent=result.parent, tree=tree, image=profile.image,
                          implementation_attempt=attempt, package_profile_sha256=profile.digest,
                          package_profile_test_sha256=test_digest)
    _verify_git(repository, admission)
    write_json_once(root / 'profiles' / f'{profile.digest}.json', profile.model_dump(mode='json'))
    write_json_once(root / f'{admission.candidate}.json', admission.model_dump(mode='json'))
    return admission


def _sealed_attempt(repository: Path, receipts: Path, attempt: str) -> ImplementationResult:
    if len(attempt) != 32 or any(char not in '0123456789abcdef' for char in attempt):
        raise ValueError('Expected an implementation attempt identity')
    directory = private_root(receipts) / attempt
    result = ImplementationResult.model_validate_json((directory / 'result.json').read_bytes())
    request = ImplementationRequest.model_validate_json((directory / 'request.json').read_bytes())
    sealed = git(repository, 'rev-parse', f'refs/rsi/attempts/{attempt}').decode().strip()
    if result.attempt != attempt or sealed != result.candidate or result.parent != request.parent:
        raise ValueError('The implementation receipt does not match its Git seal')
    if any(change.path not in request.allowed_paths for change in result.changed_files):
        raise ValueError('The sealed change exceeds its authorized scope')
    return result


def _git_tree(repository: Path, commit: str) -> str:
    return git(repository, 'rev-parse', f'{commit}^{{tree}}').decode().strip()


def read_admission(repository: Path, registry: Path, commit: str) -> Admission:
    from pydantic import TypeAdapter
    from .contracts import Commit

    identity = TypeAdapter(Commit).validate_python(commit)
    registry = private_root(registry)
    admission = Admission.model_validate_json((registry / f'{identity}.json').read_bytes())
    if admission.candidate != identity:
        raise ValueError('Registered identity differs from the requested commit')
    _verify_git(repository, admission)
    if admission.package_profile_sha256 is not None:
        path = registry / 'profiles' / f'{admission.package_profile_sha256}.json'
        profile = ProvisionedPackageProfile.model_validate_json(path.read_bytes())
        tests_path = registry / 'profile-tests' / f'{profile.digest}.json'
        tests = ProcessResult.model_validate_json(tests_path.read_bytes())
        if (profile.digest != admission.package_profile_sha256 or profile.image != admission.image
                or profile.candidate_commit != admission.candidate or profile.candidate_tree != admission.tree):
            raise ValueError('The retained package profile differs from candidate admission')
        if tests.exit_code != 0 or value_digest(tests.model_dump(mode='json')) != admission.package_profile_test_sha256:
            raise ValueError('The retained tests differ from package-profile candidate admission')
    return admission


def _verify_git(repository: Path, admission: Admission) -> None:
    commit = admission.candidate
    parents = git(repository, 'rev-list', '--parents', '-n', '1', commit).decode().split()
    expected = [commit, admission.parent] if admission.parent else [commit]
    tree = _git_tree(repository, commit)
    if parents != expected or admission.tree != tree:
        raise ValueError('Candidate tree or lineage differs from its admission')
