"""Verify one frozen matrix and replay its retained outcomes without a provider."""
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from private_client_graph.extraction import sourced_extraction_prompt
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerRole, worker_prompt
from private_client_graph.extraction.reflector_exact_edge import reflection_prompt_for_version
from private_client_graph.resolution import EndpointEdits, RESOLUTION_PROMPT, ResolutionRequest, resolve_sourced_generative

from pydantic import ValidationError

from benchmark_v3.evaluation_protocol import Unavailable, UnavailablePrediction
from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult
from .artifacts import Bundle, benchmark_v4_scoring_digest, benchmark_v4_scoring_identity, checksum
from .benchmark_v4 import BenchmarkWorkload
from .benchmark_v4_discovery_origin import DiscoveryOrigin, ReflectionOrigin, verify_discovery_origin
from .benchmark_v4_origin import ExtractionOrigin, verify_extraction_origin
from .inputs import ResearchInput
from .benchmark_v4_scoring import MixedEvaluation, Prediction, evaluate_benchmark_v4
from .live_accounting import verify_retained_attempt
from .provider import ModelRequest, reconciliation_prompt, resolution_model_request
from .recovery_inputs import RecoveryOrigin
from .completeness import CompletenessOrigin, build_completeness_result, verify_completeness_origin
from .results import ResearchResult
from .run_plan import ObservationSlot, RunPlan


@dataclass(frozen=True)
class VerifiedV4Run:
    evaluation: MixedEvaluation
    results: dict[str, ResearchResult]
    predictions: dict[str, Prediction]
    origin: ExtractionOrigin | DiscoveryOrigin | ReflectionOrigin | RecoveryOrigin | CompletenessOrigin | None


def require_frozen_plan(bundle: Bundle, workload: BenchmarkWorkload) -> RunPlan:
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not plan.benchmark_v4_sha256:
        raise ValueError('Expected a frozen Benchmark v4 Run')
    workload.require_plan_inputs(plan.benchmark_v4_sha256, plan.inputs)
    provenance = bundle.manifest['provenance']
    frozen_scorer = benchmark_v4_scoring_identity(provenance.get('benchmark_v4_scoring_sha256', ''))
    if frozen_scorer != benchmark_v4_scoring_identity(benchmark_v4_scoring_digest()):
        raise ValueError('Benchmark v4 scorer differs from the frozen Run')
    if provenance.get('extractor_version', 'v1') != plan.extractor_version:
        raise ValueError('Benchmark v4 extractor version differs from the frozen Run')
    if plan.is_evidence_recovery or plan.is_completeness:
        return plan
    prompts = provenance['prompt_hashes']
    if plan.is_parallel_discovery or plan.retained_discovery_lineage is not None:
        assert plan.agent_design is not None
        for role in WORKER_ROLES:
            prompt = worker_prompt(role)
            digest = checksum(prompt.encode())
            if (provenance['prompts'].get(role) != prompt or prompts.get(role) != digest
                    or plan.agent_design.prompt_hashes.get(role) != digest):
                raise ValueError('Parallel Discovery worker prompt differs from the frozen Run')
        if plan.is_reconciliation:
            prompt = reconciliation_prompt(hybrid=plan.uses_final_supported_response,
                                           commitment=plan.agent_design.prompt_hashes['reconciliation'],
                                           retrieved=plan.is_retrieved_reconciliation)
            if (provenance['prompts'].get('reconciliation') != prompt
                    or prompts.get('reconciliation') != checksum(prompt.encode())):
                raise ValueError('Reconciliation prompt differs from the frozen Run')
        if plan.is_reflection:
            prompt = reflection_prompt_for_version(plan.benchmark_design().label.version)
            if provenance['prompts'].get('reflection') != prompt or prompts.get('reflection') != checksum(prompt.encode()):
                raise ValueError('Reflection prompt differs from the frozen Run')
        return plan
    prompt = sourced_extraction_prompt(plan.extractor_version)
    if (prompts.get('sourced_extraction') != checksum(prompt.encode())
            or provenance['prompts'].get('sourced_extraction') != prompt):
        raise ValueError('Benchmark v4 extraction prompt differs from the frozen Run')
    if plan.resolver == 'generative' and prompts.get('resolution') != checksum(RESOLUTION_PROMPT.encode()):
        raise ValueError('Benchmark v4 resolution prompt differs from the frozen Run')
    return plan


