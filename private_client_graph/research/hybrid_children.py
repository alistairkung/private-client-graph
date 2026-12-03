"""The two independent recorded Hybrid child Runs."""
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.extraction.evidence_completeness import (
    COMPLETENESS_INPUT_LIMIT, CompletenessPacket, CompletenessResponse, CompletenessSearchResponse,
    build_completeness_packet, build_completeness_selection, review_completeness_proposals,
)
from private_client_graph.extraction.recovery_search import RecoverySearchRecord
from private_client_graph.extraction.reflector import (
    ReflectionDecision, ReflectionPacket, ReflectionResponse, VerifiedReflectionDecision,
    build_reflection_packet, construct_reflected_graph, verify_reflection,
)
from private_client_graph.extraction.reflector_exact_edge import reflection_schema_for_version, verify_reflection_decisions
from .agent_designs import EVIDENCE_COMPLETENESS, PARALLEL_DISCOVERY_REFLECTOR, completeness_selector_version, get_agent_design
from .artifacts import Bundle
from .benchmark_v4 import BenchmarkWorkload
from .completeness import (
    _parse_response, _publish_additions, _record_usage, completeness_request, completeness_selection_request,
)
from .digests import value_digest
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .hybrid_origin import HybridCondition, load_hybrid_origin
from .provider import ModelRequest, ModelResponse, ModelSettings, json_request_envelope
from .reflection_replay import reflection_request, require_reflection_envelopes
from .results import CompletenessAudit, ReflectionAudit, ResearchResult
from .retained_graph import (
    GraphAction, GraphAuthority, GraphCapability, GraphExecution, ModelCall, Publish, RecordedResponses, Records, Terminate, ToolCall,
    execute_graph, freeze_graph_plan, request_digest,
)
from .retained_graph_plan import GraphStep


def freeze_hybrid_child(path: Path, parent: Path, workload: BenchmarkWorkload, capability: GraphCapability) -> Bundle:
    origin = load_hybrid_origin(parent, workload, workers=graph_authority(capability.name).requires_workers)
    return Bundle.create(path, freeze_graph_plan(origin, capability))


def run_hybrid_child(path: Path, parent: Path, workload: BenchmarkWorkload, capability: GraphCapability, *,
                     recorded: RecordedResponses | None = None, max_new_attempts: int | None = None,
                     should_stop: Callable[[], bool] = lambda: False) -> GraphExecution:
    """Continue with recorded fixtures, or verify sealed outcomes without new execution."""
    origin = load_hybrid_origin(parent, workload, workers=graph_authority(capability.name).requires_workers)
    return execute_graph(Bundle.open(path), origin, capability, recorded=recorded,
                         max_new_attempts=max_new_attempts, should_stop=should_stop)


class PruningChanges(BaseModel):
    model_config = ConfigDict(extra='forbid')

    decisions: tuple[VerifiedReflectionDecision, ...]


