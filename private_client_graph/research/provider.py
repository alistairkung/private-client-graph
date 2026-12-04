"""Single-call DeepSeek boundary. No retries, truth access or live defaults."""
import json
from collections.abc import Mapping
from hashlib import sha256
from typing import Any, Literal

import httpx
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_deepseek import ChatDeepSeek
from langsmith import tracing_context
from openai import LengthFinishReasonError
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from private_client_graph.extraction import (ExtractorVersion, extraction_messages, build_relationship_extraction_chain,
    sourced_extraction_messages, build_sourced_relationship_extraction_chain)
from private_client_graph.extraction.retrieved_reconciliation import RETRIEVED_HYBRID_PROMPT, RetrievedReconciliationPacket
from private_client_graph.extraction.parallel_discovery import (
    WORKER_ROLES, WorkerOutput, WorkerPromptVersion, WorkerRole, worker_messages,
)
from private_client_graph.extraction.final_supported_relationships import (
    FINAL_SUPPORTED_PROMPT, FinalSupportedResponse, final_supported_prompt_for_commitment,
)
from private_client_graph.extraction.reasoned_reconciliation import (
    RECONCILIATION_PROMPT, ReconciliationPacket, ReconciliationResult, reconciliation_messages,
)
from private_client_graph.extraction.evidence_completeness import (
    COMPLETENESS_OUTPUT_LIMIT, COMPLETENESS_PROMPT, COMPLETENESS_SEARCH_PROMPT, completeness_selection_prompt,
    CompletenessPacket, CompletenessResponse, CompletenessSearchPacket, CompletenessSearchResponse, CompletenessSelection,
)
from private_client_graph.extraction.reflector import ReflectionPacket
from private_client_graph.extraction.reflector_exact_edge import reflection_prompt_for_version, reflection_schema_for_version
from private_client_graph.extraction.evidence_recovery import (
    RecoveryPlanningPacket, RecoveryPlanningResponse, RecoveryReassessmentPacket, RecoveryReassessmentResponse,
    RecoveryPlanningVersion, RecoveryReassessmentVersion, recovery_planning_messages, recovery_reassessment_messages,
)
from private_client_graph.models.source import Source
from private_client_graph.models import ExtractionResult
from private_client_graph.resolution import EndpointEdits, ResolutionRequest, resolution_messages

from .digests import value_digest

REFLECTOR_BASE_URL = 'https://api.deepseek.com/v1'
RecoveryStage = Literal['recovery_planning', 'recovery_reassessment']
RECOVERY_STAGES: tuple[RecoveryStage, RecoveryStage] = ('recovery_planning', 'recovery_reassessment')
RECOVERY_INPUT_LIMIT = 32_768
RECOVERY_OUTPUT_LIMIT = 2_048


class ModelSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = "deepseek-flash"
    timeout_seconds: float = Field(default=90, gt=0)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_retries: Literal[0] = 0
    thinking: Literal["disabled"] = "disabled"


class TokenUsage(BaseModel):
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cached_tokens: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def cache_is_subset(self) -> "TokenUsage":
        if self.cached_tokens is not None and self.input_tokens is not None:
            if self.cached_tokens > self.input_tokens:
                raise ValueError("Cached tokens cannot exceed input tokens")
        return self


COMPLETENESS_STAGES = ('completeness', 'completeness_search', 'completeness_selection')


