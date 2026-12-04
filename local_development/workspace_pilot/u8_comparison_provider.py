"""The four-slot shared spending boundary for the isolated U8 comparison."""
from collections.abc import Callable
from decimal import Decimal
import json
from pathlib import Path
from threading import Event
from time import monotonic

import httpx
from openai import APIConnectionError

from private_client_graph.research.artifacts import checksum, write_json_once
from private_client_graph.research.evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, exceeds_provider_limits
from private_client_graph.research.live_accounting import finish_external_attempt, reserve_external_attempt
from private_client_graph.research.provider import ModelRequest, ModelResponse, ModelSettings, invoke_deepseek

MODEL = 'deepseek-flash'
REVISION = 'DeepSeek-V4.1-Flash-1017'
SLOTS = ('extraction', 'graph_worker', 'evidence_worker', 'reconciliation')
PEAK_INPUT = Decimal('0.30')
PEAK_OUTPUT = Decimal('1.20')
PEAK_CACHED = Decimal('0.006')
MILLION = Decimal(1_000_000)
USD_PER_SLOT = (AGENT_INPUT_LIMIT * PEAK_INPUT + AGENT_OUTPUT_LIMIT * PEAK_OUTPUT) / MILLION
USD_CEILING = Decimal('1.30')
MAX_REQUEST_BYTES = 991_808


class ComparisonRefused(ValueError):
    """A safe refusal before transport or adjudication."""


def eligible_response(response: ModelResponse) -> bool:
    usage = response.usage
    totals_present = all(value is not None for value in (usage.input_tokens, usage.output_tokens, usage.cached_tokens))
    if (response.returned_model not in (MODEL, REVISION) or not totals_present
            or exceeds_provider_limits(usage, AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT)):
        return False
    finish = response.raw_response.get('response_metadata', {}).get('finish_reason')
    return finish in ('stop', 'tool_calls') and response.error_type is None and response.payload is not None


def _require_wire(wire: httpx.Request, stage: str) -> None:
    url = wire.url
    if (wire.method != 'POST' or url.scheme != 'https' or url.host != 'api.deepseek.com'
            or url.port not in (None, 443) or url.path not in ('/chat/completions', '/v1/chat/completions')
            or url.query or len(wire.content) > MAX_REQUEST_BYTES):
        raise ComparisonRefused('Unexpected provider destination or size')
    timeouts = wire.extensions.get('timeout', {})
    if set(timeouts) != {'connect', 'read', 'write', 'pool'} or any(value != 90 for value in timeouts.values()):
        raise ComparisonRefused('Unexpected provider request timeout')
    payload = json.loads(wire.content)
    tools = payload.get('tools', [])
    if (payload.get('model') != MODEL or payload.get('max_tokens') != AGENT_OUTPUT_LIMIT
            or payload.get('thinking') != {'type': 'disabled'} or payload.get('n', 1) != 1
            or payload.get('stream') is True or payload.get('parallel_tool_calls') is True or set(payload) - {
                'model', 'messages', 'max_tokens', 'thinking', 'n', 'stream', 'temperature',
                'tools', 'tool_choice', 'response_format', 'parallel_tool_calls'
            }):
        raise ComparisonRefused('Unexpected model settings or request fields')
    if any(message.get('role') not in ('system', 'user') or not isinstance(message.get('content'), str)
           for message in payload['messages']):
        raise ComparisonRefused('Expected documentary text with no external file or tool messages')
    if stage == 'reconciliation':
        if tools or payload.get('response_format') != {'type': 'json_object'}:
            raise ComparisonRefused('Expected JSON-only Reconciliation')
    else:
        expected = 'SourcedExtractionResult' if stage == 'extraction' else 'WorkerOutput'
        if (len(tools) != 1 or tools[0].get('type') != 'function'
                or tools[0].get('function', {}).get('name') != expected):
            raise ComparisonRefused('Expected the frozen structured response schema')


class ComparisonProvider:
    def __init__(self, task_root: Path, authority: dict, api_key: str,
                 *, substitute: Callable[[ModelRequest, httpx.Request], httpx.Response] | None):
        expected = 'u8-comparison-substituted ' if substitute is not None else 'u8-comparison-paid '
        if (not authority['purpose'].startswith(expected) or authority['task_cap'] != len(SLOTS)
                or authority['invocation_cap'] != len(SLOTS) or USD_PER_SLOT * len(SLOTS) > USD_CEILING):
            raise ComparisonRefused('Comparison authority or spending limits differ')
        self.root = task_root
        self.approval = authority['authorization']
        self.api_key = api_key
        self.substitute = substitute
        self.stop = Event()

    def __call__(self, request: ModelRequest, *, max_output_tokens: int) -> ModelResponse:
        stage = request.stage
        if stage not in SLOTS or request.settings != ModelSettings() or max_output_tokens != AGENT_OUTPUT_LIMIT:
            raise ComparisonRefused('Attempt does not belong to the frozen comparison')
        started = monotonic()
        reserved = False
        def admit(wire: httpx.Request) -> None:
            nonlocal reserved
            if self.stop.is_set() or reserved:
                raise ComparisonRefused('Comparison stopped or duplicate wire attempt')
            _require_wire(wire, stage)
            if not reserve_external_attempt(self.root, authorization=self.approval, attempt_id=stage,
                                            request_sha256=checksum(wire.content)):
                raise ComparisonRefused('Comparison slot is already reserved')
            reserved = True

        transport = None
        if self.substitute is not None:
            substitute = self.substitute
            transport = httpx.MockTransport(lambda wire: substitute(request, wire))
        try:
            with httpx.Client(transport=transport, trust_env=False, timeout=90, follow_redirects=False,
                              event_hooks={'request': [admit]}) as http:
                response = invoke_deepseek(request, api_key=self.api_key, http_client=http,
                                           max_output_tokens=max_output_tokens)
        except Exception as error:
            self.stop.set()
            if not reserved:
                raise ComparisonRefused('No authorized provider wire was dispatched') from None
            uncertain = isinstance(error, (APIConnectionError, TimeoutError, ConnectionError))
            finish_external_attempt(self.root, authorization=self.approval, attempt_id=stage,
                                    outcome='uncertain' if uncertain else 'failed',
                                    error_type=type(error).__name__)
            if uncertain:
                raise TimeoutError('Provider outcome unknown') from None
            raise ComparisonRefused('Provider call failed') from None

        valid = eligible_response(response)
        if not valid:
            self.stop.set()
        path = self.root / 'responses' / f'{stage}.json'
        write_json_once(path, {
            'elapsed_seconds': monotonic() - started, 'response': response.model_dump(mode='json'),
            'maximum_reserved_usd': str(USD_PER_SLOT), 'eligible': valid,
        })
        finish_external_attempt(self.root, authorization=self.approval, attempt_id=stage,
                                outcome='completed' if valid else 'failed', usage=response.usage,
                                returned_model=response.returned_model, artifact_sha256=checksum(path.read_bytes()),
                                error_type=None if valid else 'ResponseIneligible')
        if not valid:
            raise ComparisonRefused('Provider response is ineligible')
        return response
