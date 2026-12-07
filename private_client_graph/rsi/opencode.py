"""Invoke the OpenCode CLI with an owner-supplied Chat Completions substitute."""
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
from threading import Event, Thread
from time import monotonic
from typing import Any

from private_client_graph.research.artifacts import BudgetExceeded
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError

from .coding_progress import CodingProgress, EnforcedCodingProgress
from .contracts import (
    ArchitectureFinding, CODING_COMPACTION_RESERVE, CODING_CONTEXT, CODING_CONTEXT_INPUT, CODING_OUTPUT,
    DISCOVERY_CODING_GUIDANCE,
    EXPANDED_CODING_OUTPUT, EXPANDED_OPENCODE_INPUT, EXPANDED_OPENCODE_RESERVE, FRONTIER_CODING_MODEL,
    FRONTIER_OPENCODE_INPUT,
    CodingProfile, ImplementationRequest, ImplementationRfi, ProcessResult,
)
from .opencode_delivery import enforce_tools
from .deepseek_relay import CodingContextOverflow, constrained_request
from .rfi import AskResearch, parse_architecture_finding, parse_rfi
from .sandbox import OutputLimit, Pipe, Sandbox, write_input
from .scope import (
    APPLICATION_TEST_GUIDANCE, ENTRY, SOURCED_PROMPT, application_edit_path, development_test_path,
    native_edit_permissions,
)


LiveCompletion = Callable[[dict, float], tuple[str, bytes]]
_RUN_DEVELOPMENT_EVALUATION = 'uv run --locked --offline python /seed/development/evaluate.py --live'
_EXPERIMENTAL_IMPLEMENTATION_MANDATE = (
    'Implement the committed experimental intervention and satisfy its deterministic requirements. '
    'Treat Graph F1, Evidence quality, true-positive preservation, and other measured outcomes as empirical '
    'predictions. Use source inspection to resolve implementation questions. Produce an executable candidate '
    'first, then use the authorized Development Eval Runner for per-Case diagnostics and refine the implementation '
    'within the commitment based on what you observe. A negative experimental result is legitimate.'
)
_INSPECT_DIFF = 'git --git-dir=/seed/.git --work-tree=/work/repo diff --no-ext-diff --no-textconv HEAD --'
_HASH_WORKSPACE = r'''
from hashlib import file_digest, sha256
from pathlib import Path
import sys

workspace = sha256()
observed = False
for name in sys.argv[1:]:
    path = Path.cwd() / name
    if path.resolve() != path or path.is_symlink():
        continue
    observed = True
    workspace.update(name.encode() + b"\0")
    if path.is_file():
        with path.open("rb") as stream:
            workspace.update(file_digest(stream, "sha256").digest())
    else:
        workspace.update(b"deleted")
print(workspace.hexdigest() if observed else '')
'''


@dataclass
class CodingRun:
    commands: list[ProcessResult]
    events: list[dict[str, Any]]
    sessions: list[str]
    requests: list[dict[str, Any]]
    blocker: str | None = None
    rfi: ImplementationRfi | None = None
    architecture_finding: ArchitectureFinding | None = None

    @property
    def succeeded(self) -> bool:
        return (self.blocker is None and self.rfi is None and bool(self.sessions) and all(command.exit_code == 0 for command in self.commands)
                and not any(event.get('type') == 'error' for event in self.events))

    @property
    def summary(self) -> str:
        return '\n'.join(event.get('part', {}).get('text', '')
                         for event in self.events if event.get('type') == 'text').strip()


