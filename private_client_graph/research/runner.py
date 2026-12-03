"""Paired execution over frozen inputs, with explicit live gates and no retries."""
import time
from collections.abc import Callable, Iterator
from typing import Any, Literal, Protocol
from uuid import uuid4

from private_client_graph.evaluation import evaluate_graph
from private_client_graph.graph import build_graph, build_canonical_state
from private_client_graph.models import CanonicalGraph, ExtractionResult, RelationshipCandidate
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.source import Source
from private_client_graph.models.sourced_extraction import SourcedRelationshipCandidate
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.pipeline import Pipeline, PipelineConfig, PipelineInput, PipelineExecutionError
from private_client_graph.resolution import EndpointEdits, ResolutionRequest, ResolutionProvider
from . import tracing as trace
from .artifacts import Bundle, BudgetExceeded, code_snapshot, dependency_versions, utc_now, write_json_once
from .benchmark_v4_discovery_origin import DiscoveryOrigin, ReflectionOrigin
from .benchmark_v4_origin import ExtractionOrigin
from .completeness import CompletenessOrigin
from .inputs import ResearchInput
from .plan import FiniteExperimentPlan
from .run_plan import RunPlan
from .metrics import IdentityDiagnostics, estimate_cost, identity_diagnostics
from .provider import ModelRequest, ModelResponse, TokenUsage, resolution_model_request
from .recovery_inputs import RecoveryOrigin
from .retained_graph_plan import RetainedGraphPlan
from .results import ResearchResult
from .source_attribution import diagnose_source_attribution

Provider = Callable[[ModelRequest], ModelResponse]


class MatrixExecutor(Protocol):
    def __call__(self, bundle: Bundle, *, provider: Provider,
                 origin: ExtractionOrigin | DiscoveryOrigin | ReflectionOrigin | RecoveryOrigin | CompletenessOrigin | None,
                 max_new_attempts: int | None, should_stop: Callable[[], bool],
                 tracing: trace.ResearchTracing | None) -> dict[str, Any]: ...


def execute(bundle: Bundle, *, provider: Provider, live: bool = False,
            max_new_attempts: int | None = None,
            should_stop: Callable[[], bool] = lambda: False,
            tracing: trace.ResearchTracing | None = None) -> dict[str, Any]:
    """Resume recorded attempts without reissuing them, including uncertain calls."""
    origin = validate_execution(bundle, live)
    plan = bundle.plan
    entry_point = (plan.benchmark_design().entry_point
                   if isinstance(plan, RunPlan) and plan.benchmark_v4_sha256 else execute_shared_pipeline)
    return entry_point(bundle, provider=provider, origin=origin, max_new_attempts=max_new_attempts,
                       should_stop=should_stop, tracing=tracing)


def execute_shared_pipeline(bundle: Bundle, *, provider: Provider,
                            origin: ExtractionOrigin | DiscoveryOrigin | ReflectionOrigin | RecoveryOrigin | CompletenessOrigin | None,
                            max_new_attempts: int | None, should_stop: Callable[[], bool],
                            tracing: trace.ResearchTracing | None) -> dict[str, Any]:
    if isinstance(origin, (DiscoveryOrigin, ReflectionOrigin, RecoveryOrigin, CompletenessOrigin)):
        raise ValueError('The shared extraction pipeline cannot run retained discovery packets')
    initial_count = bundle.attempt_count
    stop_reason = 'matrix_complete'
    with bundle.execution_lock():
        # All writes, including task-wide budget reservations, precede dispatch.
        try:
            for sample in origin.samples.values() if origin else _ordered_inputs(bundle):
                _checkpoint(should_stop)
                _run_pair(bundle, sample, provider, initial_count, max_new_attempts, should_stop, tracing)
            for sample in _fresh_inputs(bundle, provider, initial_count, max_new_attempts, should_stop, tracing):
                _run_pair(bundle, sample, provider, initial_count, max_new_attempts, should_stop, tracing)
        except BudgetExceeded as error:
            stop_reason = str(error)
        session = {'finished_at': utc_now(), 'stop_reason': stop_reason,
                   'new_attempts': bundle.attempt_count - initial_count,
                   'attempts_total': bundle.attempt_count,
                   'task_attempts_total': bundle.task_attempt_count}
        write_json_once(bundle.path / 'sessions' / f'{uuid4().hex}.json', session)
    return session


