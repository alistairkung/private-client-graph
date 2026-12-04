"""Read-time Benchmark v4 cost coverage for incomplete provider records."""
from decimal import Decimal
from math import isfinite
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v4_operations import _inherited_attempts, accounted_run_attempts, attempt_pricing
from private_client_graph.research.benchmark_v4_run import VerifiedV4Run
from private_client_graph.research.evidence_stage import flash_peak_pricing
from private_client_graph.research.live_accounting import is_graph_attempt, read_run_authorization
from private_client_graph.research.metrics import estimate_cost
from private_client_graph.research.plan import Pricing
from private_client_graph.research.provider import TokenUsage
from private_client_graph.research.run_plan import RunPlan

if TYPE_CHECKING:
    from .run_inspection import RunDetail


class PartialPipelineCost(BaseModel):
    known_subtotal: float | None = Field(ge=0)
    currency: str | None
    unpriced_attempts: int = Field(gt=0)
    unknown_usage_attempts: int = Field(ge=0)
    upper_bound: float | None = Field(ge=0)
    basis: Literal['frozen_rates', 'reference_rate', 'sealed_graph_reference_rate']


def describe_partial_pipeline_cost(bundle: Bundle, retained: VerifiedV4Run,
                                   reference: Pricing | None) -> PartialPipelineCost | None:
    own, reasons = accounted_run_attempts(bundle)
    if reasons:
        return None
    # Keep inherited attempt selection identical to the original pipeline accounting.
    inherited, reflection = _inherited_attempts(retained, bundle)
    priced = [*inherited, *reflection, *((row, attempt_pricing(bundle, row)) for row in own)]
    frozen = _summarize(bundle, priced, len(inherited) + len(reflection))
    if reference is None or frozen is None or frozen.known_subtotal is not None:
        return frozen
    repriced = _summarize(bundle, [(row, reference) for row, _ in priced], len(priced), basis='reference_rate')
    return repriced if repriced and repriced.known_subtotal is not None else frozen


def sealed_partial_graph_cost(detail: 'RunDetail') -> PartialPipelineCost | None:
    """Keep the sealed graph tariff distinct from whole-pipeline receipts."""
    from .architecture_baseline_api import configured_architecture_leaderboard

    if detail.benchmark_v4 is None:
        return None
    try:
        board = configured_architecture_leaderboard()
        row = next((row for row in board.rows if row.run_id == detail.id), None) if board else None
        if row is None or row.qualified_graph != detail.benchmark_v4.qualified:
            return None
        costs = row.operations.reference_rate_cost
        stages = [costs.incremental] + ([costs.inherited] if costs.inherited is not None else [])
        unknown = [stage for stage in stages if stage.usage_unknown]
        if not unknown:
            return None
        missing = sum(len(stage.usage_unknown) for stage in unknown)
        subtotal = sum(Decimal(str(stage.known_estimated_usd)) for stage in stages)
        bounds = [Decimal(stage.additional_unknown_usage_peak_bound_usd)
                  for stage in unknown if stage.additional_unknown_usage_peak_bound_usd is not None]
        upper = subtotal + sum(bounds) if len(bounds) == len(unknown) and all(
            bound.is_finite() and bound >= 0 for bound in bounds) else None
        return PartialPipelineCost(known_subtotal=float(subtotal), currency='USD', unpriced_attempts=missing,
            unknown_usage_attempts=missing, upper_bound=float(upper) if upper is not None else None,
            basis='sealed_graph_reference_rate')
    except (ArithmeticError, OSError, ValueError):
        # The separately configured projection must never block exact Run inspection.
        return None


def _summarize(bundle: Bundle, priced: list[tuple[dict, Pricing | None]], inherited: int, *,
               basis: Literal['frozen_rates', 'reference_rate'] = 'frozen_rates') -> PartialPipelineCost | None:
    known: list[Decimal] = []
    missing: list[Decimal | None] = []
    currencies = {pricing.currency for _, pricing in priced if pricing is not None}
    currency = next(iter(currencies)) if len(currencies) == 1 else None
    unknown_usage = 0
    for index, (row, pricing) in enumerate(priced):
        usage = TokenUsage.model_validate((row.get('response') or {}).get('usage') or {})
        valid_usage = _usage_is_valid(usage)
        if None in (usage.input_tokens, usage.output_tokens, usage.cached_tokens) or not valid_usage:
            unknown_usage += 1
        value = estimate_cost(usage, pricing) if valid_usage else None
        if value is not None and isfinite(value) and value >= 0:
            known.append(Decimal(str(value)))
            continue
        missing.append(_attempt_ceiling(bundle, row, pricing, usage)
                       if valid_usage and index >= inherited and currency == 'USD' else None)
    if not missing:
        return None
    subtotal = sum(known, Decimal(0)) if known and currency else None
    ceiling = None
    if currency and all(bound is not None for bound in missing):
        ceiling = (subtotal or Decimal(0)) + sum(bound for bound in missing if bound is not None)
    return PartialPipelineCost(known_subtotal=float(subtotal) if subtotal is not None else None,
        currency=currency, unpriced_attempts=len(missing), unknown_usage_attempts=unknown_usage,
        upper_bound=float(ceiling) if ceiling is not None else None, basis=basis)


def _usage_is_valid(usage: TokenUsage) -> bool:
    return (all(value is None or value >= 0 for value in (usage.input_tokens, usage.output_tokens, usage.cached_tokens))
            and (usage.input_tokens is None or (usage.cached_tokens or 0) <= usage.input_tokens))


def _attempt_ceiling(bundle: Bundle, row: dict, pricing: Pricing | None, usage: TokenUsage) -> Decimal | None:
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or pricing is None or pricing.currency != 'USD':
        return None
    prefix = f'{bundle.path.name}-'
    authorization = row.get('authorization')
    if not isinstance(authorization, str) or not authorization.startswith(prefix):
        return None
    try:
        authority = read_run_authorization(bundle, authorization.removeprefix(prefix))
        if is_graph_attempt(row):
            context = authority.get('graph_provider_context_tokens', authority.get('provider_context_tokens'))
            output = authority.get('graph_output_tokens', authority.get('output_tokens'))
            peak = flash_peak_pricing(pricing)
        else:
            context = authority.get('judge_provider_context_tokens')
            output = authority.get('judge_output_tokens')
            peak = pricing
        if (type(context) is int and type(output) is int and 0 < output <= context
                and (usage.output_tokens or 0) <= output
                and (usage.input_tokens or 0) + (usage.output_tokens or 0) <= context):
            ceiling = peak.maximum_context_usd(context, output, 1)
            return ceiling if ceiling.is_finite() else None
    except (KeyError, OSError, ValueError):
        return None
    return None
