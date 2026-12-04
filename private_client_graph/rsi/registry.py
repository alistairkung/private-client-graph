"""Owner-controlled admission of sealed Git objects into candidate execution."""
import json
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
                          image=result.image, implementation_attempt=attempt,
                          package_profile_sha256=parent.package_profile_sha256,
                          package_profile_test_sha256=parent.package_profile_test_sha256)
    _verify_git(repository, admission)
    write_json_once(private_root(registry) / f'{result.candidate}.json', admission.model_dump(mode='json'))
    return admission


def register_provisioned_implementation(repository: Path, registry: Path, receipts: Path, attempt: str,
                                        publication: Path, *, seconds: int = 120) -> Admission:
    """Validate and test a sealed implementation with its trusted package profile."""
    if not 0 < seconds <= 600:
        raise ValueError('Package-profile test time requires a finite owner bound')
    profile = read_profile(publication)
    result = _sealed_attempt(repository, receipts, attempt)
    base = read_admission(repository, registry, result.parent)
    tree = _git_tree(repository, result.candidate)
    if (result.disposition not in ('passed', 'tests_failed') or result.tests is None
            or profile.candidate_commit != result.candidate or profile.candidate_tree != tree
            or profile.base_image != result.image or profile.base_image != base.image):
        raise ValueError('The package profile must bind the eligible sealed candidate, tree and parent runtime')

    root = private_root(registry)
    deadline = monotonic() + seconds
    with isolated(repository, result.candidate, f'sha256:{profile.image}') as sandbox:
        tests = sandbox.run('uv', 'run', '--locked', '--offline', 'pytest', deadline=deadline)
    test_receipt = tests.model_dump(mode='json')
    test_digest = value_digest(test_receipt)
    _write_content_receipt(root / 'profile-tests' / profile.digest / f'{test_digest}.json', test_receipt)
    if tests.exit_code != 0:
        raise ValueError('The sealed candidate failed offline tests with the package profile')
    admission = Admission(candidate=result.candidate, parent=result.parent, tree=tree, image=profile.image,
                          implementation_attempt=attempt, package_profile_sha256=profile.digest,
                          package_profile_test_sha256=test_digest)
    _verify_git(repository, admission)
    _write_content_receipt(root / 'profiles' / f'{profile.digest}.json', profile.model_dump(mode='json'))
    write_json_once(root / f'{admission.candidate}.json', admission.model_dump(mode='json'))
    return admission


def _write_content_receipt(path: Path, receipt: dict) -> None:
    try:
        write_json_once(path, receipt)
    except FileExistsError:
        if json.loads(path.read_bytes()) != receipt:
            raise ValueError('Retained content-addressed receipt differs from its commitment') from None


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
    admission = _read_registered(repository, registry, identity)
    if admission.package_profile_sha256 is not None:
        _verify_registered_profile(repository, registry, admission)
    elif admission.package_profile_test_sha256 is not None:
        raise ValueError('A package profile is required for its retained tests')
    return admission


def _read_registered(repository: Path, registry: Path, identity: str) -> Admission:
    admission = Admission.model_validate_json((registry / f'{identity}.json').read_bytes())
    if admission.candidate != identity:
        raise ValueError('Registered identity differs from the requested commit')
    _verify_git(repository, admission)
    return admission


def _verify_registered_profile(repository: Path, registry: Path, admission: Admission) -> None:
    path = registry / 'profiles' / f'{admission.package_profile_sha256}.json'
    profile = ProvisionedPackageProfile.model_validate_json(path.read_bytes())
    if profile.digest != admission.package_profile_sha256 or profile.image != admission.image:
        raise ValueError('The retained package profile differs from candidate admission')
    owner = admission
    if profile.candidate_commit != admission.candidate:
        if admission.parent is None:
            raise ValueError('An inherited package profile requires an admitted parent')
        parent = _read_registered(repository, registry, admission.parent)
        owner = _read_registered(repository, registry, profile.candidate_commit)
        ancestor = git(repository, 'merge-base', owner.candidate, parent.candidate).decode().strip()
        if (ancestor != owner.candidate or _runtime_identity(parent) != _runtime_identity(admission)
                or _runtime_identity(owner) != _runtime_identity(admission)):
            raise ValueError('The inherited package profile differs from the admitted lineage')
    if owner.tree != profile.candidate_tree:
        raise ValueError('The retained package profile differs from candidate admission')
    test_digest = admission.package_profile_test_sha256
    if test_digest is None:
        raise ValueError('A package profile requires its retained tests')
    tests_dir = registry / 'profile-tests'
    try:
        test_receipt = (tests_dir / profile.digest / f'{test_digest}.json').read_bytes()
    except FileNotFoundError:
        test_receipt = (tests_dir / f'{profile.digest}.json').read_bytes()
    tests = ProcessResult.model_validate_json(test_receipt)
    if tests.exit_code != 0 or value_digest(tests.model_dump(mode='json')) != test_digest:
        raise ValueError('The retained tests differ from package-profile candidate admission')


def _runtime_identity(admission: Admission) -> tuple[str, str | None, str | None]:
    return admission.image, admission.package_profile_sha256, admission.package_profile_test_sha256


def _verify_git(repository: Path, admission: Admission) -> None:
    commit = admission.candidate
    parents = git(repository, 'rev-list', '--parents', '-n', '1', commit).decode().split()
    expected = [commit, admission.parent] if admission.parent else [commit]
    tree = _git_tree(repository, commit)
    if parents != expected or admission.tree != tree:
        raise ValueError('Candidate tree or lineage differs from its admission')
