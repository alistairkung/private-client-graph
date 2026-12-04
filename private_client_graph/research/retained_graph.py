"""Execute retained-graph actions against independently bound authority."""
import json
from contextlib import nullcontext
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

from private_client_graph.canonical_state import reconstruct_graph
from .agent_designs import AgentDesign
from .artifacts import BudgetExceeded, Bundle, _safe_id, utc_now, write_json_once
from .digests import value_digest
from .execution import Execution, Provider, run_execution
from .hybrid_origin import HybridCondition, HybridOrigin
from .live_accounting import is_graph_attempt
from .live_accounting import validate_authorization, verify_hybrid_reservations, verify_retained_attempt
from .provider import ModelRequest, ModelResponse, ModelSettings
from .provider import model_request_digest as request_digest
from .results import ResearchResult
from .retained_graph_plan import HYBRID_CANARY, GraphConditionPlan, GraphOutcome, GraphStep, HybridPhase, RetainedGraphPlan
from .retrieval import LITERAL_SOURCE_TOOL, RecordedRetrieval, RetrievalTool
from .runner import validate_environment


@dataclass(frozen=True)
class ModelCall:
    step: str


@dataclass(frozen=True)
class ToolCall:
    step: str


@dataclass(frozen=True)
class Publish:
    projection_digest: str
    changes: BaseModel
    result: ResearchResult


@dataclass(frozen=True)
class Terminate:
    result: ResearchResult


GraphAction = ModelCall | ToolCall | Publish | Terminate
Records = Mapping[str, dict[str, Any]]
RecordedResponses = dict[str, ModelResponse | None]


class GraphCapability(Protocol):
    @property
    def name(self) -> str: ...
    def next_action(self, condition: HybridCondition, outcomes: Records, settings: ModelSettings) -> GraphAction: ...


class GraphAuthority(GraphCapability, Protocol):
    @property
    def design(self) -> AgentDesign: ...
    @property
    def mutation(self) -> type[BaseModel]: ...
    @property
    def requires_workers(self) -> bool: ...
    @property
    def compatible_origins(self) -> tuple[str, ...]: ...

    def steps(self, condition: HybridCondition, settings: ModelSettings) -> tuple[GraphStep, ...]: ...
    def request(self, step: GraphStep, condition: HybridCondition, predecessors: Records,
                settings: ModelSettings) -> ModelRequest: ...
    def tool(self, step: GraphStep, condition: HybridCondition, predecessors: Records) -> tuple[Any, Any]: ...
    def publish(self, condition: HybridCondition, action: Publish) -> ResearchResult: ...


@dataclass(frozen=True)
class _BoundGraph:
    selector: GraphCapability
    authority: GraphAuthority


def freeze_graph_plan(origin: HybridOrigin, capability: GraphCapability, *,
                      retrieval: RetrievalTool | RecordedRetrieval = LITERAL_SOURCE_TOOL) -> RetainedGraphPlan:
    graph = _bind_graph(origin, capability, retrieval)
    return _freeze_graph_plan(origin, graph.authority)


def _freeze_graph_plan(origin: HybridOrigin, authority: GraphAuthority) -> RetainedGraphPlan:
    settings = authority.design.default_settings()
    conditions = tuple(GraphConditionPlan(id=row.id, projection_digest=row.commitment,
                                         steps=authority.steps(row, settings.model_copy(deep=True)))
                       for row in origin.conditions)
    return RetainedGraphPlan(parent_run_id=origin.run_id, parent_manifest_digest=origin.manifest_digest,
        parent_design=origin.design_id, capability=authority.name, design_contract=authority.design.commit(), settings=settings,
        conditions=conditions, max_calls=sum(step.kind == 'model' for row in conditions for step in row.steps))


def _bind_graph(origin: HybridOrigin, selector: GraphCapability,
                retrieval: RetrievalTool | RecordedRetrieval) -> _BoundGraph:
    from .hybrid_children import graph_authority

    authority = graph_authority(selector.name, retrieval=retrieval)
    if origin.design_id not in authority.compatible_origins or any(
            condition.parent_run_id != origin.run_id for condition in origin.conditions):
        raise ValueError('Graph capability cannot use this verified origin')
    return _BoundGraph(selector, authority)


