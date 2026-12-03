"""Adapt artifact authority and Run results to the Source-only recovery executor."""

import json
from collections.abc import Callable, Mapping
from time import perf_counter
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.extraction.recovery_search import RecoverySearchRecord

from .artifacts import BudgetExceeded, Bundle, utc_now, write_json_once
from .live_accounting import recover_reservations, verify_retained_attempt
from .provider import ModelRequest, ModelSettings
from .recovery import AttemptReader, SearchRecorder, recover_observation
from .recovery_inputs import RecoveryOrigin
from .results import ResearchResult
from .run_plan import ObservationSlot, RunPlan

if TYPE_CHECKING:
    from .runner import Provider
    from .tracing import ResearchTracing


def execute_recovery(bundle: Bundle, *, provider: 'Provider', origin: object,
                     max_new_attempts: int | None, should_stop: Callable[[], bool],
                     tracing: 'ResearchTracing | None') -> dict:
    from .runner import _checkpoint, _observe

    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not plan.is_evidence_recovery or not isinstance(origin, RecoveryOrigin):
        raise ValueError('Evidence Recovery requires verified retained Exact-Edge outcomes')
    if plan.retained_recovery_lineage != origin.lineage:
        raise ValueError('Evidence Recovery origin differs from the frozen plan')
    stop_reason = 'matrix_complete'
    with bundle.execution_lock():
        if plan.execution_mode == 'live':
            recover_reservations(bundle)
        _verify_existing_recovery(bundle, plan, origin)
        initial_count = bundle.attempt_count

        def observe(attempt_id: str, request: ModelRequest) -> Mapping[str, Any] | None:
            _observe(bundle, attempt_id, request, provider, initial_count, max_new_attempts, should_stop)
            return bundle.attempt(attempt_id)

        try:
            for slot in plan.planned_slots:
                _checkpoint(should_stop)
                if bundle.has_result(slot.observation_id):
                    continue
                started = perf_counter()
                result = build_recovery_result(origin, slot, plan.settings, observe,
                                               record_search=lambda identity, search: _retain_search(bundle, identity, search))
                if result is None:
                    raise ValueError('A dispatched recovery slot has no retained attempt')
                result.downstream_seconds = perf_counter() - started
                bundle.save_result(slot.observation_id, result.model_dump(mode='json'))
        except BudgetExceeded as error:
            stop_reason = str(error)
        session = {'finished_at': utc_now(), 'stop_reason': stop_reason,
                   'new_attempts': bundle.attempt_count - initial_count, 'attempts_total': bundle.attempt_count,
                   'task_attempts_total': bundle.task_attempt_count}
        write_json_once(bundle.path / 'sessions' / f'{uuid4().hex}.json', session)
    return session


def build_recovery_result(origin: RecoveryOrigin, slot: ObservationSlot, settings: ModelSettings,
                          observe: AttemptReader, *, record_search: SearchRecorder | None = None
                          ) -> ResearchResult | None:
    condition = origin.conditions[slot.sample_id]
    outcome = recover_observation(condition, settings, observe, parent_run_id=origin.lineage.run_id,
                                  discovery_run_id=origin.lineage.discovery_run_id, record_search=record_search)
    if outcome is None:
        return None
    return ResearchResult(sample_id=slot.sample_id, case_id=slot.case_id, cohort='fresh',
                          configuration=slot.configuration, repetition=slot.repetition, recovery=outcome.audit,
                          status='completed' if outcome.state is not None else 'unavailable',
                          state=outcome.state, sourced_extraction=outcome.candidates,
                          graph=reconstruct_graph(outcome.state) if outcome.state is not None else None,
                          error_type=condition.inherited_error if outcome.state is None else None)


def verify_replayed_result(result: ResearchResult, expected: ResearchResult | None) -> None:
    fields = {'graph_seconds', 'downstream_seconds'}
    if expected is None or result.model_dump(exclude=fields) != expected.model_dump(exclude=fields):
        raise ValueError('Retained Evidence Recovery result differs from its receipts and Sources')


def verify_retained_search(bundle: Bundle, attempt_id: str, record: RecoverySearchRecord) -> None:
    path = bundle.path / 'recovery-search' / f'{attempt_id}.json'
    if path.exists() and json.loads(path.read_text()) != record.model_dump(mode='json'):
        raise ValueError('Retained recovery search differs from deterministic replay')


def _retain_search(bundle: Bundle, attempt_id: str, record: RecoverySearchRecord) -> None:
    verify_retained_search(bundle, attempt_id, record)
    path = bundle.path / 'recovery-search' / f'{attempt_id}.json'
    if not path.exists():
        write_json_once(path, record.model_dump(mode='json'))


def _verify_existing_recovery(bundle: Bundle, plan: RunPlan, origin: RecoveryOrigin) -> None:
    attempts = {row['attempt_id']: row for row in bundle.attempts()}
    results = {row['sample_id']: ResearchResult.model_validate(row) for row in bundle.results()}
    invocations: set[str] = set()

    def read(attempt_id: str, request: ModelRequest) -> Mapping[str, Any] | None:
        attempt = attempts.pop(attempt_id, None)
        if attempt is not None and plan.execution_mode == 'live':
            verify_retained_attempt(bundle, attempt_id, attempt, invocations)
        return attempt

    for slot in plan.planned_slots:
        expected = build_recovery_result(origin, slot, plan.settings, read,
                                         record_search=lambda identity, record: verify_retained_search(bundle, identity, record))
        result = results.pop(slot.sample_id, None)
        if result is not None:
            verify_replayed_result(result, expected)
    if attempts or results:
        raise ValueError('Recovery has retained records outside the frozen and eligible stage matrix')