def run_opencode(sandbox: Sandbox, request: ImplementationRequest, fixtures: list[dict],
                 deadline: float, live: LiveCompletion | None = None, *, ask_research: AskResearch | None = None,
                 development: LiveCompletion | None = None) -> CodingRun:
    run = CodingRun([], [], [], [])
    provider, model = request.model.split('/', 1)
    stop = Event() if live else None
    prompt = _prompt(request)
    progress = coding_progress(request)
    observe_workspace = None
    if isinstance(progress, EnforcedCodingProgress):
        observe_workspace = lambda: _workspace_revision(sandbox, request, deadline)
    removals = _development_test_removals(sandbox, deadline) if request.application_test_edits else ()
    sidecar = _development_substitute(sandbox, deadline, development, stop) if development else nullcontext(None)
    with sidecar as development_url, _substitute(sandbox, model, fixtures, request.resources.substituted_calls,
                     run.requests, deadline, live, stop, progress=progress, observe_workspace=observe_workspace) as port:
        config = _configuration(port, provider, model, request.coding_profile, request,
                                removals=removals, development_available=bool(development_url))
        env = {'OPENCODE_CONFIG_CONTENT': json.dumps(config)}
        if development_url:
            env['PCG_RSI_DEVELOPMENT_URL'] = development_url
            prompt += ('\n\nOptional development diagnostics are available under development/. '
                       f'Run {_RUN_DEVELOPMENT_EVALUATION} in this '
                       'workspace to exercise your application through the host-authorized DeepSeek Flash client. '
                       'Local diagnostics can guide debugging. The protected Eval Harness measures the sealed pair.')
        before = 0
        session = None
        unanswered = None
        corrected_inquiry = False
        while True:
            _turn(sandbox, request, prompt, run, env, deadline, session=session, stop=stop)
            if not request.research_feedback or not run.succeeded:
                break
            messages = [row['part']['text'] for row in run.events[before:] if row.get('type') == 'text']
            if request.investigation:
                run.architecture_finding = parse_architecture_finding(messages[-1]) if messages else None
                if (run.architecture_finding or corrected_inquiry or monotonic() >= deadline
                        or not isinstance(progress, NativeCodingAuthority) or progress.remaining <= 0):
                    break
                corrected_inquiry = True
                prompt = ('Your terminal reply did not contain one unambiguous architecture finding. Reformat the '
                          'existing observations and code references as one implementation_rfi JSON object.')
                session, before = run.sessions[-1], len(run.events)
                continue
            run.rfi = parse_rfi(messages[-1]) if messages else None
            if run.rfi is None:
                run.rfi = unanswered
                break
            if ask_research is None or monotonic() >= deadline:
                break
            decision = ask_research(run.rfi)
            if decision is None or not decision.resumes_implementation or monotonic() >= deadline:
                break
            unanswered = run.rfi if decision.disposition == 'investigate' else None
            run.rfi = None
            prompt, session, before = decision.coding_message(), run.sessions[-1], len(run.events)
            if isinstance(progress, NativeCodingAuthority) and progress.expanded_context:
                progress.research_note = prompt
        if request.continuation and run.succeeded:
            _turn(sandbox, request, request.continuation, run, env, deadline, session=run.sessions[-1])
    return run


class NativeCodingAuthority:
    """Keep the objective and admission limits in view during native compaction."""

    def __init__(self, request: ImplementationRequest):
        assert request.coding_request_limit is not None
        self.brief = _prompt(request)
        self.remaining = request.coding_request_limit
        self.expanded_context = request.expanded_context
        self.research_note = ''

    def prepare(self, body: dict, *, byte_recovery: bool = False) -> dict:
        if not self.remaining:
            raise BudgetExceeded('The approved coding request limit has been reached')
        self.remaining -= 1
        messages = body.get('messages', [])
        note = f'Authorized coding requests after this request: {self.remaining}.'
        if byte_recovery:
            note += ('\n\nThe relay rejected an oversized request before dispatch. Use the retained summary '
                     'and read only the file ranges needed for the next action. Avoid rereading entire files '
                     'or resending broad tool output.')
        if self.research_note:
            note += '\n\n' + self.research_note
        if not any(row.get('role') == 'user' and row.get('content') == self.brief for row in messages):
            note += '\n\nFrozen implementation brief:\n' + self.brief
        if messages and messages[0].get('role') == 'system' and isinstance(messages[0].get('content'), str):
            messages = [dict(messages[0], content=messages[0]['content'] + '\n\n' + note), *messages[1:]]
        else:
            messages = [{'role': 'system', 'content': note}, *messages]
        return {**body, 'messages': messages}