class RetainedGraphResult(ResearchResult):
    """Recorded retained-graph outcome, scoped to its own artifact reader."""

    retained_graph: GraphOutcome


@dataclass(frozen=True)
class GraphExecution:
    results: tuple[RetainedGraphResult, ...]
    stop_reason: str


def replay_authorized_graph(bundle: Bundle, origin: HybridOrigin, capability: GraphCapability, *,
                            execution_locked: bool = False) -> GraphExecution:
    plan, graph = _live_graph(bundle, origin, capability)
    validate_environment(bundle)
    with (nullcontext() if execution_locked else bundle.execution_lock(read_only=True)):
        results = _verify_live_records(bundle, plan, origin, graph)
        complete = _phase_path(bundle, 'canary').exists() and _phase_path(bundle, 'remainder').exists()
        return GraphExecution(results, 'matrix_complete' if complete else 'replay')


def execute_authorized_graph(bundle: Bundle, origin: HybridOrigin, capability: GraphCapability, *,
                             provider: Provider, should_stop: Callable[[], bool]) -> str:
    plan, graph = _live_graph(bundle, origin, capability)
    validate_environment(bundle)
    grant = validate_authorization(bundle)
    phase = grant.get('hybrid_phase')
    if phase == 'combined':
        phases: tuple[HybridPhase, ...] = ('canary', 'remainder')
    elif phase in ('canary', 'remainder'):
        phases = (phase,)
    else:
        raise ValueError('A durable Hybrid graph approval is required')

    def perform(execution: Execution) -> None:
        _verify_live_records(bundle, plan, origin, graph)
        if any(row['status'] == 'uncertain' for row in bundle.attempts()):
            raise BudgetExceeded('An uncertain Hybrid attempt remains counted. Inspect the retained Run.')
        for current in phases:
            if current == 'remainder' and phase == 'combined':
                canary = _verify_live_records(bundle, plan, origin, graph)
                if any(result.sample_id in HYBRID_CANARY and result.state is None for result in canary):
                    raise BudgetExceeded('The Hybrid canary has newly unavailable graphs. Review the sealed outcomes.')
            if not _phase_path(bundle, current).exists():
                perform_phase(execution, current)

    def perform_phase(execution: Execution, current: HybridPhase) -> None:
        if current == 'remainder' and phase != 'combined' and grant.get('hybrid_canary_digest') != canary_digest(bundle):
            raise ValueError('Remainder approval must bind the sealed canary')
        records = _Records.read(bundle)
        outcomes = []
        for condition, frozen in zip(origin.conditions, plan.conditions, strict=True):
            if (condition.id in HYBRID_CANARY) != (current == 'canary'):
                continue
            result = _condition_result(graph, condition, frozen, plan.settings, records, execution)
            assert result is not None
            outcomes.append(result)
        path = _phase_path(bundle, current)
        if not path.exists():
            write_json_once(path, _phase_closure(outcomes))

    session = run_execution(bundle, provider=provider, max_new_attempts=grant['invocation_cap'],
                            should_stop=should_stop, perform=perform)
    if phase == 'canary' and session['stop_reason'] == 'matrix_complete':
        return 'Canary sealed. Review outcomes before approving the remaining campaign.'
    return session['stop_reason']


def _live_graph(bundle: Bundle, origin: HybridOrigin, capability: GraphCapability) -> tuple[RetainedGraphPlan, _BoundGraph]:
    plan = bundle.plan
    if not isinstance(plan, RetainedGraphPlan) or plan.admission is None:
        raise ValueError('Workbench binding requires a live retained-graph plan')
    graph = _bind_graph(origin, capability, LITERAL_SOURCE_TOOL)
    expected = _freeze_graph_plan(origin, graph.authority).model_dump(mode='json')
    actual = plan.model_dump(mode='json', exclude={'admission', 'kind', 'pricing', 'task_id', 'reviewed_commit', 'evidence_stage'})
    for field in ('kind', 'pricing', 'task_id', 'reviewed_commit'):
        expected.pop(field)
    if actual != expected:
        raise ValueError('Verified parent inputs or capability differ from the frozen retained-graph plan')
    return plan, graph