class HybridPruning:
    name = 'hybrid-pruning'
    design = get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, version=2)
    mutation = PruningChanges
    requires_workers = True

    def steps(self, condition: HybridCondition, settings: ModelSettings) -> tuple[GraphStep, ...]:
        if not _has_relationships(condition):
            return ()
        packet = self._packet(condition)
        require_reflection_envelopes((packet,), settings, version=2)
        request = reflection_request(packet, settings, version=2)
        return (GraphStep(id='reflection', kind='model', rule='exact-edge-v2', request_digest=request_digest(request)),)

    def request(self, step: GraphStep, condition: HybridCondition, predecessors: Records,
                settings: ModelSettings) -> ModelRequest:
        return reflection_request(self._packet(condition), settings, version=2)

    def tool(self, step: GraphStep, condition: HybridCondition, predecessors: Records):
        raise ValueError('Pruning has no deterministic tool slot')

    def next_action(self, condition: HybridCondition, outcomes: Records, settings: ModelSettings) -> GraphAction:
        result = _parent_result(condition)
        audit = ReflectionAudit(parent_run_id=condition.parent_run_id, status='not_attempted')
        result.reflection = audit
        if not _has_relationships(condition):
            audit.status = 'inherited_unavailable' if condition.state is None else 'completed'
            return Terminate(result)
        attempt = outcomes.get('reflection')
        if attempt is None:
            return ModelCall('reflection')
        _bind_reflection_attempt(result, audit, attempt)
        status = attempt['status']
        if status in ('uncertain', 'provider_error'):
            return Terminate(_failed_reflection(result, audit, status, 'provider', attempt.get('error_type')))
        if status != 'completed':
            raise ValueError('Unknown reflection receipt status')

        response = ModelResponse.model_validate(attempt['response'])
        result.usage = response.usage
        audit.returned_model = response.returned_model
        audit.system_fingerprint = response.raw_response.get('response_metadata', {}).get('system_fingerprint')
        if ((response.usage.input_tokens or 0) > AGENT_INPUT_LIMIT
                or (response.usage.output_tokens or 0) > AGENT_OUTPUT_LIMIT):
            return Terminate(_failed_reflection(result, audit, 'provider_error', 'provider', 'ReflectionEnvelopeExceeded'))
        try:
            parsed = reflection_schema_for_version(2).model_validate(response.payload)
        except ValidationError:
            return Terminate(_failed_reflection(result, audit, 'parse_error', 'parse',
                                                response.error_type or 'InvalidReflectionResponse'))
        try:
            decisions = verify_reflection_decisions(self._packet(condition), parsed)
        except ValueError as error:
            audit.failure_detail = str(error)
            return Terminate(_failed_reflection(result, audit, 'edit_error', 'edits', 'InvalidReflectionDecision'))
        return Publish(condition.commitment, PruningChanges(decisions=tuple(decisions)), result)

    def publish(self, condition: HybridCondition, action: Publish) -> ResearchResult:
        assert isinstance(action.changes, PruningChanges)
        assert condition.state is not None and condition.candidates is not None and action.result.reflection is not None
        result, audit = action.result, action.result.reflection
        proposals = ReflectionResponse(decisions=[ReflectionDecision.model_validate(
            row.model_dump(include=set(ReflectionDecision.model_fields))) for row in action.changes.decisions])
        audit.decisions = verify_reflection(self._packet(condition), proposals)
        if tuple(audit.decisions) != action.changes.decisions:
            raise ValueError('Pruning publication differs from its verified parent relationships and citations')
        try:
            candidates, state = construct_reflected_graph(condition.state.read(), condition.candidates.read(), audit.decisions)
            graph = reconstruct_graph(state)
        except ValueError as error:
            audit.failure_detail = str(error)
            return _failed_reflection(result, audit, 'graph_error', 'graph', type(error).__name__)
        result.sourced_extraction, result.state, result.graph = candidates, state, graph
        audit.status = 'completed'
        return result

    @staticmethod
    def _packet(condition: HybridCondition) -> ReflectionPacket:
        assert condition.state is not None
        return build_reflection_packet(condition.state.read(), {role: value.read() for role, value, _ in condition.workers})


class CompletenessChanges(BaseModel):
    model_config = ConfigDict(extra='forbid')

    accepted: CompletenessResponse
    proposal_indices: tuple[int, ...]