def graph_stage_complete(bundle: Bundle) -> bool:
    checkpoint = bundle.path / 'graph-complete.json'
    if not checkpoint.is_file():
        return False
    if json.loads(checkpoint.read_text()) != checksum((bundle.path / 'manifest.json').read_bytes()):
        raise ValueError('Graph completion does not match the frozen Run')
    return True


def evaluate_retained_run(bundle: Bundle, workload: BenchmarkWorkload, *,
                          attempts: Sequence[dict], execution_locked: bool = False) -> VerifiedV4Run:
    if isinstance(bundle.plan, RunPlan) and bundle.plan.retrieval is not None and not execution_locked:
        from .live_accounting import retained_run_attempts

        with bundle.execution_lock(read_only=True):
            snapshot, reasons = retained_run_attempts(bundle)
            if reasons:
                raise ValueError('Retrieved reconciliation has incomplete attempt custody')
            return evaluate_retained_run(bundle, workload, attempts=snapshot, execution_locked=True)
    plan = require_frozen_plan(bundle, workload)
    if plan.retrieval is not None:
        from .retrieval_execution import verify_registered_binding

        verify_registered_binding(plan.retrieval)
    origin: ExtractionOrigin | DiscoveryOrigin | ReflectionOrigin | RecoveryOrigin | CompletenessOrigin | None
    if plan.is_completeness:
        origin = verify_completeness_origin(bundle, workload)
    elif plan.is_evidence_recovery:
        from .recovery_origin import verify_recovery_origin
        origin = verify_recovery_origin(bundle, workload)
    else:
        origin = (verify_discovery_origin(bundle, workload) if plan.retained_discovery_lineage is not None
                  else verify_extraction_origin(bundle, workload))
    lifecycle = [json.loads(path.read_text()) for path in (bundle.path / 'lifecycle').glob('*.json')]
    current = max(lifecycle, key=lambda row: row['at']) if lifecycle else {'state': 'frozen'}
    active = f"{bundle.path.name}-{current['invocation']}" if current['state'] in ('running', 'stopping') else None
    retained = _indexed(attempts, 'attempt_id')
    indexed_results = _indexed(bundle.results(), 'sample_id')
    predictions: dict[str, Prediction] = {}
    results: dict[str, ResearchResult] = {}
    verified_invocations: set[str] = set()

    for item, template, slot in zip(workload.roster.inputs, plan.inputs, plan.planned_slots, strict=True):
        data = indexed_results.pop(slot.sample_id, None)
        result = ResearchResult.model_validate(data) if data is not None else None
        if result is not None:
            if (result.case_id, result.configuration, result.repetition) != (
                    slot.case_id, slot.configuration, slot.repetition):
                raise ValueError('Retained Benchmark v4 result differs from its frozen observation slot')
            results[item.id] = result
        if isinstance(origin, CompletenessOrigin):
            prediction = _retained_completeness(bundle, plan, origin, slot, result, retained, verified_invocations)
        elif isinstance(origin, RecoveryOrigin):
            prediction = _retained_recovery(bundle, plan, origin, slot, result, retained, verified_invocations)
        elif isinstance(origin, ReflectionOrigin):
            attempt = (_take_attempt(bundle, retained, slot.reflection_attempt_id, verified_invocations)
                       if slot.reflection_attempt_id is not None else None)
            prediction = _retained_reflection(plan, origin, slot, result, attempt, active)
        elif isinstance(origin, DiscoveryOrigin):
            attempt = (_take_attempt(bundle, retained, slot.reconciliation_attempt_id, verified_invocations)
                       if slot.reconciliation_attempt_id is not None else None)
            request = None
            if plan.retrieval is not None:
                request = _verify_retrieved_request(bundle, plan, origin, template.sample_id, slot, attempt)
            prediction = _retained_reconciliation(plan, origin, slot, result, attempt, active, verified_request=request)
        elif slot.worker_attempt_ids is not None:
            worker_attempts = {}
            for role, worker_attempt_id in slot.worker_attempt_ids.items():
                attempt = _take_attempt(bundle, retained, worker_attempt_id, verified_invocations)
                if attempt is not None:
                    worker_attempts[role] = attempt
            prediction = _retained_parallel(plan, template, slot, result, worker_attempts, active)
        else:
            attempt_id = slot.observation_id if origin else slot.extraction_attempt_id
            assert attempt_id is not None
            attempt = _take_attempt(bundle, retained, attempt_id, verified_invocations)
            if origin is None:
                request = ModelRequest(stage='extraction', source=template.source, sources=template.sources,
                                       settings=plan.settings, extractor_version=plan.extractor_version)
                _verify_request(attempt, request)
                prediction = _retained_prediction(result, attempt, active)
            else:
                prediction = _retained_resolution(plan, slot.sample_id, origin, result, attempt, active,
                                                  started=current['state'] != 'frozen')
        if prediction is not None:
            predictions[item.id] = prediction
    if retained or indexed_results:
        raise ValueError('Retained Run contains records outside the Benchmark v4 matrix')

    mixed = evaluate_benchmark_v4(workload, predictions,
        observation_origin='live' if plan.execution_mode == 'live' else 'offline_fixture',
        complete=current['state'] == 'complete' or (
            plan.unified_benchmark_execution and graph_stage_complete(bundle)))
    mixed.summary.scoring_sha256 = benchmark_v4_scoring_identity(
        bundle.manifest['provenance']['benchmark_v4_scoring_sha256'])
    for item, template in zip(workload.roster.inputs, plan.inputs, strict=True):
        outcome = mixed.qualified.conditions.get(item.id, mixed.consensus)
        result = results.get(item.id)
        if result is not None and result.evaluation is not None:
            raise ValueError('Benchmark v4 must use its verified scope-specific scoring contract')
        if outcome.outcome == 'scored':
            assert result is not None and result.sourced_extraction is not None and template.sources is not None
            expected = build_canonical_state(result.sourced_extraction.relationships, sources=template.sources)
            if result.state != expected or result.graph != reconstruct_graph(expected):
                raise ValueError('Retained Benchmark v4 graph differs from deterministic construction')
        elif result is not None and (result.state is not None or result.graph is not None):
            raise ValueError('An unavailable Benchmark v4 graph has a stored constructed state')
    return VerifiedV4Run(mixed, results, predictions, origin)


