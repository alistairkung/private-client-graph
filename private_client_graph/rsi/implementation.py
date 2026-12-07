"""Implement a single intervention and retain its immutable attempt."""
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from private_client_graph.research.artifacts import write_json_once
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError

from .contracts import Disposition, ImplementationRequest, ImplementationResult
from .git_store import seal, snapshot
from .opencode import CodingRun, LiveCompletion, run_opencode
from .rfi import AskResearch
from .sandbox import OutputLimit, isolated, resolve_image
from .scope import scope_problems

_RUNTIME_FILES = {'.python-version', 'pyproject.toml', 'uv.lock'}


def implement(repository: Path, root: Path, image: str, request: ImplementationRequest,
              fixtures: list[dict], *, live: LiveCompletion | None = None,
              ask_research: AskResearch | None = None, development: LiveCompletion | None = None) -> ImplementationResult:
    """Run the selected coding harness, then seal and test the isolated result."""
    if (live is None) != request.model.startswith('fixture/'):
        raise ValueError('The selected model requires its matching authorized transport')
    if development is not None and (live is None or request.harness != 'opencode' or request.investigation):
        raise ValueError('Development model access requires an authorized OpenCode coding job')
    if live is not None and (fixtures or request.continuation or request.resources.substituted_calls):
        raise ValueError('The live pilot permits one native session and zero fixture calls')
    image = resolve_image(image)
    attempt = uuid4().hex
    receipts = private_root(root) / attempt
    receipts.mkdir(mode=0o700)
    write_json_once(receipts / 'request.json', request.model_dump(mode='json'))
    if live is None:
        write_json_once(receipts / 'fixture.json', fixtures)
    deadline = monotonic() + request.resources.seconds
    coding, files, unsafe, limitations = _develop(repository, image, request, fixtures, deadline, live, ask_research, development)
    commit, changes = (request.parent, ()) if request.investigation else seal(repository, request.parent, attempt, files)
    changed_paths = {change.path for change in changes}
    unpermitted = scope_problems(repository, request, commit, changes)
    limitations.extend(unpermitted)
    limitations.extend(f'Unsupported workspace entry: {name}' for name in unsafe)

    tests = None
    disposition: Disposition
    if files is None:
        disposition = 'infrastructure_failed'
    elif unpermitted or unsafe:
        disposition = 'scope_violation'
    elif changed_paths & _RUNTIME_FILES:
        limitations.append('The sealed candidate changed the dependency or runtime declaration of the pinned image')
        disposition = 'infrastructure_failed'
    elif monotonic() >= deadline or any(row.timed_out or row.exit_code in (124, 137) for row in coding.commands):
        disposition = 'timed_out'
    elif coding.architecture_finding is not None:
        disposition = 'findings_reported'
    elif coding.rfi is not None:
        disposition = 'specification_unresolved'
    elif not coding.succeeded or any(not row['permitted'] and not row.get('context_overflow') for row in coding.requests):
        disposition = 'harness_failed'
    elif request.coding_profile is not None and not changes:
        harness = 'OpenCode' if request.harness == 'opencode' else 'Deep Agents'
        limitations.append(f'{harness} finished without implementing a candidate change')
        disposition = 'harness_failed'
    else:
        try:
            with isolated(repository, commit, image) as sandbox:
                tests = sandbox.run('uv', 'run', '--locked', '--offline', 'pytest', deadline=deadline)
            disposition = ('timed_out' if tests.timed_out else
                           'passed' if tests.exit_code == 0 else 'tests_failed')
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            limitations.append(f'Isolated test setup failed: {type(error).__name__}')
            disposition = 'infrastructure_failed'

    write_json_once(receipts / 'coding.json', {
        'commands': [row.model_dump(mode='json') for row in coding.commands], 'requests': coding.requests})
    usage = tuple(event['part'] for event in coding.events if event.get('type') == 'step_finish')
    result = ImplementationResult(parent=request.parent, candidate=commit, attempt=attempt, disposition=disposition,
                                  summary=coding.summary, blocker=coding.blocker, rfi=coding.rfi,
                                  architecture_finding=coding.architecture_finding, changed_files=changes,
                                  tests=tests, image=image[7:],
                                  events=tuple(coding.events), sessions=tuple(coding.sessions),
                                  limitations=tuple(limitations), harness_usage=usage,
                                  substituted_calls=sum(row['permitted'] and
                                      row.get('progress', {}).get('phase') != 'local_compact'
                                      for row in coding.requests) if live is None else 0,
                                  paid_calls=sum('attempt' in row for row in coding.requests),
                                  expenditure_usd=0 if live is None else None)
    write_json_once(receipts / 'result.json', result.model_dump(mode='json'))
    return result


def private_root(root: Path) -> Path:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise ValueError('Use an owner-only artifact directory')
    return root.resolve()


def _develop(repository: Path, image: str, request: ImplementationRequest,
             fixtures: list[dict], deadline: float, live: LiveCompletion | None, ask_research: AskResearch | None,
             development: LiveCompletion | None
             ) -> tuple[CodingRun, dict[str, tuple[str, bytes]] | None, tuple[str, ...], list[str]]:
    coding = CodingRun([], [], [], [])
    files = None
    unsafe: tuple[str, ...] = ()
    limitations = []
    try:
        workspace = (isolated(repository, request.parent, image, read_only=True) if request.investigation
                     else isolated(repository, request.parent, image))
        with workspace as sandbox:
            try:
                feedback = {'ask_research': ask_research} if ask_research is not None else {}
                if request.harness == 'deep-agents':
                    from .sdk_coding import run_deep_agents

                    coding = run_deep_agents(sandbox, request, fixtures, deadline, live, **feedback)
                elif development is not None:
                    coding = run_opencode(sandbox, request, fixtures, deadline, live,
                                          ask_research=ask_research, development=development)
                elif ask_research is not None:
                    coding = run_opencode(sandbox, request, fixtures, deadline, live, ask_research=ask_research)
                else:
                    coding = run_opencode(sandbox, request, fixtures, deadline, live)
            except JournalIntegrityError:
                raise
            except (OSError, ValueError, OutputLimit) as error:
                harness = 'OpenCode' if request.harness == 'opencode' else 'Deep Agents'
                limitations.append(f'{harness} boundary: {type(error).__name__}')
            with TemporaryDirectory(prefix='rsi-archive-') as directory:
                archive = Path(directory) / 'candidate.tar'
                sandbox.archive(archive)
                files, unsafe = snapshot(archive)
    except JournalIntegrityError:
        raise
    except (ValueError, OSError, OutputLimit, subprocess.SubprocessError, tarfile.TarError) as error:
        limitations.append(f'Container or archive failure: {type(error).__name__}')
    return coding, files, unsafe, limitations
