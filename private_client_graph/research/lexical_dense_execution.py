"""Place verified lexical–dense requests in the existing retained review workflow."""
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING
from uuid import uuid4
import os

from .agent_designs import LEXICAL_DENSE_HYBRID_RECONCILIATION
from .artifacts import Bundle, write_json_once
from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .dense_encoder import trusted_encoder
from .execution import Execution, Provider
from .lexical_dense_contracts import FrozenLexicalDenseRetrievalPlan
from .lexical_dense_run import (
    LexicalDenseTiming, capture_verification_timings, freeze_lexical_dense_retrieval, verify_lexical_dense_condition,
)
from .provider import ModelSettings
from .reconciliation_replay import build_reconciliation_result
from .results import ResearchResult
from .retained_review import execute_retained_conditions, retained_review_verification
from .retrieval_run import attempt_commitment, verify_treatment_attempt
from .run_plan import ObservationSlot, RunPlan

if TYPE_CHECKING:
    from .tracing import ResearchTracing


def plan_lexical_dense_retrieval(run_id: str, origin: DiscoveryOrigin, settings: ModelSettings,
                                 profile: dict | None = None) -> FrozenLexicalDenseRetrievalPlan:
    if profile is None:
        return freeze_lexical_dense_retrieval(run_id, origin, settings)
    started = perf_counter()
    timings: dict[str, LexicalDenseTiming] = {}
    result = freeze_lexical_dense_retrieval(run_id, origin, settings, timings)
    profile.update(phase_report('preview' if run_id == 'preview' else 'freeze', started, timings))
    return result


def execute_lexical_dense_reconciliation(bundle: Bundle, *, provider: Provider, origin: DiscoveryOrigin,
                                         max_new_attempts: int | None, should_stop: Callable[[], bool],
                                         tracing: 'ResearchTracing | None') -> dict:
    plan = bundle.plan
    if (not isinstance(plan, RunPlan) or not isinstance(origin, DiscoveryOrigin)
            or plan.benchmark_design().label.id != LEXICAL_DENSE_HYBRID_RECONCILIATION
            or plan.agent_design != plan.benchmark_design().commit()
            or not isinstance(plan.retrieval, FrozenLexicalDenseRetrievalPlan) or plan.run_id is None):
        raise ValueError('Lexical–dense execution requires its frozen Agent Design and verified Discovery origin')
    frozen, run_id = plan.retrieval, plan.run_id
    verify = retained_review_verification(bundle)

    def verify_roster() -> None:
        started = perf_counter()
        with capture_verification_timings() as timings:
            verify()
        record_lexical_dense_timing(bundle.path, phase_report('execution_roster_replay', started, timings))

    def review(slot: ObservationSlot, execution: Execution) -> ResearchResult:
        condition = slot.sample_id.removesuffix('_fresh_01')
        started = perf_counter()
        derived = verify_lexical_dense_condition(frozen, run_id, condition, origin.lineage.conditions[condition],
                                                 origin.packets.get(slot.sample_id), plan.settings)
        observed = {condition: derived.timing} if derived.timing is not None else {}
        record_lexical_dense_timing(bundle.path, phase_report('pre_dispatch_verification', started, observed))
        request = derived.prepared.request if derived.prepared is not None else None
        attempt = None
        if slot.reconciliation_attempt_id is not None:
            if request is None:
                raise ValueError('Lexical–dense reconciliation slot has no independently verified request')
            commitment = attempt_commitment(frozen.conditions[condition])
            attempt = execution.observe(slot.reconciliation_attempt_id, request, commitment=commitment)
            verify_treatment_attempt(bundle, slot.reconciliation_attempt_id, attempt, request, commitment)
        started = perf_counter()
        result = build_reconciliation_result(plan, origin, slot, attempt, verified_request=request)
        assert result is not None
        if result.sourced_extraction is not None:
            result.graph_seconds = result.downstream_seconds = perf_counter() - started
        return result

    return execute_retained_conditions(bundle, plan, provider=provider, max_new_attempts=max_new_attempts,
                                       should_stop=should_stop, verify=verify_roster, review=review)


def phase_report(phase: str, started: float, timings: dict[str, LexicalDenseTiming]) -> dict:
    return {'phase': phase, 'wall_seconds': perf_counter() - started, 'process_id': os.getpid(),
            'matrix_builds': sum(value.matrix_builds for value in timings.values()),
            'matrix_reuses': sum(value.matrix_reuses for value in timings.values()),
            'encoder_session_startup': asdict(trusted_encoder().startup),
            'conditions': {condition: asdict(timing) for condition, timing in timings.items()}}


def record_lexical_dense_timing(path: Path, observation: dict) -> None:
    write_json_once(path / 'lexical-dense-timings' / f'{uuid4().hex}.json', observation)
