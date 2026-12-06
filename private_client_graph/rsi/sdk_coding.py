"""Embed the Deep Agents SDK in one owner-bound coding attempt."""

from contextlib import nullcontext
from dataclasses import replace
from importlib.metadata import version
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, time_ns
from uuid import uuid4

import httpx
from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, FilesystemBackend
from deepagents.backends.protocol import ReadResult
from deepagents.middleware.summarization import SummarizationMiddleware
from langchain.agents.middleware import TodoListMiddleware, wrap_model_call, wrap_tool_call
from langchain_core.runnables import RunnableConfig
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.tools import tool
from langchain_deepseek import ChatDeepSeek
from langgraph.checkpoint.memory import InMemorySaver
from langsmith import tracing_context
from openai import OpenAIError
from pydantic import Field, SecretStr
from typing import Annotated

from private_client_graph.research.artifacts import BudgetExceeded
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError

from .contracts import ArchitectureFinding, DISCOVERY_CODING_GUIDANCE, ImplementationRequest, ImplementationRfi
from .deepseek_relay import URL, CodingContextOverflow, constrained_request
from .opencode import CodingRun, LiveCompletion, _stream, _workspace_revision
from .rfi import AskResearch
from .sandbox import Sandbox
from .scope import APPLICATION_TEST_GUIDANCE
from .sdk_workspace import SdkWorkspace

_SUMMARY_TRIGGER = 9_000
_SUMMARY_KEEP = 3_000
_EXPANDED_SUMMARY_TRIGGER = 27_000
_EXPANDED_SUMMARY_KEEP = 6_000
_HISTORY_PAGE_BYTES = 10_000
_READS = {'ls', 'glob', 'grep', 'read_file'}
_WRITES = {'edit_file', 'write_file'}
_REMOVE_TEST = 'remove_development_test'
SDK_TOOLS = _READS | _WRITES | {'write_todos', 'verify_workspace', 'report_blocker', 'request_information'}


def run_deep_agents(sandbox: Sandbox, request: ImplementationRequest, fixtures: list[dict],
                    deadline: float, live: LiveCompletion | None, *, ask_research: AskResearch | None = None) -> CodingRun:
    if version('deepagents') != '0.7.20':
        raise ValueError('The approved Deep Agents runtime is 0.7.20')
    run = CodingRun([], [], [uuid4().hex], [])
    session = _Session(sandbox, request, fixtures, deadline, live, run)
    with TemporaryDirectory(prefix='rsi-sdk-context-') as scratch, tracing_context(enabled=False):
        try:
            session.run_agent(Path(scratch), ask_research)
        except (BudgetExceeded, OpenAIError, OSError, ValueError) as error:
            if isinstance(error, JournalIntegrityError):
                raise
            if session.integrity_error is not None:
                raise session.integrity_error from error
            category = 'request_limit_reached' if session.exhausted else type(error).__name__
            run.events.append({'type': 'error', 'category': category})
        if session.integrity_error is not None:
            raise session.integrity_error
    return run


class _HistoryBackend(FilesystemBackend):
    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        page = super().read(file_path, offset, min(160, limit))
        if page.file_data is None or page.file_data.get('encoding') != 'utf-8':
            return page
        lines = page.file_data['content'].splitlines(keepends=True)
        size = 0
        for index, line in enumerate(lines):
            size += len(line.encode())
            if size <= _HISTORY_PAGE_BYTES:
                continue
            if not index:
                content = line.encode()[:_HISTORY_PAGE_BYTES].decode(errors='ignore') + '\n[Long line abbreviated]'
                index = 1
            else:
                content = ''.join(lines[:index])
            start = page.start_line or offset + 1
            end = start + index - 1
            return replace(page, file_data={**page.file_data, 'content': content}, end_line=end,
                           next_offset=end if page.total_lines is None or end < page.total_lines else None)
        return page