def validate_execution(bundle: Bundle, live: bool
                       ) -> ExtractionOrigin | DiscoveryOrigin | ReflectionOrigin | RecoveryOrigin | CompletenessOrigin | None:
    plan = bundle.plan
    if isinstance(plan, RetainedGraphPlan):
        raise ValueError('Retained-graph plans require the recorded retained-graph entry point')
    if live != (plan.kind != 'demonstration'):
        raise ValueError('Live execution must be explicit and match the manifest kind')
    if plan.kind == 'live_experiment':
        from .live_accounting import validate_authorization
        validate_authorization(bundle)
    # These fields record workflow provenance; local validation cannot prove user authorization.
    if plan.kind == 'task_b_pilot' and not (plan.authorization_reference and plan.reviewed_commit):
        raise ValueError('Task B requires explicit user authorization and reviewed Task A commit')
    validate_environment(bundle)
    if isinstance(plan, RunPlan) and plan.benchmark_v4_sha256:
        from .benchmark_v4 import configured_custody, load_workload
        from .benchmark_v4_origin import verify_extraction_origin
        from .benchmark_v4_run import require_frozen_plan
        custody = configured_custody()
        if custody is None:
            raise ValueError('Benchmark v4 private custody is unavailable')
        workload = load_workload(custody)
        require_frozen_plan(bundle, workload)
        if plan.is_evidence_recovery:
            from .recovery_origin import verify_recovery_origin
            return verify_recovery_origin(bundle, workload)
        if plan.is_completeness:
            from .completeness import verify_completeness_origin
            return verify_completeness_origin(bundle, workload)
        if plan.retained_discovery_lineage is not None:
            from .benchmark_v4_discovery_origin import verify_discovery_origin
            return verify_discovery_origin(bundle, workload)
        return verify_extraction_origin(bundle, workload)
    return None


def validate_environment(bundle: Bundle) -> None:
    if bundle.manifest['provenance']['code'] != code_snapshot():
        raise ValueError('Code changed since manifest creation; do not mix configurations on resume')
    if bundle.manifest['provenance']['dependencies'] != dependency_versions():
        raise ValueError('Dependencies changed since manifest creation; do not mix environments on resume')


def _ordered_inputs(bundle: Bundle) -> list[ResearchInput]:
    if isinstance(bundle.plan, FiniteExperimentPlan) and bundle.plan.input_mode == 'fresh':
        return []
    priorities = {'alias_merge': 0, 'alias_distinct': 1}
    return sorted(bundle.plan.inputs, key=lambda sample: priorities.get(sample.sample_id, 2))


def _observe(bundle: Bundle, attempt_id: str, request: ModelRequest,
             provider: Provider, initial_count: int, limit: int | None,
             should_stop: Callable[[], bool] = lambda: False, *,
             commitment: dict[str, Any] | None = None) -> dict[str, Any]:
    existing = bundle.attempt(attempt_id)
    if existing is not None:
        return existing
    _checkpoint(should_stop)
    if limit is not None and bundle.attempt_count - initial_count >= limit:
        raise BudgetExceeded('Requested checkpoint reached; inspect artifacts before continuing')
    request_data = request.model_dump(mode='json')
    reserved = (bundle.reserve(attempt_id, request_data) if commitment is None
                else bundle.reserve(attempt_id, request_data, commitment=commitment))
    if not reserved:
        recovered = bundle.attempt(attempt_id)
        assert recovered is not None
        return recovered
    observation, _ = _invoke_provider(request, attempt_id, provider)
    if commitment is not None:
        observation['commitment'] = commitment
    bundle.complete(attempt_id, observation)
    return {**observation, 'attempt_id': attempt_id}


def _invoke_provider(request: ModelRequest, attempt_id: str, provider: Provider) -> tuple[dict[str, Any], float]:
    """Capture one reserved provider call without exposing exception messages."""
    with trace.generation(request, attempt_id) as generation:
        started = time.perf_counter()
        try:
            response = provider(request)
        except Exception as error:
            finished = time.perf_counter()
            provider_seconds = finished - started
            # Provider exception strings may contain request headers or credentials.
            observation: dict[str, Any] = {'status': 'provider_error', 'error_type': type(error).__name__}
            trace.generation_result(generation, None, provider_seconds, type(error).__name__)
        else:
            finished = time.perf_counter()
            provider_seconds = finished - started
            observation = {'status': 'completed', 'response': response.model_dump(mode='json')}
            trace.generation_result(generation, response, provider_seconds, None)
    return {**observation, 'provider_seconds': provider_seconds}, finished