def coding_progress(request: ImplementationRequest) -> CodingProgress | EnforcedCodingProgress | NativeCodingAuthority | None:
    if request.coding_profile == 'progress-v2':
        assert request.coding_request_limit is not None
        return EnforcedCodingProgress(_prompt(request), request.coding_request_limit)
    if request.coding_profile == 'progress-v1':
        return CodingProgress(_prompt(request))
    if request.coding_profile == 'native-v1':
        return NativeCodingAuthority(request)
    return None


def _workspace_revision(sandbox: Sandbox, request: ImplementationRequest, deadline: float) -> str | None:
    # Read the immutable seed index so worker Git metadata cannot stand in for an edit.
    status = sandbox.run('git', '-c', 'safe.directory=/seed', '--git-dir=/seed/.git', '--work-tree=/work/repo',
                         'status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all',
                         deadline=deadline, env={'GIT_OPTIONAL_LOCKS': '0'})
    if status.exit_code != 0:
        raise ValueError('The coding workspace could not be inspected')
    allowed: tuple[str, ...]
    if request.edit_scope == 'retry_pilot':
        allowed = (ENTRY,)
    elif request.edit_scope == 'sourced_prompt_append':
        allowed = (SOURCED_PROMPT,)
    else:
        allowed = request.allowed_paths
    paths = sorted(row[3:] for row in status.output.split('\0') if row and
                   (row[3:] in allowed if allowed else application_edit_path(request, row[3:])))
    if not paths:
        return None
    digest = sandbox.run('python', '-I', '-c', _HASH_WORKSPACE, *paths, deadline=deadline)
    revision = digest.output.strip()
    if digest.exit_code != 0 or (revision and not re.fullmatch(r'[0-9a-f]{64}', revision)):
        raise ValueError('The coding workspace difference could not be read')
    return revision or None


def _development_test_removals(sandbox: Sandbox, deadline: float) -> tuple[str, ...]:
    files = sandbox.run('git', '-c', 'safe.directory=/seed', '--git-dir=/seed/.git', 'ls-tree',
                        '-rz', '--name-only', 'HEAD', '--', 'tests', deadline=deadline)
    if files.exit_code != 0:
        raise ValueError('The sealed development test paths could not be read')
    return tuple(f'rm -- /work/repo/{path}' for path in files.output.split('\0') if development_test_path(path))