def _take_attempt(bundle: Bundle, retained: dict[str, dict], attempt_id: str,
                  verified_invocations: set[str]) -> dict | None:
    attempt = retained.pop(attempt_id, None)
    if attempt is not None and bundle.plan.kind == 'live_experiment':
        verify_retained_attempt(bundle, attempt_id, attempt, verified_invocations)
    return attempt


def _retained_completeness(bundle: Bundle, plan: RunPlan, origin: CompletenessOrigin, slot: ObservationSlot,
                           result: ResearchResult | None, retained: dict[str, dict],
                           verified_invocations: set[str]) -> Prediction | None:
    attempt = (_take_attempt(bundle, retained, slot.completeness_attempt_id, verified_invocations)
               if slot.completeness_attempt_id else None)
    selection = (_take_attempt(bundle, retained, slot.completeness_selection_attempt_id, verified_invocations)
                 if slot.completeness_selection_attempt_id else None)
    expected = build_completeness_result(plan, origin, slot, attempt, selection)
    timing = {'graph_seconds', 'downstream_seconds'}
    if result is not None and (expected is None or expected.model_dump(exclude=timing) != result.model_dump(exclude=timing)):
        raise ValueError('Retained completeness result differs from its sealed attempts')
    if result is None:
        return None
    return origin.unavailable.get(slot.sample_id) or result.sourced_extraction


def _retained_recovery(bundle: Bundle, plan: RunPlan, origin: RecoveryOrigin, slot: ObservationSlot,
                       result: ResearchResult | None, retained: dict[str, dict], invocations: set[str]
                       ) -> Prediction | None:
    from .recovery_run import build_recovery_result, verify_replayed_result, verify_retained_search

    expected = build_recovery_result(origin, slot, plan.settings,
        lambda attempt_id, request: _take_attempt(bundle, retained, attempt_id, invocations),
        record_search=lambda identity, search: verify_retained_search(bundle, identity, search))
    if result is not None:
        verify_replayed_result(result, expected)
    condition = origin.conditions[slot.sample_id]
    if condition.commitment.inherited_status is not None:
        return UnavailablePrediction(cast(Unavailable, condition.commitment.inherited_status), condition.inherited_error)
    return result.sourced_extraction if result is not None else None