def _run_pair(bundle: Bundle, sample: ResearchInput, provider: Provider,
              initial_count: int, limit: int | None,
              should_stop: Callable[[], bool], tracing: trace.ResearchTracing | None) -> None:
    assert sample.extraction is not None
    if not isinstance(bundle.plan, RunPlan) or bundle.plan.resolver == 'none':
        _save_baseline_if_needed(bundle, sample, tracing)
    repetitions = bundle.plan.resolution_repetitions
    for repetition in range(1, repetitions + 1):
        _checkpoint(should_stop)
        _run_resolution_repetition(
            bundle, sample, repetition, provider, initial_count, limit, should_stop, tracing
        )


def _save_baseline_if_needed(bundle: Bundle, sample: ResearchInput,
                             tracing: trace.ResearchTracing | None) -> None:
    baseline_id = f'{sample.sample_id}-noop'
    if bundle.has_result(baseline_id):
        return

    assert sample.extraction is not None
    with trace.observation(bundle, tracing, baseline_id,
                           sample_id=sample.sample_id, template_id=sample.sample_id):
        baseline, _ = _pipeline_result(sample, PipelineConfig(), mode='replay')
        _save_baseline(bundle, sample, baseline)
        _trace_result(baseline)


def _save_baseline(bundle: Bundle, sample: ResearchInput, baseline: ResearchResult) -> None:
    baseline_id = f'{sample.sample_id}-noop'
    baseline.configuration = 'noop'
    baseline.repetition = 0
    baseline.provider_seconds = 0
    baseline.resolution_seconds = 0
    baseline.edit_seconds = 0
    baseline.incremental_cost = 0
    baseline.usage = TokenUsage(input_tokens=0, output_tokens=0, cached_tokens=0)
    bundle.save_result(baseline_id, baseline.model_dump(mode='json'))


def _run_resolution_repetition(
    bundle: Bundle,
    sample: ResearchInput,
    repetition: int,
    provider: Provider,
    initial_count: int,
    limit: int | None,
    should_stop: Callable[[], bool],
    tracing: trace.ResearchTracing | None,
) -> None:
    attempt_id = f'{sample.sample_id}-resolve-{repetition}'
    if bundle.has_result(attempt_id):
        return

    observation: dict[str, Any] = {}
    observation_seconds = 0.0

    def resolve(request: ResolutionRequest) -> EndpointEdits:
        nonlocal observation, observation_seconds
        operational_request = resolution_model_request(request, bundle.plan.settings)
        with trace.span('Resolution'):
            started = time.perf_counter()
            observation = _observe(bundle, attempt_id, operational_request, provider, initial_count, limit, should_stop)
            observation_seconds = time.perf_counter() - started
            return EndpointEdits.model_validate(_observed_payload(observation))

    template_id = sample.sample_id.split('_fresh_')[0] if sample.cohort == 'fresh' else sample.sample_id
    with trace.observation(bundle, tracing, attempt_id, sample_id=sample.sample_id, template_id=template_id):
        result, _ = _pipeline_result(sample, PipelineConfig(resolver='generative'), mode='replay',
                                     resolution_provider=resolve,
                                     score_result=not getattr(bundle.plan, 'benchmark_v4_sha256', None))
        _save_resolution_result(bundle, repetition, attempt_id, result, observation, observation_seconds)
        _trace_result(result)


def _save_resolution_result(bundle: Bundle, repetition: int, attempt_id: str,
                            result: ResearchResult, observation: dict[str, Any],
                            observation_seconds: float) -> None:
    result.configuration = 'generative_full_source'
    result.repetition = repetition
    result.attempt_id = attempt_id
    result.provider_seconds = observation.get('provider_seconds')
    result.usage = TokenUsage.model_validate(observation.get('response', {}).get('usage', {}))
    result.incremental_cost = estimate_cost(result.usage, bundle.plan.pricing)
    if result.resolution_seconds is not None and result.provider_seconds is not None:
        # Replace observation I/O with the recorded call duration, also on resume.
        local_seconds = max(0, result.resolution_seconds - observation_seconds)
        result.resolution_seconds = local_seconds + result.provider_seconds
        if result.status not in ('provider_error', 'parse_error'):
            result.edit_seconds = local_seconds
        if result.extraction is not None:
            result.edits = observation['response']['payload']['edits']
    else:
        result.resolution_seconds = None
    bundle.save_result(attempt_id, result.model_dump(mode='json'))


class _ObservationFailure(Exception):
    def __init__(self, observation: dict[str, Any]):
        super().__init__('Provider observation unavailable')
        self.observation = observation