def _configuration(port: int, provider: str, model: str, profile: CodingProfile | None = None,
                   request: ImplementationRequest | None = None, *, removals: tuple[str, ...] = (),
                   development_available: bool = False) -> dict:
    limits = {'context': 32768, 'output': 4096}
    options: dict[str, Any] = {}
    if profile == 'native-v1':
        if request and request.expanded_context:
            input_limit = FRONTIER_OPENCODE_INPUT if model == FRONTIER_CODING_MODEL else EXPANDED_OPENCODE_INPUT
            limits = {'context': input_limit + EXPANDED_CODING_OUTPUT,
                      'input': input_limit, 'output': EXPANDED_CODING_OUTPUT}
            options['compaction'] = {'auto': True, 'prune': True, 'reserved': EXPANDED_OPENCODE_RESERVE}
        else:
            limits = {'context': CODING_CONTEXT, 'output': CODING_OUTPUT}
    elif profile:
        limits = {'context': CODING_CONTEXT, 'input': CODING_CONTEXT_INPUT, 'output': CODING_OUTPUT}
        options['compaction'] = {'auto': True, 'prune': True, 'reserved': CODING_COMPACTION_RESERVE}
    verification: dict[str, str | dict[str, str]] = {}
    if profile == 'progress-v2':
        verification = {'bash': {'*': 'deny', _INSPECT_DIFF: 'allow'}}
    if profile == 'native-v1':
        assert request is not None
        if request.investigation:
            verification = dict.fromkeys(('bash', 'edit', 'write', 'apply_patch', 'task', 'skill',
                                          'lsp', 'code_search', 'webfetch', 'websearch'), 'deny')
        else:
            allowed = (_INSPECT_DIFF, 'git status --short', *removals)
            if development_available:
                allowed += (_RUN_DEVELOPMENT_EVALUATION,)
            verification = {'bash': {'*': 'deny', **dict.fromkeys(allowed, 'allow')},
                            'edit': native_edit_permissions(request)}
    legacy_permissions = provider == 'rsi' and profile != 'native-v1'
    sdk = '@openrouter/ai-sdk-provider' if model == FRONTIER_CODING_MODEL else '@ai-sdk/openai-compatible'
    endpoint: dict[str, Any] = {'baseURL': f'http://127.0.0.1:{port}/v1', 'apiKey': 'no-credential'}
    if model == FRONTIER_CODING_MODEL:
        # The owner relay delivers only complete, verified responses and controls the phase deadline.
        endpoint['headerTimeout'] = False
    return {'enabled_providers': [provider], 'share': 'disabled', 'autoupdate': False,
            'agent': {'title': {'disable': True}, 'summary': {'disable': True}},
            'permission': {'*': 'allow', 'webfetch': 'deny', 'websearch': 'deny',
                           'external_directory': 'deny', **({'task': 'deny', 'skill': 'deny'} if provider == 'rsi' else {}),
                           **({'todowrite': 'deny', 'write': 'deny'} if legacy_permissions else {}),
                           **verification},
            'provider': {provider: {'npm': sdk, 'name': 'RSI relay' if model == FRONTIER_CODING_MODEL else 'Fixture',
                'options': endpoint,
                'models': {model: {'name': model, 'tool_call': True,
                                   'limit': limits}}}}, **options}


def _prompt(request: ImplementationRequest) -> str:
    if request.edit_scope == 'retry_pilot':
        scope = [f'Change only the body of analyze in {ENTRY} and add or edit test_*.py files'
                 ' directly in tests/ or tests/development/.']
    elif request.edit_scope == 'sourced_prompt_append':
        scope = [f'Append only to the final literal section of SOURCED_EXTRACTION_PROMPT in {SOURCED_PROMPT}.',
                 'Preserve all existing prompt text and every other file and code statement.']
    elif request.allowed_paths:
        scope = ['Permitted files', *request.allowed_paths]
    elif request.application_test_edits:
        scope = ['You may refactor the candidate application within the committed treatment scope.',
                 APPLICATION_TEST_GUIDANCE,
                 'For an authorized tracked test removal use rm -- /work/repo/<test path> as a standalone command.',
                 'Preserve protected semantics, authorization, accounting, research infrastructure, and runtime declarations.']
    else:
        scope = ['You may refactor the candidate application and add or revise development tests.',
                 'Preserve protected semantics, authorization, accounting, research infrastructure, and runtime declarations.']
    recovery = (['Trusted feedback from the previous attempt. Correct this within the unchanged intervention.',
                 request.recovery_feedback, ''] if request.recovery_feedback else [])
    if request.coding_profile in ('progress-v1', 'progress-v2'):
        check = 'Prefer targeted file ranges and a focused offline test.'
        if request.coding_profile == 'progress-v2':
            check = f'Prefer targeted file ranges. Inspect tracked changes with this exact read-only command: {_INSPECT_DIFF}'
        return '\n'.join([
            f'Workspace Git parent {request.parent}. Evaluation run IDs and Case IDs are benchmark references.',
            request.intervention, '', *scope, '', *recovery,
            'Frozen acceptance criteria for downstream trusted Evaluation', *request.acceptance, '',
            'Implement the smallest faithful change in the owned application. Inspect only what is needed '
            f'for a concrete edit. {check} The trusted runner will execute the required '
            'regression suite and the fixed-roster benchmark separately. '
            'Report a blocker if the intervention requires modifying a protected file or a missing capability.',
        ])
    if request.coding_profile == 'native-v1':
        discovery = (DISCOVERY_CODING_GUIDANCE,) if request.research_mode == 'architecture-discovery-v1' else ()
        if request.investigation:
            return ('Read-only architecture investigation. No workspace changes. Examine relevant code and tests and '
                    'challenge the proposed mechanism. Return a final JSON object with one implementation_rfi '
                    'field containing constraint, why_clarification_is_needed, can_continue, evidence (objects '
                    'with repository-relative path, line and observation) and optional alternatives. Here '
                    'can_continue means the proposed draft is sufficiently defined and feasible to implement.\n'
                    f'Draft: {request.intervention}\n'
                f'Acceptance: {chr(10).join(request.acceptance)}\n'
                f'Architectural question: {request.investigation_question}' + ('\n' + discovery[0] if discovery else ''))
        rfi = (['For ambiguity, missing capability or infeasibility, make your final message a JSON object '
               'with one implementation_rfi field. Its object must contain constraint, why_clarification_is_needed, '
               'can_continue (boolean), evidence (objects with path, line and observation), and optional alternatives '
               '(list of strings). Cite repository-relative paths. The research team can answer in this session.']
              if request.research_feedback else
              ['Report a concrete blocker if the frozen objective cannot be implemented.'])
        collaboration = (
            ['When code contradicts the objective, a protected test, or an interface assumption, stop that part of the '
             'work and send an RFI promptly. Continue independent work only when it is useful and consistent with the '
             'draft. Plan and verify milestones when the change merits them.']
            if request.expanded_context else [])
        mandate = ('', _EXPERIMENTAL_IMPLEMENTATION_MANDATE) if request.model == f'rsi/{FRONTIER_CODING_MODEL}' else ()
        return '\n'.join([f'Workspace Git parent {request.parent}.', request.intervention, '', *scope,
                          '', *recovery, 'Frozen acceptance criteria', *request.acceptance,
                          *mandate, *rfi, *collaboration, *discovery,
                          f'For read-only verification use git status --short or {_INSPECT_DIFF}.',
                          'Independent testing runs after the attempt.'])
    return '\n'.join([request.intervention, '', *scope, '', *recovery,
                      'Acceptance criteria', *request.acceptance,
                      'Run the offline suite and summarize the result.'])