class _Session:
    def __init__(self, sandbox: Sandbox, request: ImplementationRequest, fixtures: list[dict],
                 deadline: float, live: LiveCompletion | None, run: CodingRun):
        self.sandbox = sandbox
        self.request = request
        self.workspace = SdkWorkspace(sandbox, request, deadline)
        self.fixtures = fixtures
        self.deadline = deadline
        self.live = live
        self.run = run
        assert request.coding_request_limit is not None
        self.limit = request.coding_request_limit if live else min(
            request.coding_request_limit, request.resources.substituted_calls, len(fixtures))
        self.stopped = False
        self.integrity_error: JournalIntegrityError | None = None
        self.exhausted = False
        self.revision: str | None = None
        self.verified_revision: str | None = None
        self.research_note = ''
        self.recovering_context = False

    def run_agent(self, scratch: Path, ask_research: AskResearch | None) -> None:
        backend_type = _HistoryBackend if self.request.expanded_context else FilesystemBackend
        backend = CompositeBackend(default=backend_type(scratch, virtual_mode=True),
                                   routes={'/workspace/': self.workspace})
        transport = httpx.MockTransport(self._complete)
        with httpx.Client(transport=transport, trust_env=False) as client:
            model = ChatDeepSeek(model='deepseek-v4-pro', api_key=SecretStr('ledger-only'),
                                 base_url='https://api.deepseek.com', streaming=True,
                                 stream_usage=True, max_retries=0, http_client=client,
                                 http_async_client=httpx.AsyncClient(transport=_SyncOnlyTransport(), trust_env=False))
            expanded = self.request.expanded_context
            trigger = _EXPANDED_SUMMARY_TRIGGER if expanded else _SUMMARY_TRIGGER
            keep = _EXPANDED_SUMMARY_KEEP if expanded else _SUMMARY_KEEP
            summarization = SummarizationMiddleware(
                model=model, backend=backend, trigger=('tokens', trigger),
                keep=('tokens', keep), trim_tokens_to_summarize=10_000 if expanded else 6_000)
            checkpointer = InMemorySaver() if self.request.research_feedback else False
            agent = create_deep_agent(model=model, backend=backend, tools=self._tools(),
                                      system_prompt=_brief(self.request), checkpointer=checkpointer,
                                      middleware=[TodoListMiddleware(), summarization,
                                                  self._model_policy(), self._execution_policy()])
            config: RunnableConfig = {'recursion_limit': self.limit * 4 + 16,
                      'configurable': {'thread_id': self.run.sessions[0]}}
            prompt = ('Investigate the draft and report architectural findings.' if self.request.investigation
                      else 'Implement the frozen objective above.')
            unanswered = None
            while True:
                result = agent.invoke({'messages': [HumanMessage(content=prompt)]}, config)
                if self.run.rfi is None:
                    self.run.rfi = unanswered
                    break
                if ask_research is None or monotonic() >= self.deadline:
                    break
                decision = ask_research(self.run.rfi)
                if decision is None or not decision.resumes_implementation or monotonic() >= self.deadline:
                    break
                prompt = decision.coding_message()
                if expanded:
                    self.research_note = prompt
                unanswered = self.run.rfi if decision.disposition == 'investigate' else None
                self.run.rfi = None
            answer = result['messages'][-1].text
            if answer:
                self.run.events.append({'type': 'text', 'part': {'text': answer}})

    def _model_policy(self):
        @wrap_model_call
        def offer_tools(request, handler):
            permitted = _READS | {'request_information', 'report_blocker'} if self.request.investigation else self.tools_allowed
            tools = [item for item in request.tools if getattr(item, 'name', None) in permitted]
            return handler(request.override(tools=tools))
        return offer_tools

    def _execution_policy(self):
        @wrap_tool_call
        def guard_tool(request, handler):
            call = request.tool_call
            guard = nullcontext() if call['name'] in _READS else self.workspace.lock
            with guard:
                started_ms = time_ns() // 1_000_000
                denial = self._denial(call)
                if denial:
                    self.run.events.append({'type': 'tool_denied', 'timestamp': started_ms,
                                            'tool': call['name'], 'reason': denial})
                    return ToolMessage(content=denial, name=call['name'], status='error', tool_call_id=call['id'])
                result = handler(request)
                self.run.events.append({
                    'type': 'tool_use', 'timestamp': started_ms,
                    'part': {'tool': call['name'], 'callID': call['id'],
                             'state': {'input': call['args'], 'status': getattr(result, 'status', 'success')}},
                })
                if call['name'] in _WRITES | {_REMOVE_TEST}:
                    self.revision = _workspace_revision(self.sandbox, self.request, self.deadline)
                    self.run.events.append({'type': 'workspace', 'timestamp': time_ns() // 1_000_000,
                                            'revision': self.revision})
                return result
        return guard_tool

    def _denial(self, call: dict) -> str | None:
        name = call['name']
        if self.stopped or monotonic() >= self.deadline:
            return 'Coding authority is closed.'
        if self.run.blocker is not None:
            return 'The blocker has been recorded. Finish the attempt.'
        if self.request.investigation and name not in _READS | {'request_information', 'report_blocker'}:
            return 'Architecture investigation has read-only workspace authority.'
        if name not in self.tools_allowed:
            return 'Use the listed file, planning or verification tools, or report a concrete blocker.'
        if name in _WRITES | {_REMOVE_TEST} and not call['args'].get('file_path', '').startswith('/workspace/'):
            return 'Use an allowed file path under /workspace/.'
        return None

    @property
    def tools_allowed(self) -> set[str]:
        return SDK_TOOLS | {_REMOVE_TEST} if self.request.application_test_edits else SDK_TOOLS

    def _tools(self):
        @tool
        def verify_workspace() -> str:
            """Inspect the actual changed application files against the immutable parent."""
            self.revision = _workspace_revision(self.sandbox, self.request, self.deadline)
            self.verified_revision = self.revision
            if not self.revision:
                return 'No scoped edit is present. Implement a faithful change or report what blocks it.'
            self.run.events.append({'type': 'workspace_verified', 'revision': self.revision})
            return f'Observed scoped workspace revision {self.revision}. Independent tests run after sealing.'

        @tool(return_direct=True)
        def report_blocker(reason: Annotated[str, Field(min_length=1, max_length=2000)]) -> str:
            """Record a concrete missing prerequisite or scientifically infeasible implementation."""
            if not reason.strip():
                return 'Supply a concrete reason the frozen objective cannot be implemented.'
            self.run.blocker = reason.strip()
            return 'Blocker recorded. Finish the attempt.'

        @tool(return_direct=True)
        def request_information(rfi: ImplementationRfi) -> str:
            """Ask the research team about an ambiguous or infeasible requirement using repository-relative code references."""
            if self.run.rfi is None:
                self.run.rfi = rfi
            return 'The request for information is recorded.'

        @tool('request_information', return_direct=True)
        def report_architecture(rfi: ArchitectureFinding) -> str:
            """Report architectural findings and their repository-relative supporting code references."""
            if self.run.architecture_finding is None:
                self.run.architecture_finding = rfi
            return 'The architecture finding is recorded.'

        @tool
        def remove_development_test(file_path: str) -> str:
            """Remove an allowed obsolete development test only when justified by the frozen intervention."""
            return self.workspace.remove_development_test(file_path.removeprefix('/workspace/'))

        tools = [verify_workspace, report_blocker]
        if self.request.application_test_edits:
            tools.append(remove_development_test)
        if self.request.investigation:
            tools.append(report_architecture)
        elif self.request.research_feedback:
            tools.append(request_information)
        return tools

    def _complete(self, http_request: httpx.Request) -> httpx.Response:
        if http_request.method != 'POST' or str(http_request.url) != URL:
            raise ValueError('Expected only the approved DeepSeek coding endpoint')
        used = sum(row['permitted'] for row in self.run.requests)
        if self.stopped or monotonic() >= self.deadline or used >= self.limit:
            self.exhausted = not self.stopped and monotonic() < self.deadline
            raise BudgetExceeded('Coding request or deadline authority is exhausted')
        body = _text_packet(http_request.content)
        tools = body.get('tools', [])
        if any(item.get('function', {}).get('name') not in self.tools_allowed for item in tools):
            raise ValueError('The SDK attempted to advertise an unapproved coding tool')
        phase = 'coding' if tools else 'compact'
        if tools:
            self._add_progress(body, self.limit - used - 1)
        row = {'body': body, 'permitted': True, 'sdk_phase': phase, 'workspace_revision': self.revision}
        try:
            if self.request.expanded_context:
                constrained_request('coding', body, 'native-v1', expanded_context=True)
            if self.live is None:
                payload = _stream(self.fixtures[used], body['model'], used).encode()
            else:
                row['attempt'], payload = self.live(body, self.deadline)
        except CodingContextOverflow as error:
            row.update(permitted=False, denial=str(error), context_overflow=True)
            self.run.requests.append(row)
            if self.recovering_context:
                self.stopped = True
            self.recovering_context = True
            return httpx.Response(413, json={'error': {'message': 'maximum context length exceeded before dispatch',
                                                      'code': 'context_length_exceeded'}})
        except JournalIntegrityError as error:
            self.stopped = True
            self.integrity_error = error
            raise
        except BudgetExceeded as error:
            self.stopped = True
            row.update(permitted=False, denial=str(error))
            self.run.requests.append(row)
            raise
        self.recovering_context = False
        self.run.requests.append(row)
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=payload)

    def _add_progress(self, body: dict, remaining: int) -> None:
        self.revision = _workspace_revision(self.sandbox, self.request, self.deadline)
        status = f'Authorized coding requests after this request: {remaining}. '
        if self.research_note:
            status += self.research_note + '\n'
        if self.revision and self.revision == self.verified_revision:
            status += 'The current workspace change was verified.'
        elif self.revision:
            status += 'A scoped workspace change exists and has yet to be verified.'
        else:
            status += 'No scoped workspace change has been observed.'
        first = body['messages'][0]
        body['messages'][0] = {**first, 'content': first['content'] + '\n\n' + status}