def _verify_live_records(bundle: Bundle, plan: RetainedGraphPlan, origin: HybridOrigin,
                         graph: _BoundGraph) -> tuple[RetainedGraphResult, ...]:
    results = _verify_records(bundle, plan, origin, graph)
    for phase in ('canary', 'remainder'):
        path = _phase_path(bundle, phase)
        if not path.exists():
            continue
        rows = [row for row in results if (row.sample_id in HYBRID_CANARY) == (phase == 'canary')]
        expected = sum((row.id in HYBRID_CANARY) == (phase == 'canary') for row in plan.conditions)
        if len(rows) != expected or json.loads(path.read_bytes()) != _phase_closure(rows):
            raise ValueError('Hybrid phase is missing committed outcomes or differs from its seal')
    return results


def _phase_path(bundle: Bundle, phase: HybridPhase) -> Path:
    return bundle.path / 'sessions' / f'hybrid-{phase}-complete.json'


def _phase_closure(results: list[RetainedGraphResult]) -> dict:
    return {'outcomes_sha256': value_digest([row.model_dump(mode='json') for row in results])}


def canary_digest(bundle: Bundle) -> str:
    path = _phase_path(bundle, 'canary')
    if not path.exists():
        raise ValueError('Complete and review the canary before approving the remainder')
    return value_digest(json.loads(path.read_bytes()))


def execute_graph(bundle: Bundle, origin: HybridOrigin, capability: GraphCapability, *,
                  recorded: RecordedResponses | None = None, max_new_attempts: int | None = None,
                  retrieval: RetrievalTool | RecordedRetrieval = LITERAL_SOURCE_TOOL,
                  should_stop: Callable[[], bool] = lambda: False) -> GraphExecution:
    """Verify retained records, then optionally continue with explicit response fixtures."""
    graph = _bind_graph(origin, capability, retrieval)
    plan = _freeze_graph_plan(origin, graph.authority)
    if bundle.plan != plan:
        raise ValueError('Verified parent inputs or capability differ from the frozen retained-graph plan')
    if recorded is None:
        with bundle.execution_lock(read_only=True):
            return GraphExecution(_verify_records(bundle, plan, origin, graph), 'replay')

    if type(recorded) is not dict or any(type(key) is not str or
            (value is not None and type(value) is not ModelResponse) for key, value in recorded.items()):
        raise TypeError('Recorded execution requires a dict of response fixtures by attempt ID')
    fixtures = deepcopy(recorded)
    validate_environment(bundle)
    with bundle.execution_lock():
        _verify_records(bundle, plan, origin, graph)
        dispatch = _Dispatch(bundle, fixtures, bundle.attempt_count, max_new_attempts, should_stop)
        records = _Records.read(bundle)
        reason = 'matrix_complete'
        try:
            for condition, frozen in zip(origin.conditions, plan.conditions, strict=True):
                _condition_result(graph, condition, frozen, plan.settings, records, dispatch)
        except BudgetExceeded as error:
            reason = str(error)
        results = _verify_records(bundle, plan, origin, graph)
        if reason == 'matrix_complete':
            closure = _closure_path(bundle)
            if not closure.exists():
                write_json_once(closure, {**_closed_matrix(bundle, results), 'finished_at': utc_now(),
                                         'new_attempts': bundle.attempt_count - dispatch.initial_count})
        return GraphExecution(results, reason)