def _turn(sandbox: Sandbox, request: ImplementationRequest, prompt: str, run: CodingRun,
          env: dict[str, str], deadline: float, *, session: str | None = None, stop: Event | None = None) -> None:
    remaining = max(1, int(deadline - monotonic()))
    args = ['timeout', '--kill-after=1s', str(remaining), 'opencode', 'run', '--pure', '--agent',
            'build', '--format', 'json', '--model', request.model, '--title', 'RSI implementation']
    if session:
        args.extend(('--session', session))
    options = {'output_limit': 64 * 1024 * 1024} if request.expanded_context else {}
    command = sandbox.run(*args, '--', prompt, deadline=deadline, env=env, stop=stop, **options)
    run.commands.append(command)
    for line in command.output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        run.events.append(event)
        if isinstance(event.get('sessionID'), str) and event['sessionID'] not in run.sessions:
            run.sessions.append(event['sessionID'])


_DEVELOPMENT_ENDPOINT = '/development/v1/chat/completions'


@contextmanager
def _development_substitute(sandbox: Sandbox, deadline: float, complete: LiveCompletion, stop: Event | None):
    source = Path(__file__).with_name('loopback.py').read_text()
    with sandbox.exec('python', '-u', '-c', source, _DEVELOPMENT_ENDPOINT,
                      interactive=True, stderr=subprocess.DEVNULL) as relay:
        assert relay.stdin is not None and relay.stdout is not None
        messages = Pipe(relay.stdout, deadline, 64 * 1024 * 1024)
        integrity = []

        def serve() -> None:
            try:
                _serve_development(relay.stdin, messages, complete)
            except JournalIntegrityError as error:
                integrity.append(error)
                if stop is not None:
                    stop.set()

        worker = None
        try:
            port = int(messages.line())
            worker = Thread(target=serve, daemon=True)
            worker.start()
            yield f'http://127.0.0.1:{port}{_DEVELOPMENT_ENDPOINT}'
        finally:
            relay.kill()
            if worker is not None:
                worker.join(timeout=2)
            if integrity:
                raise integrity[0]