def _observed_payload(observation: dict[str, Any]) -> object:
    if observation['status'] != 'completed' or observation['response'].get('payload') is None:
        raise _ObservationFailure(observation)
    return observation['response']['payload']


def _base_result(sample: ResearchInput) -> ResearchResult:
    return ResearchResult(
        sample_id=sample.sample_id,
        case_id=sample.case_id,
        cohort=sample.cohort,
    )


def _replay_only(source: str) -> ExtractionResult:
    raise RuntimeError('Frozen research inputs must use explicit replay')


def _pipeline_result(
    sample: ResearchInput,
    config: PipelineConfig,
    *,
    mode: Literal['live', 'replay'],
    extractor: Callable[[str], ExtractionResult] = _replay_only,
    resolution_provider: ResolutionProvider | None = None,
    source_extractor: Callable[[list[Source]], SourcedExtractionResult] | None = None,
    score_result: bool = True,
) -> tuple[ResearchResult, ExtractionResult | SourcedExtractionResult | None]:
    if sample.sources is not None:
        return _sourced_pipeline_result(sample, config, mode=mode, source_extractor=source_extractor,
                                        resolution_provider=resolution_provider, score_result=score_result)
    result = _base_result(sample)
    started = time.perf_counter()

    def timed_graph(candidates: list[RelationshipCandidate], *, document: str,
                    source_text: str) -> CanonicalGraph:
        result.resolution_seconds = time.perf_counter() - started
        graph_started = time.perf_counter()
        try:
            with trace.span('Deterministic Graph Construction'):
                return build_graph(candidates, document=document, source_text=source_text)
        finally:
            result.graph_seconds = time.perf_counter() - graph_started
            result.downstream_seconds = result.graph_seconds

    pipeline = Pipeline(config, extractor=extractor,
                        resolution_provider=resolution_provider, graph_builder=timed_graph)
    input = PipelineInput(source_text=sample.source, document='source.txt')
    try:
        if mode == 'live':
            output = pipeline.run(input)
        else:
            assert sample.extraction is not None
            output = pipeline.run_from_extraction(input, sample.extraction)
    except PipelineExecutionError as error:
        if error.stage == 'resolution':
            result.resolution_seconds = time.perf_counter() - started
        if isinstance(error.__cause__, BudgetExceeded):
            raise error.__cause__
        _record_pipeline_failure(result, error)
        if error.resolved is not None:
            _record_prediction(result, sample, error.resolved)
        return result, error.extracted
    _record_prediction(result, sample, output.resolved)
    result.graph = output.graph
    _evaluate(result, sample)
    return result, output.extracted


def _record_pipeline_failure(result: ResearchResult, error: PipelineExecutionError) -> None:
    cause = error.__cause__
    if isinstance(cause, _ObservationFailure):
        observation = cause.observation
        if observation['status'] != 'completed':
            result.status = observation['status']
            result.stage = 'provider'
            result.error_type = observation.get('error_type')
        else:
            result.status = 'parse_error'
            result.stage = 'parse'
            result.error_type = observation['response'].get('error_type')
        return
    result.error_type = type(cause).__name__
    if error.stage == 'graph':
        result.status, result.stage = 'graph_error', 'graph'
    elif error.stage == 'resolution':
        result.status, result.stage = 'edit_error', 'edits'
    else:
        result.status, result.stage = 'unavailable', 'extraction'


def _record_prediction(result: ResearchResult, sample: ResearchInput,
                       extraction: ExtractionResult | SourcedExtractionResult) -> None:
    if isinstance(extraction, SourcedExtractionResult):
        result.sourced_extraction = extraction
        result.extraction = _legacy_projection(extraction)
        return
    result.extraction = extraction
    diagnostics = identity_diagnostics(sample, extraction)
    result.identity = IdentityDiagnostics.model_validate(diagnostics) if diagnostics is not None else None


def _evaluate(result: ResearchResult, sample: ResearchInput) -> None:
    assert result.graph is not None and result.graph_seconds is not None
    started = time.perf_counter()
    try:
        with trace.span('Evaluation', as_type='evaluator'):
            _evaluate_graph_and_sources(result, sample)
    except ValueError as error:
        result.evaluation_seconds = time.perf_counter() - started
        result.status = 'evaluation_error'
        result.stage = 'evaluation'
        result.error_type = type(error).__name__
    else:
        result.evaluation_seconds = time.perf_counter() - started
    result.downstream_seconds = result.graph_seconds + result.evaluation_seconds


