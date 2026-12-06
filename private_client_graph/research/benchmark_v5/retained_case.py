"""Read-only custody of one previously qualified development Case."""
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field, TypeAdapter

from private_client_graph.research.retained_inputs import value_digest

from .contracts import CaseResult, Contract, Key
from .storage import JournalIntegrityError, private_root, read_record

_OFFLINE_REPLAY = '''\
import os, runpy, socket, sys
def blocked(*args, **kwargs): raise RuntimeError("Retained replay is offline")
socket.socket.connect = socket.socket.connect_ex = socket.create_connection = blocked
socket.getaddrinfo = blocked
sys.path.insert(0, os.getcwd())
module = sys.argv.pop(1)
runpy.run_module(module, run_name="__main__", alter_sys=True)
'''


class RetainedRuntime(Contract):
    checkout: Path
    revision: str = Field(pattern=r'^[a-f0-9]{40}$')

    def verify(self, module: str, root: Path, *arguments: str) -> dict:
        """Replay in the sealed checkout with the original CLI and no provider credentials."""
        path = self.checkout
        if not path.is_absolute() or path.resolve() != path:
            raise JournalIntegrityError('Retained replay requires a canonical checkout path')
        env = {'PATH': os.defpath, 'PYTHONNOUSERSITE': '1', 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull}
        try:
            repository = Path(__file__).resolve().parents[3]
            subprocess.run(['git', 'merge-base', '--is-ancestor', self.revision, 'HEAD'], cwd=repository,
                           env=env, check=True, capture_output=True)
            recorded = subprocess.check_output(['git', 'rev-parse', '--show-toplevel', 'HEAD'], cwd=path, env=env,
                                               text=True).splitlines()
            status = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=all'],
                                             cwd=path, env=env, text=True)
            if recorded != [str(path), self.revision] or status:
                raise JournalIntegrityError('Retained replay checkout differs from the frozen revision')
            return self._replay_tree(path, env, module, root, arguments)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
            raise JournalIntegrityError('The frozen runtime could not replay the retained research records') from error

    def _replay_tree(self, path: Path, env: dict[str, str], module: str, root: Path, arguments: tuple[str, ...]) -> dict:
        # Materialize only tracked code. Git status alone does not exclude ignored imports or bytecode.
        with TemporaryDirectory(prefix='pcg-retained-replay-') as temporary:
            tree = Path(temporary) / 'code'
            subprocess.run(['git', 'clone', '--local', '--shared', '--no-checkout', '--', str(path), str(tree)],
                           env=env, capture_output=True, check=True, timeout=30)
            subprocess.run(['git', '-c', f'core.hooksPath={os.devnull}', 'checkout', '--detach', self.revision],
                           cwd=tree, env=env, capture_output=True, check=True, timeout=30)
            output = subprocess.check_output([sys.executable, '-I', '-B', '-c', _OFFLINE_REPLAY, module, '--root',
                                              str(root), 'verify', *arguments], cwd=tree, env=env, text=True,
                                             stderr=subprocess.PIPE, timeout=90)
            return json.loads(output)


class RetainedAdmission(Contract):
    source_root: Path
    case_id: Key
    result_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    admission_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    documentary_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    runtime: RetainedRuntime | None = Field(default=None, exclude_if=lambda value: value is None)

    def result(self, *, replay: bool = False) -> CaseResult:
        from .case import _documentary_identity, case_result, verify_case

        origin = self.source_root
        if (not origin.is_absolute() or origin.resolve() != origin
                or not (origin / 'v5-cases' / self.case_id / 'submission.json').is_file()
                or (origin / 'v5-retained-cases' / f'{self.case_id}.json').exists()):
            raise JournalIntegrityError('Retained Case must resolve to its original native custody')
        if self.runtime is None:
            result = (verify_case if replay else case_result)(origin, self.case_id)
        else:
            directory = origin / 'v5-cases' / self.case_id
            if read_record(directory / 'runtime.json')['git_sha'] != self.runtime.revision:
                raise JournalIntegrityError('Retained admission execution revision differs from its native Case')
            artifact = (self.runtime.verify('private_client_graph.research.benchmark_v5', origin, self.case_id)
                        if replay else read_record(directory / 'result.json'))
            result = CaseResult.model_validate(artifact)
        admission = result.admission
        if (result.disposition != 'admitted' or admission is None or admission.visibility != 'development'
                or not admission.reference.proofs or result.objective_outcome is None
                or result.objective_outcome.status != 'completed'
                or value_digest(result.model_dump(mode='json')) != self.result_digest
                or value_digest(admission.model_dump(mode='json')) != self.admission_digest
                or _documentary_identity(admission) != self.documentary_digest):
            raise JournalIntegrityError('Retained development admission or documentary lineage differs from the commitment')
        return result


def retained_admission(root: Path, identity: str) -> RetainedAdmission | None:
    identity = TypeAdapter(Key).validate_python(identity)
    path = root / 'v5-retained-cases' / f'{identity}.json'
    if not path.is_file():
        return None
    private_root(root)
    record = RetainedAdmission.model_validate(read_record(path))
    if record.case_id != identity or (root / 'v5-cases' / identity / 'submission.json').exists():
        raise JournalIntegrityError('Retained and native Case custody cannot overlap')
    return record


def case_with_custody(root: Path, identity: str, *, replay: bool = False,
                      owner_reference: str | None = None) -> CaseResult:
    from .case import case_result, verify_case

    if retained := retained_admission(root, identity):
        return retained.result(replay=replay)
    return (verify_case if replay else case_result)(root, identity, owner_reference=owner_reference)
