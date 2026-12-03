"""Validate native v5 Parallel Discovery custody before constructing review packets."""
from benchmark_v3.evaluation_protocol import Unavailable, UnavailablePrediction

from private_client_graph.research.agent_designs import AgentDesign, PARALLEL_DISCOVERY_REFLECTOR
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v4_discovery_origin import (
    DiscoveryOrigin, ReflectionOrigin, replay_discovery_origin, replay_reflection_origin,
)
from private_client_graph.research.benchmark_v4_run import _verify_live_attempt
from private_client_graph.research.live_accounting import plan_digest, retained_run_attempts
from private_client_graph.research.parallel_discovery_replay import build_parallel_result, worker_request
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.run_plan import RunPlan

from .storage import put_record, read_record


def seal_parallel_parent(parent: Bundle) -> None:
    results, attempts = _verified_publication(parent)
    put_record(parent.path / 'v5-discovery.json', _seal(parent, results, attempts))


def load_upstream(parent: Bundle, design: AgentDesign) -> DiscoveryOrigin | ReflectionOrigin:
    assert isinstance(parent.plan, RunPlan)
    results, attempts = verify_parallel_publication(parent)
    failures = {}
    for sample_id, result in results.items():
        if result.state is not None:
            continue
        outcomes: dict[str, Unavailable] = {
            'uncertain': 'uncertain', 'provider_error': 'provider_failure', 'parse_error': 'parse_failure',
        }
        failures[sample_id] = UnavailablePrediction(outcomes.get(result.status, 'validation_failure'), result.error_type)
    experiment = parent.manifest['experiment_id']
    if design.label.id == PARALLEL_DISCOVERY_REFLECTOR:
        return replay_reflection_origin(parent, parent.plan, experiment, attempts, results, failures,
                                        version=design.label.version)
    return replay_discovery_origin(parent, parent.plan, experiment, attempts, failures)


def verify_parallel_publication(parent: Bundle) -> tuple[dict[str, ResearchResult], list[dict]]:
    results, attempts = _verified_publication(parent)
    seal = parent.path / 'v5-discovery.json'
    if not seal.exists() or read_record(seal) != _seal(parent, results, attempts):
        raise ValueError('Parallel Discovery differs from its sealed graph publication')
    return results, attempts


def _verified_publication(parent: Bundle) -> tuple[dict[str, ResearchResult], list[dict]]:
    plan = parent.plan
    assert isinstance(plan, RunPlan) and plan.is_parallel_discovery
    retained = parent.results()
    results = {row['sample_id']: ResearchResult.model_validate(row) for row in retained}
    if len(retained) != len(results) or set(results) != {slot.sample_id for slot in plan.planned_slots}:
        raise ValueError('Retained parent requires a completed Parallel Discovery graph stage')
    attempts, reasons = retained_run_attempts(parent)
    by_id = {row['attempt_id']: row for row in attempts}
    if reasons or len(attempts) != len(by_id):
        raise ValueError('Parallel Discovery parent attempt authority is incomplete')
    invocations: set[str] = set()
    for template, slot in zip(plan.inputs, plan.planned_slots, strict=True):
        assert slot.worker_attempt_ids is not None
        if not parent.has_result(slot.observation_id):
            raise ValueError('Parallel Discovery result has a different observation identity')
        workers = {}
        for role, identity in slot.worker_attempt_ids.items():
            attempt = by_id.pop(identity, None)
            if attempt is None or attempt['request'] != worker_request(role, template, plan.settings).model_dump(mode='json'):
                raise ValueError('Missing or changed Parallel Discovery worker receipt')
            _verify_live_attempt(parent, identity, attempt, invocations)
            workers[role] = attempt
        expected = build_parallel_result(template, slot, workers, pricing=plan.pricing)
        fields = {'graph_seconds', 'downstream_seconds'}
        if expected.model_dump(exclude=fields) != results[slot.sample_id].model_dump(exclude=fields):
            raise ValueError('Parallel Discovery publication differs from its worker receipts')
    if by_id:
        raise ValueError('Parallel Discovery contains worker receipts outside its frozen matrix')
    return results, sorted(attempts, key=lambda row: row['attempt_id'])


def _seal(parent: Bundle, results: dict[str, ResearchResult], attempts: list[dict]) -> dict:
    return {'native_plan': plan_digest(parent), 'worker_receipts': value_digest(attempts),
            'publication': value_digest({key: value.model_dump(mode='json') for key, value in results.items()})}