@dataclass
class _Records:
    attempts: dict[str, dict]
    tools: dict[str, dict]
    results: dict[str, dict]

    @classmethod
    def read(cls, bundle: Bundle) -> '_Records':
        paths = bundle.path / 'attempts'
        reservations = {path.name.removesuffix('.started.json'): json.loads(path.read_bytes())
                        for path in paths.glob('*.started.json')}
        completions = {path.name.removesuffix('.finished.json'): json.loads(path.read_bytes())
                       for path in paths.glob('*.finished.json')}
        if completions.keys() - reservations.keys():
            raise ValueError('Retained completion is missing its model reservation')
        live = bundle.plan.kind == 'live_experiment'
        attempts = {identity: _verified_attempt(identity, start, completions.get(identity), live=live)
                    for identity, start in reservations.items() if is_graph_attempt(start)}
        if live:
            verify_hybrid_reservations(bundle, set(attempts))
            verified: set[str] = set()
            for identity, attempt in attempts.items():
                verify_retained_attempt(bundle, identity, attempt, verified)
        return cls(attempts, _read_rows(bundle.path / 'tools'), _read_rows(bundle.path / 'results'))


def _verified_attempt(identity: str, start: dict, finish: dict | None, *, live: bool) -> dict:
    authority = {'authorization'} if live else set()
    if (start.keys() != {'attempt_id', 'started_at', 'request', 'status', 'commitment'} | authority
            or start['attempt_id'] != identity or start['status'] != 'uncertain'
            or not start['started_at'] or not isinstance(start['request'], dict)
            or not isinstance(start['commitment'], dict)):
        raise ValueError('Invalid retained model reservation')
    started_at = _attempt_timestamp(start['started_at'], 'Invalid retained model reservation')
    if finish is None:
        return start
    status = finish.get('status')
    payload = {'response'} if status == 'completed' else {'error_type'}
    if (status not in ('completed', 'provider_error')
            or finish.keys() != {'attempt_id', 'finished_at', 'status', 'commitment', 'provider_seconds'} | payload
            or finish['attempt_id'] != identity or not finish['finished_at']
            or finish['commitment'] != start['commitment']):
        raise ValueError('Sealed receipt differs from its model reservation')
    finished_at = _attempt_timestamp(finish['finished_at'], 'Invalid sealed model completion')
    seconds = finish['provider_seconds']
    if finished_at < started_at or type(seconds) not in (int, float) or not 0 <= seconds < float('inf'):
        raise ValueError('Invalid sealed model completion')
    if status == 'completed':
        ModelResponse.model_validate(finish['response'])
    elif not isinstance(finish['error_type'], str):
        raise ValueError('Sealed provider failure requires a recorded error type')
    return {**start, **finish}