class ModelRequest(BaseModel):
    stage: Literal["extraction", "resolution", "reconciliation", "reflection", "completeness", "completeness_search", "completeness_selection"] | WorkerRole | RecoveryStage
    source: str
    sources: list[Source] | None = None
    extraction: ExtractionResult | None = None
    settings: ModelSettings
    reconciliation: ReconciliationPacket | None = Field(default=None, exclude_if=lambda value: value is None)
    retrieved_reconciliation: RetrievedReconciliationPacket | None = Field(
        default=None, exclude_if=lambda value: value is None)
    reflection: ReflectionPacket | None = Field(default=None, exclude_if=lambda value: value is None)
    completeness_search: CompletenessSearchPacket | None = Field(default=None, exclude_if=lambda value: value is None)
    completeness_selection: CompletenessSelection | None = Field(default=None, exclude_if=lambda value: value is None)
    completeness_selection_version: int = Field(default=1, ge=1, le=3, exclude_if=lambda value: value == 1)
    completeness: CompletenessPacket | None = Field(default=None, exclude_if=lambda value: value is None)
    reflection_version: int = Field(default=1, ge=1, le=3, exclude_if=lambda value: value == 1)
    recovery_planning: RecoveryPlanningPacket | None = Field(default=None, exclude_if=lambda value: value is None)
    recovery_planning_version: RecoveryPlanningVersion = Field(default=1, exclude_if=lambda value: value == 1)
    recovery_reassessment: RecoveryReassessmentPacket | None = Field(default=None, exclude_if=lambda value: value is None)
    recovery_reassessment_version: RecoveryReassessmentVersion = Field(default=1, exclude_if=lambda value: value == 1)
    hybrid_reconciliation: bool = Field(default=False, exclude_if=lambda value: not value)
    # Preserve the on-disk request shape of existing v1 receipts.
    extractor_version: ExtractorVersion = Field(default='v1', exclude_if=lambda value: value == 'v1')
    worker_prompt_version: WorkerPromptVersion = Field(default='research-v1',
                                                       exclude_if=lambda value: value == 'research-v1')

    @model_validator(mode="after")
    def stage_input(self) -> "ModelRequest":
        if ((self.stage == 'recovery_planning') != (self.recovery_planning is not None)
                or (self.stage == 'recovery_reassessment') != (self.recovery_reassessment is not None)):
            raise ValueError('Recovery requests require exactly their scoped stage packet')
        if self.recovery_planning_version != 1 and self.recovery_planning is None:
            raise ValueError('Only planning requests can specify a recovery planning version')
        if self.recovery_reassessment_version != 1 and self.recovery_reassessment is None:
            raise ValueError('Only reassessment requests can specify a recovery reassessment version')
        if self.stage in RECOVERY_STAGES and (self.source or self.sources is not None):
            raise ValueError('Recovery requests use only their relationship-scoped packet')
        packets = {'completeness': self.completeness, 'completeness_search': self.completeness_search,
                   'completeness_selection': self.completeness_selection}
        if any((self.stage == stage) != (packet is not None) for stage, packet in packets.items()):
            raise ValueError('Completeness stages require their exact packet')
        if self.completeness_selection_version != 1 and self.completeness_selection is None:
            raise ValueError('Only completeness selection requests can specify a selector version')
        if self.stage in packets and (self.source or self.sources is not None or self.extraction is not None):
            raise ValueError('Completeness input must come from its stage packet')
        reconciliation_count = int(self.reconciliation is not None) + int(self.retrieved_reconciliation is not None)
        if reconciliation_count != int(self.stage == 'reconciliation'):
            raise ValueError('Reconciliation requires exactly one frozen adjudication packet')
        if self.retrieved_reconciliation is not None and not self.hybrid_reconciliation:
            raise ValueError('Retrieved reconciliation requires the Hybrid response contract')
        if (self.stage == 'reflection') != (self.reflection is not None):
            raise ValueError('Only reflection requests require a frozen parent graph packet')
        if self.stage != 'reflection' and self.reflection_version != 1:
            raise ValueError('Only reflection requests can specify a Reflector contract version')
        if self.hybrid_reconciliation and self.stage != 'reconciliation':
            raise ValueError('The Hybrid contract requires a reconciliation request')
        if self.stage == 'reconciliation' and (self.source or self.sources is not None):
            raise ValueError('Reconciliation Sources must come from its packet')
        if self.stage == 'reflection' and (self.source or self.sources is not None):
            raise ValueError('Reflection Sources must come from its packet')
        if self.extractor_version == 'v2' and self.sources is None:
            raise ValueError('Extractor v2 requires a Source-aware extraction request')
        if self.worker_prompt_version != 'research-v1' and self.stage not in WORKER_ROLES:
            raise ValueError('Only discovery worker requests can specify a worker prompt version')
        if self.stage in WORKER_ROLES:
            if not self.sources or self.source or self.extractor_version != 'v1':
                raise ValueError('Worker requests require only the ordered Sources')
        elif self.sources is not None and self.stage != 'extraction':
            raise ValueError('Source-aware requests support extraction and discovery workers only')
        if (self.stage == "resolution") != (self.extraction is not None):
            raise ValueError("Only resolution requests require extraction input")
        return self