def _verify_retrieved_request(bundle: Bundle, plan: RunPlan, origin: DiscoveryOrigin, condition_id: str,
                              slot: ObservationSlot, attempt: dict | None) -> ModelRequest | None:
    from .retrieval_execution import verify_registered_condition
    from .retrieval_run import attempt_commitment, verify_treatment_attempt

    assert plan.retrieval is not None and plan.run_id is not None
    prepared = verify_registered_condition(plan.retrieval, plan.run_id, condition_id,
        origin.lineage.conditions[condition_id], origin.packets.get(slot.sample_id), plan.settings)
    if attempt is not None:
        if prepared is None or slot.reconciliation_attempt_id is None:
            raise ValueError('A retrieved reconciliation attempt has no verified request')
        verify_treatment_attempt(bundle, slot.reconciliation_attempt_id, attempt, prepared.request,
                                 attempt_commitment(plan.retrieval.conditions[condition_id]))
    return prepared.request if prepared is not None else None


def _retained_reconciliation(plan: RunPlan, origin: DiscoveryOrigin, slot: ObservationSlot,
                             result: ResearchResult | None, attempt: Mapping[str, Any] | None,
                             active: str | None, *, verified_request: ModelRequest | None = None) -> Prediction | None:
    from .reconciliation_replay import build_reconciliation_result

    expected = build_reconciliation_result(plan, origin, slot, attempt, verified_request=verified_request)
    if result is not None:
        fields = {'graph_seconds', 'downstream_seconds'}
        if expected is None or expected.model_dump(exclude=fields) != result.model_dump(exclude=fields):
            raise ValueError('Retained reconciliation result differs from its sealed attempt')
    if slot.sample_id in origin.unavailable:
        return origin.unavailable[slot.sample_id]
    if expected is not None and expected.error_type == 'ReconciliationRequestEnvelopeOverflow':
        return UnavailablePrediction('validation_failure', expected.error_type)
    if expected is None or attempt is None:
        return None
    if attempt['status'] != 'completed':
        return _failed_attempt(attempt, active)
    if expected.sourced_extraction is None:
        return UnavailablePrediction('parse_failure', expected.error_type)
    # A sealed response alone cannot publish a graph. Continuation can rebuild it.
    return expected.sourced_extraction if result is not None else None


def _retained_reflection(plan: RunPlan, origin: ReflectionOrigin, slot: ObservationSlot,
                         result: ResearchResult | None, attempt: Mapping[str, Any] | None,
                         active: str | None) -> Prediction | None:
    from .reflection_replay import build_reflection_result

    expected = build_reflection_result(plan, origin, slot, attempt)
    if result is not None:
        fields = {'graph_seconds', 'downstream_seconds'}
        if expected is None or expected.model_dump(exclude=fields) != result.model_dump(exclude=fields):
            raise ValueError('Retained reflection result differs from its sealed attempt')
    if slot.sample_id in origin.unavailable:
        return origin.unavailable[slot.sample_id]
    if expected is None or attempt is None:
        return None
    if attempt['status'] != 'completed':
        return _failed_attempt(attempt, active)
    if expected.status == 'graph_error':
        return UnavailablePrediction('validation_failure', expected.error_type)
    if expected.status == 'provider_error':
        return UnavailablePrediction('provider_failure', expected.error_type)
    if expected.sourced_extraction is None:
        return UnavailablePrediction('parse_failure', expected.error_type)
    return expected.sourced_extraction if result is not None else None


def _retained_parallel(plan: RunPlan, template: ResearchInput, slot: ObservationSlot,
                       result: ResearchResult | None, attempts: Mapping[WorkerRole, Mapping[str, Any]],
                       active: str | None) -> Prediction | None:
    from .parallel_discovery_replay import build_parallel_result, worker_request

    for role, attempt in attempts.items():
        _verify_request(attempt, worker_request(role, template, plan.settings))
    if result is None:
        settled = {role: attempt for role, attempt in attempts.items()
                   if attempt['status'] != 'uncertain' or active is None or attempt.get('authorization') != active}
        if not settled:
            return None
        expected = build_parallel_result(template, slot, settled, pricing=plan.pricing)
        return _parallel_worker_failure(expected)
    if not attempts:
        raise ValueError('Retained Parallel Discovery result has no worker receipts')
    expected = build_parallel_result(template, slot, attempts, pricing=plan.pricing)
    # Wall-clock construction duration is operational metadata. The pair duration
    # remains bound to the original worker receipts and is part of the audit.
    if result.model_dump(exclude={'graph_seconds', 'downstream_seconds'}) != expected.model_dump(
            exclude={'graph_seconds', 'downstream_seconds'}):
        raise ValueError('Retained Parallel Discovery result differs from its worker receipts')
    if expected.sourced_extraction is not None:
        return expected.sourced_extraction
    return _parallel_worker_failure(expected) or UnavailablePrediction('uncertain')