def _attempt_timestamp(value: object, error: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(error)
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError as problem:
        raise ValueError(error) from problem
    if timestamp.utcoffset() is None:
        raise ValueError(error)
    return timestamp


def _read_rows(directory: Path) -> dict[str, dict]:
    return {path.stem: json.loads(path.read_bytes()) for path in directory.glob('*.json')}


@dataclass(frozen=True)
class _Dispatch:
    bundle: Bundle
    recorded: RecordedResponses
    initial_count: int
    limit: int | None
    should_stop: Callable[[], bool]

    def checkpoint(self) -> None:
        if self.should_stop():
            raise BudgetExceeded('Stopped after the current attempt; explicit continuation required')

    def observe(self, identity: str, request: ModelRequest, *, commitment: dict) -> dict:
        self.checkpoint()
        if self.limit is not None and self.bundle.attempt_count - self.initial_count >= self.limit:
            raise BudgetExceeded('Requested checkpoint reached; inspect artifacts before continuing')
        if identity not in self.recorded:
            raise ValueError(f'Missing recorded response fixture for {identity}')
        if not self.bundle.reserve(identity, request.model_dump(mode='json'), commitment=commitment):
            raise ValueError('Recorded fixtures cannot recover a live reservation')
        fixture = self.recorded[identity]
        if fixture is None:
            raise KeyboardInterrupt  # This fixture explicitly leaves an uncertain reservation.
        self.bundle.complete(identity, {'status': 'completed', 'response': fixture.model_dump(mode='json'),
                                        'provider_seconds': 0.0, 'commitment': commitment})
        attempt = self.bundle.attempt(identity)
        assert attempt is not None
        return attempt


def _verify_records(bundle: Bundle, plan: RetainedGraphPlan, origin: HybridOrigin,
                    graph: _BoundGraph) -> tuple[RetainedGraphResult, ...]:
    records = _Records.read(bundle)
    results = []
    for condition, frozen in zip(origin.conditions, plan.conditions, strict=True):
        result = _condition_result(graph, condition, frozen, plan.settings, records, None)
        if result is not None:
            results.append(result)
    if records.attempts or records.tools or records.results:
        raise ValueError('Retained operations fall outside the reconstructed action sequence')
    closure = _closure_path(bundle)
    if closure.exists():
        session = json.loads(closure.read_bytes())
        if not isinstance(session, dict):
            raise ValueError('Invalid recorded session closure')
        _attempt_timestamp(session.pop('finished_at', None), 'Invalid recorded session closure')
        new_attempts = session.pop('new_attempts', None)
        if (type(new_attempts) is not int or not 0 <= new_attempts <= bundle.attempt_count
                or len(results) != len(plan.conditions) or session != _closed_matrix(bundle, results)):
            raise ValueError('The completed Run is missing committed outcomes or differs from its session closure')
    return tuple(results)


def _closure_path(bundle: Bundle) -> Path:
    return bundle.path / 'sessions' / 'recorded-matrix-complete.json'


def _closed_matrix(bundle: Bundle, results: list[RetainedGraphResult] | tuple[RetainedGraphResult, ...]) -> dict:
    return {'stop_reason': 'matrix_complete', 'attempts_total': bundle.attempt_count,
            'task_attempts_total': bundle.task_attempt_count,
            'outcomes_sha256': value_digest([row.model_dump(mode='json') for row in results])}


GraphDispatch = _Dispatch | Execution


def _condition_result(graph: _BoundGraph, condition: HybridCondition, frozen: GraphConditionPlan,
                      settings: ModelSettings, records: _Records, dispatch: GraphDispatch | None) -> RetainedGraphResult | None:
    outcomes: dict[str, dict] = {}
    steps = {step.id: step for step in frozen.steps}
    while True:
        action = graph.selector.next_action(condition, deepcopy(outcomes), settings.model_copy(deep=True))
        if type(action) not in (ModelCall, ToolCall, Publish, Terminate):
            raise ValueError('Capability requested an unknown graph action')
        expected = graph.authority.next_action(condition, deepcopy(outcomes), settings.model_copy(deep=True))
        if isinstance(action, (Publish, Terminate)):
            if not isinstance(expected, (Publish, Terminate)) or expected != action:
                raise ValueError('Terminal action differs from the trusted publication contract')
            return _finish_condition(graph.authority, condition, frozen, expected, outcomes, records, dispatch)
        step = steps.get(action.step)
        kind = 'model' if isinstance(action, ModelCall) else 'tool'
        if step is None or step.kind != kind or step.id in outcomes:
            raise ValueError('Capability requested an operation outside the frozen Condition plan')
        predecessors = _required_outcomes(step, outcomes)
        if expected != action:
            raise ValueError('Requested action differs from the trusted operation contract')
        commitment = {'projection': frozen.projection_digest, 'rule': step.rule, 'sequence': len(outcomes),
                      'predecessors': {key: value_digest(value) for key, value in predecessors.items()}}
        identity = _safe_id(f'{condition.id}-{step.id}')
        observed = (_model_record(graph.authority, step, condition, predecessors, settings, identity,
                                  commitment, records, dispatch) if kind == 'model' else
                    _tool_record(graph.authority, step, condition, predecessors, identity, commitment, records, dispatch))
        if observed is None:
            return None
        outcomes[step.id] = observed


def _required_outcomes(step: GraphStep, outcomes: Records) -> dict[str, dict]:
    required = {}
    for identity in step.predecessors:
        outcome = outcomes.get(identity)
        if outcome is None or outcome['status'] != 'completed':
            raise ValueError('Conditional operation requires sealed, valid predecessors from this Condition')
        required[identity] = outcome
    return required


def _model_record(capability: GraphAuthority, step: GraphStep, condition: HybridCondition, predecessors: Records,
                  settings: ModelSettings, identity: str, commitment: dict, records: _Records,
                  dispatch: GraphDispatch | None) -> dict | None:
    request = capability.request(step, condition, deepcopy(predecessors), settings.model_copy(deep=True))
    digest = request_digest(request)
    if (request.settings != settings or request.stage != step.id
            or (step.request_digest is not None and digest != step.request_digest)):
        raise ValueError('Model request differs from its frozen retained-graph slot')
    commitment = {**commitment, 'request_digest': digest}
    receipt = records.attempts.pop(identity, None)
    if receipt is None and dispatch is not None:
        receipt = dispatch.observe(identity, request, commitment=commitment)
        if isinstance(dispatch, Execution) and receipt['status'] == 'uncertain':
            raise BudgetExceeded('An uncertain Hybrid attempt remains counted. Inspect the retained Run.')
        if isinstance(dispatch, Execution):
            verify_retained_attempt(dispatch.bundle, identity, receipt, set())
    if receipt is not None and (receipt.get('commitment') != commitment
                                or receipt['request'] != request.model_dump(mode='json')):
        raise ValueError('Retained receipt differs from the derived request or its predecessors')
    return receipt


def _tool_record(capability: GraphAuthority, step: GraphStep, condition: HybridCondition, predecessors: Records,
                 identity: str, commitment: dict, records: _Records, dispatch: GraphDispatch | None) -> dict | None:
    retained = records.tools.pop(identity, None)
    if retained is None and dispatch is None:
        return None
    if retained is None:
        assert dispatch is not None
        dispatch.checkpoint()
    inputs, output = capability.tool(step, condition, deepcopy(predecessors))
    expected = {'operation_id': identity, 'status': 'completed', 'commitment': commitment,
                'input': inputs, 'output': output}
    if retained is not None and retained != expected:
        raise ValueError('Retained tool outcome differs from deterministic replay')
    if retained is None:
        assert dispatch is not None
        write_json_once(dispatch.bundle.path / 'tools' / f'{identity}.json', expected)
    return expected


def _finish_condition(capability: GraphAuthority, condition: HybridCondition, frozen: GraphConditionPlan,
                      action: Publish | Terminate, outcomes: Records, records: _Records,
                      dispatch: GraphDispatch | None) -> RetainedGraphResult | None:
    retained = records.results.pop(condition.id, None)
    if retained is None and dispatch is None:
        return None
    if retained is None:
        assert dispatch is not None
        dispatch.checkpoint()
    if isinstance(action, Publish):
        if action.projection_digest != frozen.projection_digest or type(action.changes) is not capability.mutation:
            raise ValueError('Publication exceeds the capability mutation authority or changes its parent binding')
        result = capability.publish(condition, action)
        terminal_digest = value_digest(action.changes.model_dump(mode='json'))
    else:
        result = action.result
        parent = condition.state.read() if condition.state is not None else None
        if (result.state is not None and result.state != parent) or result.graph != (
                reconstruct_graph(result.state) if result.state is not None else None):
            raise ValueError('Termination cannot publish a changed parent graph')
        terminal_digest = value_digest(result.model_dump(mode='json'))
    if result.sample_id != condition.id or result.case_id != condition.case_id:
        raise ValueError('Child result does not belong to the verified Condition')
    outcome = GraphOutcome(projection_digest=frozen.projection_digest,
        operation_digests={key: value_digest(value) for key, value in outcomes.items()},
        unused_model_steps=tuple(step.id for step in frozen.steps if step.kind == 'model' and step.id not in outcomes),
        terminal_action='publish' if isinstance(action, Publish) else 'terminate', terminal_digest=terminal_digest)
    committed = RetainedGraphResult.model_validate({**result.model_dump(mode='json'), 'retained_graph': outcome})
    expected = committed.model_dump(mode='json')
    if retained is not None and retained != expected:
        raise ValueError('Retained Condition outcome differs from deterministic replay')
    if retained is None:
        assert dispatch is not None
        dispatch.bundle.save_result(condition.id, expected)
    return committed