def _serve_development(stdin, messages: Pipe, complete: LiveCompletion) -> None:
    try:
        while line := messages.line(max_bytes=512 * 1024 + 1):
            status = 200
            try:
                _, payload = complete(json.loads(line), messages.deadline)
                body = payload.decode()
            except JournalIntegrityError:
                raise
            except (BudgetExceeded, ValueError, TypeError, AttributeError):
                status = 403
                body = '{"error":{"message":"Development inference authority unavailable"}}'
            response = {'status': status, 'content_type': 'application/json', 'body': body}
            write_input(stdin, json.dumps(response).encode() + b'\n', messages.deadline)
    except JournalIntegrityError:
        raise
    except (OutputLimit, TimeoutError, ValueError, OSError):
        return


@contextmanager
def _substitute(sandbox: Sandbox, model: str, fixtures: list[dict], limit: int,
                requests: list[dict], deadline: float, live: LiveCompletion | None, stop: Event | None,
                *, progress: CodingProgress | EnforcedCodingProgress | NativeCodingAuthority | None = None,
                observe_workspace: Callable[[], str | None] | None = None):
    source = Path(__file__).with_name('loopback.py').read_text()
    with sandbox.exec('python', '-u', '-c', source, interactive=True, stderr=subprocess.DEVNULL) as relay:
        assert relay.stdin is not None and relay.stdout is not None
        limit_bytes = 32 * 1024 * 1024 if isinstance(progress, NativeCodingAuthority) else 16 * 1024 * 1024
        if isinstance(progress, NativeCodingAuthority) and progress.expanded_context:
            limit_bytes = (progress.remaining + 16) * 512 * 1024
        messages = Pipe(relay.stdout, deadline, limit_bytes)
        worker = None
        try:
            port = int(messages.line())
            worker = Thread(target=_serve, args=(relay.stdin, messages, model, fixtures, limit, requests, live, stop, progress),
                            kwargs={'observe_workspace': observe_workspace}, daemon=True)
            worker.start()
            yield port
        finally:
            relay.kill()
            if worker is not None:
                worker.join(timeout=2)