class HybridCompleteness:
    name = 'hybrid-evidence-completeness'
    design = get_agent_design(EVIDENCE_COMPLETENESS, version=4)
    mutation = CompletenessChanges
    requires_workers = False

    def steps(self, condition: HybridCondition, settings: ModelSettings) -> tuple[GraphStep, ...]:
        if not _has_relationships(condition):
            return ()
        request = completeness_request(_completeness_packet(condition), settings, 'search')
        if json_request_envelope(request) > COMPLETENESS_INPUT_LIMIT:
            raise ValueError('Completeness input exceeds its frozen envelope')
        return (GraphStep(id='completeness_search', kind='model', rule='completeness-plan-v4',
                          request_digest=request_digest(request)),
                GraphStep(id='source_search', kind='tool', rule='literal-source-search-v1',
                          predecessors=('completeness_search',)),
                GraphStep(id='completeness_selection', kind='model', rule='completeness-selection-v3',
                          predecessors=('completeness_search', 'source_search')))

    def request(self, step: GraphStep, condition: HybridCondition, predecessors: Records,
                settings: ModelSettings) -> ModelRequest:
        packet = _completeness_packet(condition)
        if step.id == 'completeness_search':
            return completeness_request(packet, settings, 'search')
        planned = _search_plan(predecessors['completeness_search'])
        records = _search_records(predecessors['source_search'])
        request = completeness_selection_request(packet, settings, planned, records,
            version=completeness_selector_version(self.design.label.version))
        if request is None:
            raise ValueError('Selection requires returned passages')
        return request

    def tool(self, step: GraphStep, condition: HybridCondition, predecessors: Records):
        planned = _search_plan(predecessors['completeness_search'])
        packet = _completeness_packet(condition)
        inputs = {'plan': planned.model_dump(mode='json'),
                  'sources_sha256': value_digest([source.model_dump(mode='json') for source in packet.sources])}
        try:
            records = build_completeness_selection(planned, packet.sources, {row.id for row in packet.relationships})
        except ValueError as error:
            return inputs, {'error': str(error), 'records': []}
        return inputs, {'records': [row.model_dump(mode='json') for row in records]}

    def next_action(self, condition: HybridCondition, outcomes: Records, settings: ModelSettings) -> GraphAction:
        result = _parent_result(condition)
        audit = CompletenessAudit(parent_run_id=condition.parent_run_id, status='not_selected')
        result.completeness = audit
        if not _has_relationships(condition):
            audit.status = 'inherited_unavailable' if condition.state is None else 'empty_graph'
            return Terminate(result)
        attempt = outcomes.get('completeness_search')
        if attempt is None:
            return ModelCall('completeness_search')
        return self._after_plan(condition, outcomes, settings, result, audit, attempt)

    def _after_plan(self, condition: HybridCondition, outcomes: Records, settings: ModelSettings,
                    result: ResearchResult, audit: CompletenessAudit, attempt: dict) -> GraphAction:
        packet = _completeness_packet(condition)
        search = outcomes.get('source_search')
        selection = outcomes.get('completeness_selection')
        audit.status, audit.attempt_id = 'fallback', attempt['attempt_id']
        result.attempt_id = audit.attempt_id
        audit.receipt_sha256 = value_digest(attempt)
        audit.request_sha256 = request_digest(completeness_request(packet, settings, 'search'))
        _require_request_commitment(attempt, audit.request_sha256)
        audit.eligible_relationship_ids = [item.id for item in packet.relationships]
        try:
            _record_usage(result, audit, None, attempt)
            planned = _search_plan(attempt)
            audit.search_plan = planned.searches
            if not planned.searches:
                return _no_additions(condition, result)
            if search is None:
                return ToolCall('source_search')
            if 'error' in search['output']:
                raise ValueError(search['output']['error'])
            audit.searches = _search_records(search)
            request = completeness_selection_request(packet, settings, planned, audit.searches,
                version=completeness_selector_version(self.design.label.version))
            if request is None:
                return _no_additions(condition, result)
            if selection is None:
                return ModelCall('completeness_selection')
            audit.selection_request_sha256 = request_digest(request)
            _require_request_commitment(selection, audit.selection_request_sha256)
            audit.selection_receipt_sha256 = value_digest(selection)
            _record_usage(result, audit, None, selection)
            response = CompletenessResponse.model_validate(_parse_response(selection).payload)
        except ValidationError:
            audit.failure_detail = 'Invalid structured provider response'
            return Terminate(result)
        except ValueError as error:
            audit.failure_detail = str(error)
            return Terminate(result)
        audit.proposed = response.additions
        indices, audit.rejections = review_completeness_proposals(packet, response, audit.searches)
        if not indices and audit.rejections:
            audit.failure_detail = 'All Evidence proposals failed independent validation.'
            return Terminate(result)
        changes = CompletenessChanges(accepted=CompletenessResponse(additions=[response.additions[i] for i in indices]),
                                      proposal_indices=tuple(indices))
        return Publish(condition.commitment, changes, result)

    def publish(self, condition: HybridCondition, action: Publish) -> ResearchResult:
        assert isinstance(action.changes, CompletenessChanges)
        assert action.result.completeness is not None
        result, audit = action.result, action.result.completeness
        packet = _completeness_packet(condition)
        proposed = CompletenessResponse(additions=audit.proposed)
        indices, _ = review_completeness_proposals(packet, proposed, audit.searches)
        if (tuple(indices) != action.changes.proposal_indices
                or [proposed.additions[index] for index in indices] != action.changes.accepted.additions):
            raise ValueError('Completeness publication differs from its permitted Evidence attachments')
        assert condition.state is not None and condition.candidates is not None
        result.state = condition.state.read()
        result.graph = reconstruct_graph(result.state)
        result.sourced_extraction = condition.candidates.read()
        _publish_additions(result, audit, packet, proposed, indices)
        return result