def extraction_model_request(source: str, settings: ModelSettings, *, sources: list[Source] | None = None,
                             version: ExtractorVersion = 'v1') -> ModelRequest:
    return ModelRequest(stage='extraction', source=source, sources=sources, settings=settings, extractor_version=version)


def resolution_model_request(request: ResolutionRequest, settings: ModelSettings) -> ModelRequest:
    return ModelRequest(stage='resolution', source=request.source, extraction=request.extraction, settings=settings)


class ModelResponse(BaseModel):
    payload: dict[str, Any] | None = None
    raw_response: dict[str, Any] = Field(default_factory=dict)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    returned_model: str | None = None
    error_type: str | None = None


_SAFE_RESPONSE_METADATA = {
    "finish_reason",
    "id",
    "model_name",
    "system_fingerprint",
}


def request_messages(request: ModelRequest) -> list[tuple[str, str]]:
    if request.recovery_planning is not None:
        return recovery_planning_messages(request.recovery_planning, version=request.recovery_planning_version)
    if request.recovery_reassessment is not None:
        return recovery_reassessment_messages(request.recovery_reassessment, version=request.recovery_reassessment_version)
    if request.stage == "extraction":
        if request.sources is not None:
            return sourced_extraction_messages(request.sources, version=request.extractor_version)
        return extraction_messages(request.source)
    if request.stage in WORKER_ROLES:
        assert request.sources is not None
        return worker_messages(request.stage, request.sources, version=request.worker_prompt_version)
    if request.completeness_search is not None:
        return [('system', COMPLETENESS_SEARCH_PROMPT), ('human', request.completeness_search.model_dump_json())]
    if request.completeness_selection is not None:
        return [('system', completeness_selection_prompt(request.completeness_selection_version)),
                ('human', request.completeness_selection.model_dump_json())]
    if request.completeness is not None:
        return [('system', COMPLETENESS_PROMPT), ('human', request.completeness.model_dump_json())]
    if request.reflection is not None:
        return [('system', reflection_prompt_for_version(request.reflection_version)),
                ('human', request.reflection.model_dump_json())]
    if request.retrieved_reconciliation is not None:
        return [('system', RETRIEVED_HYBRID_PROMPT),
                ('human', request.retrieved_reconciliation.model_dump_json(exclude={'version'}))]
    if request.reconciliation is not None:
        if request.hybrid_reconciliation:
            return [('system', FINAL_SUPPORTED_PROMPT), ('human', request.reconciliation.model_dump_json())]
        return reconciliation_messages(request.reconciliation)
    assert request.extraction is not None
    return resolution_messages(request.source, request.extraction)


def model_request_digest(request: ModelRequest) -> str:
    return value_digest({'request': request.model_dump(mode='json'), 'messages': request_messages(request)})


def json_request_envelope(request: ModelRequest) -> int:
    """Conservatively bound JSON-mode input with UTF-8 bytes and chat framing."""
    return sum(len(text.encode()) for _, text in request_messages(request)) + 512


def reconciliation_prompt(*, hybrid: bool, commitment: str | None = None, retrieved: bool = False) -> str:
    if retrieved:
        if not hybrid or (commitment is not None and commitment != sha256(RETRIEVED_HYBRID_PROMPT.encode()).hexdigest()):
            raise ValueError('Unrecognized frozen retrieved Hybrid prompt')
        return RETRIEVED_HYBRID_PROMPT
    if hybrid and commitment is not None:
        return final_supported_prompt_for_commitment(commitment)
    return FINAL_SUPPORTED_PROMPT if hybrid else RECONCILIATION_PROMPT


