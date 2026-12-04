"""Account for this Run's attempts and the extraction work it inherits."""
from collections.abc import Sequence

from pydantic import BaseModel, Field

from .artifacts import Bundle
from .benchmark_v4_discovery_origin import DiscoveryOrigin, ReflectionOrigin
from .benchmark_v4_run import VerifiedV4Run
from .live_accounting import is_graph_attempt, retained_run_attempts
from .run_plan import RunPlan
from .metrics import estimate_cost
from .plan import Pricing
from .provider import TokenUsage
from .recovery_inputs import RecoveryOrigin
from .completeness import CompletenessOrigin


class BenchmarkStageUsage(BaseModel):
    attempts: int
    estimated_cost: float | None
    currency: str | None
    unpriced_attempts: int
    tokens: TokenUsage
    provider_seconds: float | None


class BenchmarkV4Operations(BaseModel):
    origin_run_id: str | None
    incremental: BenchmarkStageUsage
    inherited_extraction: BenchmarkStageUsage | None
    evidence_assessment: BenchmarkStageUsage | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    reconciliation: BenchmarkStageUsage | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    reflection: BenchmarkStageUsage | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    completeness: BenchmarkStageUsage | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    recovery_planning: BenchmarkStageUsage | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    recovery_reassessment: BenchmarkStageUsage | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    discovery: BenchmarkStageUsage | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    parallel_pair_seconds: float | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})
    full_pipeline: BenchmarkStageUsage
    full_pipeline_seconds: float | None


def benchmark_v4_operations(retained: VerifiedV4Run, attempts: list[dict], pricing: Pricing | None,
                            *, live: bool, bundle: Bundle | None = None) -> BenchmarkV4Operations:
    origin = retained.origin
    inherited, reflection = _inherited_attempts(retained, bundle)
    own = [(row, pricing) for row in attempts]
    stage = bundle.plan.evidence_stage if bundle and isinstance(bundle.plan, RunPlan) else None
    evidence = []
    discovery_live = live
    if bundle and stage:
        all_attempts, reasons = accounted_run_attempts(bundle)
        live = live and not reasons
        evidence = [(row, stage.pricing) for row in all_attempts if not is_graph_attempt(row)]
    full = _usage([*inherited, *reflection, *own, *evidence], live=live)
    # The composed pipeline constructs one final graph, using the current Run's local timings.
    local_seconds = sum((row.edit_seconds or 0) + (row.graph_seconds or 0)
                        for row in retained.results.values())
    discovery = None
    pair_seconds = None
    elapsed_provider_seconds = full.provider_seconds
    if bundle and isinstance(bundle.plan, RunPlan) and bundle.plan.is_parallel_discovery:
        discovery = _usage(own, live=discovery_live)
        audits = [row.parallel_discovery for row in retained.results.values() if row.parallel_discovery is not None]
        # Measured pairs cover two attempts each. Missing durations keep elapsed time unavailable.
        if len(attempts) == 2 * len(audits):
            pair_seconds = _total([audit.pair_seconds for audit in audits])
        elapsed_provider_seconds = _total([pair_seconds, *[row.get('provider_seconds') for row, _ in evidence]])
    elif isinstance(origin, (DiscoveryOrigin, ReflectionOrigin, RecoveryOrigin, CompletenessOrigin)):
        pair_durations = [row['parallel_pair_seconds'] for row, _ in inherited if 'parallel_pair_seconds' in row]
        if isinstance(origin, CompletenessOrigin):
            expected = len(origin.discovery.worker_attempt_ids)
        else:
            expected = len(origin.conditions) if isinstance(origin, RecoveryOrigin) else len(origin.worker_attempt_ids)
        if len(pair_durations) == expected:
            pair_seconds = _total(pair_durations)
        elapsed_provider_seconds = _total([
            pair_seconds, *[row.get('provider_seconds') for row, _ in [*reflection, *own, *evidence]],
        ])
    return BenchmarkV4Operations(origin_run_id=origin.lineage.run_id if origin else None,
        incremental=_usage([*own, *evidence], live=live),
        evidence_assessment=_usage(evidence, live=live) if stage else None,
        inherited_extraction=_usage(inherited, live=live) if origin else None,
        reconciliation=(_usage(own, live=discovery_live)
                        if bundle and isinstance(bundle.plan, RunPlan) and bundle.plan.is_reconciliation else None),
        reflection=(_usage(reflection, live=discovery_live) if isinstance(origin, (RecoveryOrigin, CompletenessOrigin)) else
                    _usage(own, live=discovery_live)
                    if bundle and isinstance(bundle.plan, RunPlan) and bundle.plan.is_reflection else None),
        completeness=_usage(own, live=live) if isinstance(origin, CompletenessOrigin) else None,
        recovery_planning=_recovery_stage(own, 'recovery_planning', live=live) if isinstance(origin, RecoveryOrigin) else None,
        recovery_reassessment=_recovery_stage(own, 'recovery_reassessment', live=live)
        if isinstance(origin, RecoveryOrigin) else None,
        discovery=discovery, parallel_pair_seconds=pair_seconds, full_pipeline=full,
        full_pipeline_seconds=(elapsed_provider_seconds + local_seconds
                               if elapsed_provider_seconds is not None else None))