def _parent_result(condition: HybridCondition) -> ResearchResult:
    state = condition.state.read() if condition.state is not None else None
    return ResearchResult.model_validate({'sample_id': condition.id, 'case_id': condition.case_id,
        'cohort': 'fresh', 'status': condition.parent_status, 'stage': condition.parent_stage,
        'error_type': condition.parent_error, 'state': state, 'graph': reconstruct_graph(state) if state else None,
        'sourced_extraction': condition.candidates.read() if condition.candidates is not None else None})


def _has_relationships(condition: HybridCondition) -> bool:
    return condition.state is not None and bool(condition.state.read().relationships)


def _bind_reflection_attempt(result: ResearchResult, audit: ReflectionAudit, attempt: dict) -> None:
    result.attempt_id = audit.attempt_id = attempt['attempt_id']
    result.provider_seconds = attempt.get('provider_seconds')
    audit.receipt_sha256 = value_digest(attempt)


def _failed_reflection(result: ResearchResult, audit: ReflectionAudit,
                       status: Literal['uncertain', 'provider_error', 'parse_error', 'edit_error', 'graph_error'],
                       stage: Literal['provider', 'parse', 'edits', 'graph'],
                       error_type: str | None) -> ResearchResult:
    result.state = result.graph = result.sourced_extraction = None
    result.status, result.stage, result.error_type = status, stage, error_type
    audit.status = 'decision_error' if status == 'edit_error' else status
    return result


def _completeness_packet(condition: HybridCondition) -> CompletenessPacket:
    assert condition.state is not None
    return build_completeness_packet(condition.state.read(), [])


def _search_plan(attempt: dict) -> CompletenessSearchResponse:
    return CompletenessSearchResponse.model_validate(_parse_response(attempt).payload)


def _search_records(record: dict) -> list[RecoverySearchRecord]:
    return [RecoverySearchRecord.model_validate(row) for row in record['output']['records']]


def _no_additions(condition: HybridCondition, result: ResearchResult) -> Publish:
    return Publish(condition.commitment,
        CompletenessChanges(accepted=CompletenessResponse(additions=[]), proposal_indices=()), result)


def graph_authority(name: str) -> GraphAuthority:
    if name == HybridPruning.name:
        return HybridPruning()
    if name == HybridCompleteness.name:
        return HybridCompleteness()
    raise ValueError('Unknown recorded graph capability')


def _require_request_commitment(receipt: dict, digest: str) -> None:
    if receipt['commitment']['request_digest'] != digest:
        raise RuntimeError('Completeness audit differs from the verified request commitment')