def _evaluate_graph_and_sources(result: ResearchResult, sample: ResearchInput) -> None:
    assert result.graph is not None
    with trace.span('Graph correctness and approved provenance', as_type='evaluator'):
        evaluation = evaluate_graph(result.graph, sample.truth)
        result.evaluation = evaluation
        trace.outcome(tp=evaluation.tp, fp=evaluation.fp, fn=evaluation.fn,
                      provenance_passed=evaluation.provenance_passed,
                      provenance_failed=evaluation.provenance_failed)
    if result.state is not None and sample.source_evidence is not None:
        with trace.span('Source attribution', as_type='evaluator'):
            attribution = diagnose_source_attribution(result.state, sample.truth, sample.source_evidence)
            result.source_attribution = attribution
            trace.outcome(assessed=attribution.assessed, passed=attribution.passed, failed=attribution.failed)


def _trace_result(result: ResearchResult) -> None:
    trace.outcome(status=result.status, stage=result.stage)
    if result.error_type is not None:
        trace.mark_error(result.error_type)


def _fresh_inputs(bundle: Bundle, provider: Provider, initial_count: int,
                  limit: int | None, should_stop: Callable[[], bool],
                  tracing: trace.ResearchTracing | None) -> Iterator[ResearchInput]:
    if not bundle.plan.fresh_extractions:
        return
    include_baseline = not isinstance(bundle.plan, RunPlan) or bundle.plan.resolver == 'none'
    for template, sample_id in _fresh_templates(bundle):
        _checkpoint(should_stop)
        sample = _fresh_sample(template, sample_id)
        attempt_id = f'{sample_id}-extraction'
        baseline_id = f'{sample_id}-noop'
        shared_tracing = tracing if not include_baseline and (
            tracing is not None and bundle.attempt(attempt_id) is None) else None

        def payload(request: ModelRequest) -> object:
            with trace.observation(bundle, shared_tracing, attempt_id, sample_id=sample_id,
                                   template_id=template.sample_id, shared_extraction=True):
                with trace.span('Semantic Extraction'):
                    observation = _observe(bundle, attempt_id, request, provider, initial_count, limit, should_stop)
                    return _observed_payload(observation)

        def extract(source: str) -> ExtractionResult:
            return ExtractionResult.model_validate(payload(
                ModelRequest(stage='extraction', source=source, settings=bundle.plan.settings)))

        def extract_sources(sources: list[Source]) -> SourcedExtractionResult:
            plan = bundle.plan
            return SourcedExtractionResult.model_validate(payload(ModelRequest(stage='extraction',
                source=sample.source, sources=sources, settings=plan.settings,
                extractor_version=plan.extractor_version if isinstance(plan, RunPlan) else 'v1')))

        baseline_tracing = tracing if include_baseline and not bundle.has_result(baseline_id) else None
        with trace.observation(bundle, baseline_tracing, baseline_id, sample_id=sample_id,
                               template_id=template.sample_id):
            baseline, extracted = _pipeline_result(sample, PipelineConfig(), mode='live', extractor=extract,
                                                   source_extractor=extract_sources,
                                                   score_result=not getattr(bundle.plan, 'benchmark_v4_sha256', None))
            _trace_result(baseline)
        if extracted is None:
            _save_unavailable_fresh_results(bundle, sample)
            continue
        if isinstance(extracted, SourcedExtractionResult):
            sample.sourced_extraction = extracted
            sample.extraction = _legacy_projection(extracted)
        else:
            sample.extraction = extracted
        _save_fresh_input_snapshot(bundle, sample)
        if include_baseline and not bundle.has_result(f'{sample_id}-noop'):
            _save_baseline(bundle, sample, baseline)
        yield sample


def _fresh_templates(bundle: Bundle) -> Iterator[tuple[ResearchInput, str]]:
    if isinstance(bundle.plan, RunPlan):
        for template in bundle.plan.inputs:
            for index in range(1, bundle.plan.fresh_extractions + 1):
                yield template, f'{template.sample_id}_fresh_{index:02d}'
        return
    template = next(sample for sample in bundle.plan.inputs if sample.case_id == 'case_03')
    for index in range(1, bundle.plan.fresh_extractions + 1):
        yield template, f'fresh_{index:02d}'