class _SyncOnlyTransport(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise httpx.UnsupportedProtocol("The coding attempt uses the synchronous ledger transport")


def _brief(request: ImplementationRequest) -> str:
    discovery = f'\n{DISCOVERY_CODING_GUIDANCE}' if request.research_mode == 'architecture-discovery-v1' else ''
    if request.investigation:
        return ('Read-only architecture investigation. Examine code and tests for contradictions, unsupported causal '
                'assumptions, and interfaces that would have to change. Use request_information to report evidence, '
                'alternatives, or clarification needed. Set can_continue only when the draft is feasible and '
                'specific enough to implement. No workspace changes are authorized.\n'
                f'Draft: {request.intervention}\n'
                f'Acceptance: {chr(10).join(request.acceptance)}\n'
                f'Architectural question: {request.investigation_question}{discovery}')
    criteria = '\n'.join(request.acceptance)
    scope = ', '.join(request.allowed_paths) if request.allowed_paths else request.edit_scope or 'candidate application scope'
    feedback = ('Use request_information for ambiguity, architectural constraints, missing capabilities or '
                'suspected infeasibility that research should investigate. Use report_blocker for a terminal '
                'operational problem that clarification cannot address. ' if request.research_feedback else
                'Use report_blocker if the accepted intervention is infeasible or lacks a prerequisite. ')
    if request.expanded_context:
        feedback += ('Raise an RFI promptly when code contradicts an acceptance condition or invalidates an '
                     'architectural assumption. Retain the selected milestone plan in your native todos. ')
    recovery = f'\nTrusted feedback from the prior attempt: {request.recovery_feedback}' if request.recovery_feedback else ''
    test_guidance = f'{APPLICATION_TEST_GUIDANCE} ' if request.application_test_edits else ''
    return (f'Frozen implementation objective for Git parent {request.parent}:\n{request.intervention}\n\n'
            f'Frozen acceptance criteria:\n{criteria}\n\nModification scope: {scope}.{recovery}\n'
            'Use paths under /workspace/ for application files. Implement a '
            'faithful change. Use verify_workspace to inspect the tracked workspace difference. '
            f'{test_guidance}'
            f'{feedback}'
            f'Independent admission and Evaluation happen outside this coding session.{discovery}')


def _text_packet(content: bytes) -> dict:
    body = json.loads(content)
    for message in body['messages']:
        blocks = message.get('content')
        if isinstance(blocks, list):
            if any(not isinstance(block, dict) or block.get('type') != 'text'
                   or not isinstance(block.get('text'), str) for block in blocks):
                raise ValueError('The direct coding route supports only text messages')
            message['content'] = '\n\n'.join(block['text'] for block in blocks)
    return body