def recovery_response_schema(stage: RecoveryStage) -> type[BaseModel]:
    return RecoveryPlanningResponse if stage == 'recovery_planning' else RecoveryReassessmentResponse


def invoke_deepseek(request: ModelRequest, *, api_key: str,
                    http_client: httpx.Client | None = None, max_output_tokens: int | None = None) -> ModelResponse:
    """Preserve the message on parse failures; never persist exception text/headers."""
    if not api_key:
        raise ValueError("DeepSeek API key is required")
    settings = request.settings
    if request.stage in RECOVERY_STAGES:
        max_output_tokens = min(max_output_tokens or RECOVERY_OUTPUT_LIMIT, RECOVERY_OUTPUT_LIMIT)
    elif request.stage in COMPLETENESS_STAGES:
        max_output_tokens = min(max_output_tokens or COMPLETENESS_OUTPUT_LIMIT, COMPLETENESS_OUTPUT_LIMIT)
    elif request.stage in ('reconciliation', 'reflection'):
        from .evidence_stage import AGENT_OUTPUT_LIMIT
        max_output_tokens = min(max_output_tokens or AGENT_OUTPUT_LIMIT, AGENT_OUTPUT_LIMIT)
    transport: dict[str, Any] = ({'base_url': REFLECTOR_BASE_URL}
                                if request.stage in ('reflection', *COMPLETENESS_STAGES, *RECOVERY_STAGES) else {})
    llm = ChatDeepSeek(model=settings.model, api_key=SecretStr(api_key),
                      max_retries=0, timeout=settings.timeout_seconds,
                      temperature=settings.temperature, http_client=http_client,
                      max_tokens=max_output_tokens, extra_body={"thinking": {"type": "disabled"}}, **transport)
    result: dict[str, Any] | BaseModel
    with tracing_context(enabled=False):
        if request.stage in ('reconciliation', 'reflection', *COMPLETENESS_STAGES, *RECOVERY_STAGES):
            system, user = request_messages(request)
            try:
                message = llm.invoke([SystemMessage(content=system[1]), HumanMessage(content=user[1])],
                                     response_format={'type': 'json_object'})
            except LengthFinishReasonError as error:
                return _truncated_json_response(error, api_key)
            response_schema: type[BaseModel]
            if request.stage == 'completeness_search':
                response_schema = CompletenessSearchResponse
            elif request.stage in ('completeness', 'completeness_selection'):
                response_schema = CompletenessResponse
            elif request.stage in ('recovery_planning', 'recovery_reassessment'):
                response_schema = recovery_response_schema(request.stage)
            elif request.stage == 'reflection':
                response_schema = reflection_schema_for_version(request.reflection_version)
            else:
                response_schema = FinalSupportedResponse if request.hybrid_reconciliation else ReconciliationResult
            result = _reconciliation_json(message, response_schema)
        elif request.stage == "extraction":
            if request.sources is not None:
                chain = build_sourced_relationship_extraction_chain(
                    llm, include_raw=True, version=request.extractor_version)
                result = chain.invoke({'sources': request_messages(request)[1][1]})
            else:
                chain = build_relationship_extraction_chain(llm, include_raw=True)
                result = chain.invoke({"source": request.source})
        else:
            # Free-form source braces must never become prompt placeholders.
            messages = request_messages(request)
            prompt = ChatPromptTemplate.from_messages([
                SystemMessage(content=messages[0][1]), HumanMessage(content=messages[1][1])])
            schema = WorkerOutput if request.stage in WORKER_ROLES else EndpointEdits
            result = (prompt | llm.with_structured_output(schema, include_raw=True)).invoke({})
    if not isinstance(result, dict):
        raise TypeError("Expected a raw structured-output response")
    return _persistable_response(result, api_key)