def accounted_run_attempts(bundle: Bundle) -> tuple[list[dict], list[str]]:
    """Include reserved judge calls, with usage and outcome taken from sealed judge receipts."""
    from .semantic_evidence.assessment import receipt_status, open_plan, read_receipt, reservation_snapshot
    from .semantic_evidence.store import find

    rows, reasons = retained_run_attempts(bundle, include_evidence=True)
    evidence = [row for row in rows if not is_graph_attempt(row)]
    for row in evidence:
        row['status'] = 'uncertain'
        row.pop('response', None)
        row.pop('provider_seconds', None)
    if reasons or not evidence:
        return rows, reasons
    try:
        directory = find(bundle.path.parent, bundle.path.name)
        if directory is None:
            raise ValueError('Run assessment plan is missing')
        plan, digest, task = open_plan(directory)
        snapshot = reservation_snapshot(plan, digest, task)
    except (KeyError, OSError, ValueError):
        return rows, [*reasons, 'Evidence assessment authority could not be verified.']
    items = {f'evidence-{item.id}': item for item in plan.payable}
    for row in evidence:
        try:
            item = items[row['attempt_id']]
            receipt = read_receipt(directory, plan, item, snapshot)
        except (KeyError, OSError, ValueError):
            reasons.append(f"{row['attempt_id']}: retained judge receipt could not be verified.")
            continue
        if receipt is None:
            continue
        row['status'] = receipt_status(plan, item, receipt)
        row['provider_seconds'] = receipt.latency_seconds
        if receipt.response is not None:
            row['response'] = receipt.response.model_dump(mode='json')
    return rows, reasons


def attempt_pricing(bundle: Bundle, row: dict) -> Pricing | None:
    if isinstance(bundle.plan, RunPlan) and bundle.plan.evidence_stage and not is_graph_attempt(row):
        return bundle.plan.evidence_stage.pricing
    return bundle.plan.pricing


def estimate_at_reference_rate(retained: VerifiedV4Run, attempts: list[dict], pricing: Pricing,
                               bundle: Bundle | None = None) -> float | None:
    """Price the full pipeline uniformly for a read-time cost comparison."""
    inherited, reflection = _inherited_attempts(retained, bundle)
    return _usage([(row, pricing) for row in [*(row for row, _ in [*inherited, *reflection]), *attempts]],
                  live=True).estimated_cost


def _inherited_attempts(retained: VerifiedV4Run, bundle: Bundle | None
                        ) -> tuple[list[tuple[dict, Pricing | None]], list[tuple[dict, Pricing | None]]]:
    origin = retained.origin
    if origin is None:
        return [], []
    if isinstance(origin, CompletenessOrigin):
        return ([(row, origin.discovery.pricing) for row in origin.discovery.attempts],
                [(row, origin.reflection_pricing) for row in origin.reflection_attempts])
    if not isinstance(origin, RecoveryOrigin):
        return [(row, origin.pricing) for row in origin.attempts], []
    if bundle is None:
        raise ValueError('Recovery usage requires the verified retained Run location')
    root = bundle.path.parent
    return (_upstream_attempts(Bundle.open(root / origin.lineage.discovery_run_id)),
            _upstream_attempts(Bundle.open(root / origin.lineage.run_id)))


def _upstream_attempts(bundle: Bundle) -> list[tuple[dict, Pricing | None]]:
    rows, reasons = retained_run_attempts(bundle)
    if reasons:
        raise ValueError('Verified recovery lineage is missing authoritative usage records')
    return [(row, bundle.plan.pricing) for row in rows]


def _recovery_stage(rows: list[tuple[dict, Pricing | None]], stage: str, *, live: bool) -> BenchmarkStageUsage:
    return _usage([row for row in rows if row[0].get('request', {}).get('stage') == stage], live=live)


def _usage(rows: Sequence[tuple[dict, Pricing | None]], *, live: bool) -> BenchmarkStageUsage:
    usages = [TokenUsage.model_validate(row.get('response', {}).get('usage', {})) for row, _ in rows]
    prices = [estimate_cost(tokens, price) if live else None
              for tokens, (_, price) in zip(usages, rows, strict=True)]
    currencies = {price.currency for _, price in rows if price is not None}
    unpriced = prices.count(None)
    return BenchmarkStageUsage(
        attempts=len(rows), estimated_cost=(_total(prices) if len(currencies) == 1 else None),
        currency=next(iter(currencies)) if len(currencies) == 1 else None, unpriced_attempts=unpriced,
        tokens=TokenUsage(input_tokens=_token_total([row.input_tokens for row in usages]),
            output_tokens=_token_total([row.output_tokens for row in usages]),
            cached_tokens=_token_total([row.cached_tokens for row in usages])),
        provider_seconds=_total([row.get('provider_seconds') for row, _ in rows]))


def _total(values: Sequence[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) if len(known) == len(values) and values else None


def _token_total(values: list[int | None]) -> int | None:
    known = [value for value in values if value is not None]
    return sum(known) if len(known) == len(values) and values else None