def _serve(stdin, messages: Pipe, model: str, fixtures: list[dict], limit: int,
           requests: list[dict], live: LiveCompletion | None, stop: Event | None,
           progress: CodingProgress | EnforcedCodingProgress | NativeCodingAuthority | None = None, *,
           observe_workspace: Callable[[], str | None] | None = None) -> None:
    expanded = isinstance(progress, NativeCodingAuthority) and progress.expanded_context
    recovering = False
    try:
        while line := (messages.line(max_bytes=512 * 1024 + 1) if expanded else messages.line()):
            original = json.loads(line)
            step = None
            byte_recovery = recovering and model == FRONTIER_CODING_MODEL
            try:
                if isinstance(progress, EnforcedCodingProgress):
                    assert observe_workspace is not None
                    body, step = progress.prepare(original, observe_workspace())
                    if step['phase'] == 'local_compact':
                        requests.append({'body': original, 'permitted': True, 'progress': step})
                        summary = ('The exact frozen implementation brief accompanies the next request. '
                                   'Continue with the localized edit or verify the actual workspace diff.')
                        _send(stdin, messages, 200, _stream({'content': summary}, model, len(requests)))
                        continue
                elif isinstance(progress, NativeCodingAuthority):
                    body = progress.prepare(original, byte_recovery=byte_recovery)
                else:
                    body = progress.prepare(original) if progress is not None else original
                if expanded:
                    frontier = model if model == FRONTIER_CODING_MODEL else None
                    candidate = {**body, 'model': frontier or 'deepseek-v4-pro'}
                    constrained_request('coding', candidate, 'native-v1', expanded_context=True, coding_model=frontier)
                if live is not None:
                    attempt, payload = live(body, messages.deadline)
                else:
                    index = sum(row.get('progress', {}).get('phase') != 'local_compact' for row in requests)
                    if index >= min(limit, len(fixtures)) or body.get('model') != model:
                        requests.append({'body': body, 'permitted': False})
                        _send(stdin, messages, 403, '{"error":{"message":"Fixture authorization unavailable"}}')
                        continue
                    payload = _stream(fixtures[index], model, index).encode()
            except CodingContextOverflow as error:
                assert isinstance(progress, NativeCodingAuthority) and expanded
                progress.remaining += 1
                denial = {'body': original, 'permitted': False, 'denial': str(error),
                          'context_overflow': True, 'research_note': progress.research_note}
                if byte_recovery:
                    denial['byte_recovery'] = True
                requests.append(denial)
                if recovering:
                    if byte_recovery:
                        _send(stdin, messages, 400, json.dumps({'error': {
                            'code': 'serialized_request_too_large',
                            'message': 'The compacted request is still too large for the relay. '
                                       'Use smaller file ranges and concise tool output when retrying.',
                        }}))
                    if stop is not None:
                        stop.set()
                    return
                recovering = True
                message = ('The request exceeded the maximum context length before dispatch. '
                           'Compact once, then use the retained summary and focused file ranges.'
                           if model == FRONTIER_CODING_MODEL else
                           'The request exceeded the maximum context length before dispatch. Compact and resume.')
                _send(stdin, messages, 413, json.dumps({'error': {'code': 'context_length_exceeded', 'message': message}}))
                continue
            except (BudgetExceeded, ValueError) as error:
                reason = str(error) if isinstance(error, BudgetExceeded) else type(error).__name__
                requests.append({'body': original, 'permitted': False, 'denial': reason})
                if stop is not None:
                    stop.set()
                else:
                    _send(stdin, messages, 403, '{"error":{"message":"Coding authority unavailable"}}')
                return

            if body.get('tools') or model != FRONTIER_CODING_MODEL:
                recovering = False
            row = {'body': original if live is not None else body, 'permitted': True}
            if byte_recovery:
                row['byte_recovery'] = True
            if isinstance(progress, NativeCodingAuthority) and progress.expanded_context:
                row['research_note'] = progress.research_note
            if live is not None:
                row['attempt'] = attempt
            requests.append(row)
            if step is not None:
                row['progress'] = step
                try:
                    payload, blocked = enforce_tools(payload, body['tools'], step['phase'])
                except (ValueError, KeyError, TypeError):
                    step['delivery_failed'] = True
                    if stop is not None:
                        stop.set()
                    _send(stdin, messages, 403, '{"error":{"message":"Invalid coding completion"}}')
                    return
                step['tool_action_blocked'] = blocked
            _send(stdin, messages, 200, payload.decode())
    except (OutputLimit, ValueError, OSError):
        return


def _send(stdin, messages: Pipe, status: int, payload: str) -> None:
    content_type = 'text/event-stream' if status == 200 else 'application/json'
    response = {'status': status, 'content_type': content_type, 'body': payload}
    write_input(stdin, json.dumps(response).encode() + b'\n', messages.deadline)


def _stream(message: dict, model: str, index: int) -> str:
    calls = message.get('tool_calls', [])
    delta = {'role': 'assistant', 'content': message.get('content')}
    if calls:
        delta['tool_calls'] = [
            {'index': number, 'id': f'call_{index}_{number}', 'type': 'function',
             'function': {'name': item['name'], 'arguments': json.dumps(item['arguments'])}}
            for number, item in enumerate(calls)
        ]
    head = {'id': f'fixture_{index}', 'created': 1, 'object': 'chat.completion.chunk', 'model': model}
    frames = [
        {**head, 'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]},
        {**head, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls' if calls else 'stop'}],
         'usage': {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120}},
    ]
    return ''.join(f'data: {json.dumps(frame)}\n\n' for frame in frames) + 'data: [DONE]\n\n'