def _truncated_json_response(error: LengthFinishReasonError, api_key: str) -> ModelResponse:
    # The SDK rejects length-limited JSON before LangChain can create its raw message.
    completion = error.completion
    usage = completion.usage
    response = ModelResponse(error_type=type(error).__name__, returned_model=completion.model,
        usage=TokenUsage(input_tokens=usage.prompt_tokens if usage else None,
                         output_tokens=usage.completion_tokens if usage else None,
                         cached_tokens=getattr(usage, 'prompt_cache_hit_tokens', None)),
        raw_response={'content': completion.choices[0].message.content if completion.choices else None,
                      'id': completion.id, 'response_metadata': {'finish_reason': 'length',
                          'model_name': completion.model, 'system_fingerprint': completion.system_fingerprint}})
    return ModelResponse.model_validate(_redact_sensitive(response.model_dump(), api_key))


def _reconciliation_json(message: AIMessage, schema: type[BaseModel]) -> dict[str, Any]:
    """Validate the original JSON without repairing truncated or repeated decisions."""
    try:
        if (message.response_metadata.get('finish_reason') not in (None, 'stop')
                or not isinstance(message.content, str) or message.tool_calls or message.invalid_tool_calls):
            raise ValueError('Expected a complete JSON reconciliation response')
        payload = json.loads(message.content, object_pairs_hook=_unique_json_object)
        return {'raw': message, 'parsed': schema.model_validate(payload)}
    except ValueError as error:
        return {'raw': message, 'parsing_error': error}


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate keys in reconciliation JSON')
    return result


def invoke_deepseek_json(system_prompt: str, user_prompt: str, *, settings: ModelSettings,
                         max_output_tokens: int, api_key: str, base_url: str,
                         http_client: httpx.Client | None = None) -> ModelResponse:
    """Send one bounded JSON request through the research DeepSeek transport."""
    if not api_key:
        raise ValueError("DeepSeek API key is required")
    llm = ChatDeepSeek(model=settings.model, api_key=SecretStr(api_key),
                      max_retries=0, timeout=settings.timeout_seconds,
                      temperature=settings.temperature, http_client=http_client,
                      base_url=base_url, max_tokens=max_output_tokens,
                      extra_body={"thinking": {"type": settings.thinking}})
    try:
        with tracing_context(enabled=False):
            message = llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
                                 response_format={"type": "json_object"})
    except LengthFinishReasonError as error:
        return _truncated_json_response(error, api_key)
    return _persistable_response({"raw": message}, api_key)


def _persistable_response(result: dict[str, Any], api_key: str) -> ModelResponse:
    """Build the allowlisted, credential-redacted artifact persisted by the runner."""
    message = result["raw"]
    if not isinstance(message, AIMessage):
        raise TypeError("Expected an AI message from the provider")
    parsed = result.get("parsed")
    metadata = message.response_metadata
    usage: Mapping[str, Any] = message.usage_metadata or {}
    response = {
        "payload": parsed.model_dump() if parsed is not None else None,
        "raw_response": _safe_raw_response(message),
        "returned_model": metadata.get("model_name"),
        "usage": TokenUsage(
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            cached_tokens=usage.get("input_token_details", {}).get("cache_read"),
        ),
        "error_type": (
            type(result["parsing_error"]).__name__
            if result.get("parsing_error") else None
        ),
    }
    return ModelResponse.model_validate(_redact_sensitive(response, api_key))


def _safe_raw_response(message: AIMessage) -> dict[str, Any]:
    """Keep useful provider output while excluding transport/authentication metadata."""
    raw = message.model_dump(
        mode="json",
        include={"content", "id", "tool_calls", "invalid_tool_calls"},
    )
    raw["response_metadata"] = {
        key: value
        for key, value in message.response_metadata.items()
        if key in _SAFE_RESPONSE_METADATA
    }
    return raw


def _redact_sensitive(value: Any, secret: str) -> Any:
    if isinstance(value, str):
        return value.replace(secret, "[redacted]")
    if isinstance(value, list):
        return [_redact_sensitive(item, secret) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_sensitive(item, secret) for item in value)
    if isinstance(value, dict):
        return {
            _redact_sensitive(key, secret): _redact_sensitive(item, secret)
            for key, item in value.items()
        }
    return value
