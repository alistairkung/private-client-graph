"""Invoke the OpenCode CLI with an owner-supplied Chat Completions substitute."""
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from threading import Event, Thread
from time import monotonic
from typing import Any

from private_client_graph.research.artifacts import BudgetExceeded

from .coding_progress import CodingProgress
from .contracts import (
    CODING_COMPACTION_RESERVE, CODING_CONTEXT, CODING_CONTEXT_INPUT, CODING_OUTPUT,
    CodingProfile, ImplementationRequest, ProcessResult,
)
from .sandbox import OutputLimit, Pipe, Sandbox, write_input
from .scope import ENTRY, SOURCED_PROMPT


LiveCompletion = Callable[[dict, float], tuple[str, bytes]]


@dataclass
class CodingRun:
    commands: list[ProcessResult]
    events: list[dict[str, Any]]
    sessions: list[str]
    requests: list[dict[str, Any]]

    @property
    def succeeded(self) -> bool:
        return (bool(self.sessions) and all(command.exit_code == 0 for command in self.commands)
                and not any(event.get('type') == 'error' for event in self.events))

    @property
    def summary(self) -> str:
        return '\n'.join(event.get('part', {}).get('text', '')
                         for event in self.events if event.get('type') == 'text').strip()


def run_opencode(sandbox: Sandbox, request: ImplementationRequest, fixtures: list[dict],
                 deadline: float, live: LiveCompletion | None = None) -> CodingRun:
    run = CodingRun([], [], [], [])
    provider, model = request.model.split('/', 1)
    stop = Event() if live else None
    prompt = _prompt(request)
    progress = CodingProgress(prompt) if request.coding_profile == 'progress-v1' else None
    with _substitute(sandbox, model, fixtures, request.resources.substituted_calls,
                     run.requests, deadline, live, stop, progress=progress) as port:
        env = {'OPENCODE_CONFIG_CONTENT': json.dumps(_configuration(port, provider, model, request.coding_profile))}
        _turn(sandbox, request, prompt, run, env, deadline, stop=stop)
        if request.continuation and run.succeeded:
            _turn(sandbox, request, request.continuation, run, env, deadline, session=run.sessions[-1])
    return run


def _configuration(port: int, provider: str, model: str, profile: CodingProfile | None = None) -> dict:
    limits = {'context': 32768, 'output': 4096}
    options: dict[str, Any] = {}
    if profile:
        limits = {'context': CODING_CONTEXT, 'input': CODING_CONTEXT_INPUT, 'output': CODING_OUTPUT}
        options['compaction'] = {'auto': True, 'prune': True, 'reserved': CODING_COMPACTION_RESERVE}
    return {'enabled_providers': [provider], 'share': 'disabled', 'autoupdate': False,
            'agent': {'title': {'disable': True}, 'summary': {'disable': True}},
            'permission': {'*': 'allow', 'webfetch': 'deny', 'websearch': 'deny',
                           'external_directory': 'deny', **({'task': 'deny', 'skill': 'deny',
                                               'todowrite': 'deny', 'write': 'deny'} if provider == 'rsi' else {})},
            'provider': {provider: {'npm': '@ai-sdk/openai-compatible', 'name': 'Fixture',
                'options': {'baseURL': f'http://127.0.0.1:{port}/v1', 'apiKey': 'no-credential'},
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
    else:
        scope = ['You may refactor the candidate application and add or revise development tests.',
                 'Preserve protected semantics, authorization, accounting, research infrastructure, and runtime declarations.']
    recovery = (['Trusted feedback from the previous attempt. Correct this within the unchanged intervention.',
                 request.recovery_feedback, ''] if request.recovery_feedback else [])
    if request.coding_profile == 'progress-v1':
        return '\n'.join([
            f'Workspace Git parent {request.parent}. Evaluation run IDs and Case IDs are benchmark references.',
            request.intervention, '', *scope, '', *recovery,
            'Frozen acceptance criteria for downstream trusted Evaluation', *request.acceptance, '',
            'Implement the smallest faithful change in the owned application. Inspect only what is needed '
            'for a concrete edit. Prefer targeted file ranges and a focused offline test. The trusted '
            'runner will execute the required regression suite and the fixed-roster benchmark separately. '
            'Report a blocker if the intervention requires modifying a protected file or a missing capability.',
        ])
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
    command = sandbox.run(*args, '--', prompt, deadline=deadline, env=env, stop=stop)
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


@contextmanager
def _substitute(sandbox: Sandbox, model: str, fixtures: list[dict], limit: int,
                requests: list[dict], deadline: float, live: LiveCompletion | None, stop: Event | None,
                *, progress: CodingProgress | None = None):
    source = Path(__file__).with_name('loopback.py').read_text()
    with sandbox.exec('python', '-u', '-c', source, interactive=True, stderr=subprocess.DEVNULL) as relay:
        assert relay.stdin is not None and relay.stdout is not None
        messages = Pipe(relay.stdout, deadline, 16 * 1024 * 1024)
        worker = None
        try:
            port = int(messages.line())
            worker = Thread(target=_serve, args=(relay.stdin, messages, model, fixtures, limit, requests, live, stop, progress),
                            daemon=True)
            worker.start()
            yield port
        finally:
            relay.kill()
            if worker is not None:
                worker.join(timeout=2)


def _serve(stdin, messages: Pipe, model: str, fixtures: list[dict], limit: int,
           requests: list[dict], live: LiveCompletion | None, stop: Event | None,
           progress: CodingProgress | None = None) -> None:
    try:
        while line := messages.line():
            original = json.loads(line)
            body = progress.prepare(original) if progress is not None else original
            if live is not None:
                assert stop is not None
                try:
                    attempt, payload = live(body, messages.deadline)
                except (BudgetExceeded, ValueError) as error:
                    reason = str(error) if isinstance(error, BudgetExceeded) else type(error).__name__
                    requests.append({'body': original, 'permitted': False, 'denial': reason})
                    stop.set()
                    return
                requests.append({'body': original, 'permitted': True, 'attempt': attempt})
                response = {'status': 200, 'content_type': 'text/event-stream', 'body': payload.decode()}
                write_input(stdin, json.dumps(response).encode() + b'\n', messages.deadline)
                continue
            index = len(requests)
            permitted = index < min(limit, len(fixtures)) and body.get('model') == model
            requests.append({'body': body, 'permitted': permitted})
            if permitted:
                response = {'status': 200, 'content_type': 'text/event-stream',
                            'body': _stream(fixtures[index], model, index)}
            else:
                response = {'status': 403, 'content_type': 'application/json',
                            'body': '{"error":{"message":"Fixture authorization unavailable"}}'}
            write_input(stdin, json.dumps(response).encode() + b'\n', messages.deadline)
    except (OutputLimit, ValueError, OSError):
        return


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