def _parallel_worker_failure(result: ResearchResult) -> UnavailablePrediction | None:
    if result.status == 'provider_error':
        return UnavailablePrediction('provider_failure', result.error_type)
    if result.status == 'parse_error':
        return UnavailablePrediction('parse_failure', result.error_type)
    if result.status == 'uncertain':
        return UnavailablePrediction('uncertain')
    return None


def _indexed(records: Sequence[dict], field: str) -> dict[str, dict]:
    indexed = {record[field]: record for record in records}
    if len(indexed) != len(records):
        raise ValueError('Duplicate Benchmark v4 retained record identity')
    return indexed


def _retained_prediction(result: ResearchResult | None, attempt: Mapping[str, Any] | None,
                         active: str | None) -> Prediction | None:
    if attempt is None:
        if result is not None:
            raise ValueError('Benchmark v4 result has no retained extraction attempt')
        return None
    if attempt['status'] != 'completed':
        return _failed_attempt(attempt, active)
    response = attempt.get('response', {})
    try:
        # A worker can stop after retaining the attempt and before saving the result.
        parsed = SourcedExtractionResult.model_validate(response.get('payload'))
    except ValidationError:
        return UnavailablePrediction('parse_failure', response.get('error_type') or 'ValidationError')
    if result is None:
        return None
    if result.sourced_extraction != parsed:
        raise ValueError('Retained Benchmark v4 prediction differs from the extraction receipt')
    return parsed


def _retained_resolution(plan: RunPlan, identity: str, origin: ExtractionOrigin,
                         result: ResearchResult | None, attempt: Mapping[str, Any] | None,
                         active: str | None, *, started: bool) -> Prediction | None:
    if identity in origin.unavailable:
        if attempt is not None or result is not None:
            raise ValueError('Resolver ran without a usable Benchmark v4 extraction')
        if not started:
            return None
        upstream = origin.unavailable[identity]
        reason = f'Inherited extraction unavailable ({upstream.error_type or upstream.outcome})'
        return UnavailablePrediction(upstream.outcome, reason)
    if attempt is None:
        if result is not None:
            raise ValueError('Benchmark v4 result has no retained resolution attempt')
        return None

    sample = origin.samples[identity]
    response = attempt.get('response', {})
    try:
        resolved = _replay_resolution(plan, sample, attempt)
    except ValidationError:
        return UnavailablePrediction('parse_failure', response.get('error_type') or 'ValidationError')
    except _InvalidResolverEdits:
        return UnavailablePrediction('parse_failure', 'Invalid resolver endpoint edits')
    if attempt['status'] != 'completed':
        return _failed_attempt(attempt, active)
    if result is None:
        return None
    if result.sourced_extraction != resolved or result.edits != response['payload']['edits']:
        raise ValueError('Retained Benchmark v4 prediction differs from the resolution receipt')
    return resolved


class _InvalidResolverEdits(ValueError):
    pass


def _replay_resolution(plan: RunPlan, sample: ResearchInput, attempt: Mapping[str, Any]) -> SourcedExtractionResult:
    assert sample.sourced_extraction is not None and sample.sources is not None

    def edits(request: ResolutionRequest) -> EndpointEdits:
        _verify_request(attempt, resolution_model_request(request, plan.settings))
        if attempt['status'] != 'completed':
            return EndpointEdits(edits=[])
        return EndpointEdits.model_validate(attempt.get('response', {}).get('payload'))

    try:
        return resolve_sourced_generative(sample.sourced_extraction, sample.sources, edits)
    except ValidationError:
        raise
    except ValueError as error:
        # Request mismatch is an integrity error, whereas inadmissible model edits are an observation failure.
        if isinstance(error, _RequestMismatch):
            raise
        raise _InvalidResolverEdits from error


class _RequestMismatch(ValueError):
    pass


def _verify_request(attempt: Mapping[str, Any] | None, request: ModelRequest) -> None:
    if attempt is not None and attempt.get('request') != request.model_dump(mode='json'):
        raise _RequestMismatch('Retained Benchmark v4 request differs from its frozen inputs')


def _failed_attempt(attempt: Mapping[str, Any], active: str | None) -> UnavailablePrediction | None:
    if attempt['status'] == 'uncertain':
        if active is not None and attempt.get('authorization') == active:
            return None
        return UnavailablePrediction('uncertain')
    if attempt['status'] == 'provider_error':
        return UnavailablePrediction('provider_failure', attempt.get('error_type'))
    raise ValueError('Unknown Benchmark v4 attempt status')