def _fresh_sample(template: ResearchInput, sample_id: str) -> ResearchInput:
    origin_hashes = {
        name: digest
        for name, digest in template.origin_hashes.items()
        if name not in ('extraction.json', 'expected_source_extraction.json', 'annotations.json')
    }
    return template.model_copy(update={
        'sample_id': sample_id,
        'cohort': 'fresh',
        'annotations': None,
        'historical': None,
        'extraction': None,
        'sourced_extraction': None,
        'origin_hashes': origin_hashes,
    })


def _save_unavailable_fresh_results(bundle: Bundle, sample: ResearchInput) -> None:
    result_variants: list[
        tuple[str, Literal['noop', 'generative_full_source'], int]
    ] = []
    if not isinstance(bundle.plan, RunPlan) or bundle.plan.resolver == 'none':
        result_variants.append(('noop', 'noop', 0))
    repetitions = bundle.plan.resolution_repetitions
    result_variants.extend(
        (f'resolve-{repetition}', 'generative_full_source', repetition)
        for repetition in range(1, repetitions + 1)
    )
    for suffix, configuration, repetition in result_variants:
        result_id = f'{sample.sample_id}-{suffix}'
        if bundle.has_result(result_id):
            continue
        unavailable = _base_result(sample)
        unavailable.status = 'unavailable'
        unavailable.stage = 'extraction'
        unavailable.configuration = configuration
        unavailable.repetition = repetition
        bundle.save_result(result_id, unavailable.model_dump(mode='json'))


def _save_fresh_input_snapshot(bundle: Bundle, sample: ResearchInput) -> None:
    snapshot = bundle.path / 'fresh_inputs' / f'{sample.sample_id}.json'
    if not snapshot.exists():
        write_json_once(snapshot, sample.model_dump(mode='json'))


def _checkpoint(should_stop: Callable[[], bool]) -> None:
    if should_stop():
        raise BudgetExceeded('Stopped after the current attempt; explicit continuation required')


def _legacy_projection(extraction: SourcedExtractionResult) -> ExtractionResult:
    """Expose legacy diagnostics without using the lossy projection for construction."""
    return ExtractionResult.model_validate(dict(relationships=[
        item.model_dump(exclude={'source_id'}) for item in extraction.relationships]))


def _sourced_pipeline_result(sample: ResearchInput, config: PipelineConfig, *,
                             mode: Literal['live', 'replay'],
                             source_extractor: Callable[[list[Source]], SourcedExtractionResult] | None,
                             resolution_provider: ResolutionProvider | None,
                             score_result: bool,
) -> tuple[ResearchResult, SourcedExtractionResult | None]:
    result = _base_result(sample)
    assert sample.sources is not None
    started = time.perf_counter()
    graph_started = started
    resolution_started = started

    def timed_extract(sources: list[Source]) -> SourcedExtractionResult:
        nonlocal graph_started, resolution_started
        assert source_extractor is not None
        extracted = source_extractor(sources)
        resolution_started = time.perf_counter()
        graph_started = resolution_started
        return extracted

    def timed_state(candidates: list[SourcedRelationshipCandidate], *,
                    sources: list[Source]) -> CanonicalState:
        nonlocal graph_started
        graph_started = time.perf_counter()
        result.resolution_seconds = graph_started - resolution_started if config.resolver == 'generative' else 0
        try:
            with trace.span('Deterministic Graph Construction'):
                return build_canonical_state(candidates, sources=sources)
        finally:
            result.graph_seconds = time.perf_counter() - graph_started

    pipeline = Pipeline(config, source_extractor=timed_extract if source_extractor is not None else None,
                        resolution_provider=resolution_provider, state_builder=timed_state)
    try:
        if mode == 'live':
            output = pipeline.run_sources(sample.sources)
        else:
            if sample.sourced_extraction is None:
                raise ValueError('Source-aware replay requires explicitly attributed extraction')
            output = pipeline.run_from_sourced_extraction(sample.sources, sample.sourced_extraction)
    except PipelineExecutionError as error:
        if error.stage == 'resolution':
            result.resolution_seconds = time.perf_counter() - resolution_started
        if isinstance(error.__cause__, BudgetExceeded):
            raise error.__cause__
        _record_pipeline_failure(result, error)
        if error.resolved is not None:
            _record_prediction(result, sample, error.resolved)
        extracted = error.extracted if isinstance(error.extracted, SourcedExtractionResult) else None
        return result, extracted
    result.graph_seconds = time.perf_counter() - graph_started
    result.downstream_seconds = result.graph_seconds
    _record_prediction(result, sample, output.resolved)
    result.state = output.state
    result.graph = output.graph
    if score_result:
        _evaluate(result, sample)
    return result, output.extracted
