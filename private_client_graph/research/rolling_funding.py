"""Opt-in rolling USD exposure on the existing locked Workbench attempt ledger."""
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

from .artifacts import BudgetExceeded, checksum, write_json_once
from .evidence_stage import exceeds_provider_limits, flash_peak_pricing
from .provider import ModelResponse
from .run_plan import RunPlan

if TYPE_CHECKING:
    from .artifacts import Bundle


class Funding(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    experiment_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    task_id: str
    observed_balance_usd: Decimal = Field(gt=0)
    protected_usd: Decimal = Field(ge=0)
    maximum_usd: Decimal = Field(gt=0)


def funding_for(bundle: 'Bundle') -> tuple[Funding, str] | None:
    plan = bundle.plan
    if not isinstance(plan, RunPlan) or not plan.experiment_id:
        return None
    experiment = plan.experiment_id
    if not re.fullmatch('[a-f0-9]{32}', experiment):
        raise ValueError('Invalid funded Experiment identity')
    directory = bundle.path.parent / 'experiments' / experiment
    policy = directory / 'rolling-funding.json'
    if not policy.exists():
        return None
    if policy.is_symlink() or directory.is_symlink():
        raise ValueError('Rolling funding record cannot be relocated')
    raw = policy.read_bytes()
    funding = Funding.model_validate_json(raw)
    if (funding.experiment_id != experiment or funding.task_id != plan.task_id
            or funding.maximum_usd + funding.protected_usd > funding.observed_balance_usd):
        raise ValueError('Rolling funding does not cover this Experiment within the observed uncommitted balance')
    return funding, checksum(raw)


def reserve_funding(bundle: 'Bundle', authority: dict, records: list[dict], pending: list[dict]) -> None:
    """Called while holding the same task lock as native attempt reservation."""
    approved = authority.get('rolling_funding_sha256')
    binding = funding_for(bundle)
    if binding is None and approved is None:
        return
    if binding is None or binding[1] != approved:
        raise BudgetExceeded('Rolling funding does not match the approved policy')
    funding, digest = binding
    exposure = sum((_retained_charge(bundle, record) for record in records
                    if record.get('funding_sha256') == digest), Decimal(0))
    anomalies = bundle.task_ledger / 'rolling-anomalies'
    if any(anomalies.glob(f'{digest}-*.json')):
        raise BudgetExceeded('A retained monetary receipt requires reconciliation before more dispatch')
    attempts = [_allowance(bundle, authority, record) for record in pending]
    if exposure + sum((attempt['maximum_usd'] for attempt in attempts), Decimal(0)) > funding.maximum_usd:
        raise BudgetExceeded('Rolling USD ceiling cannot cover the next reservation')
    for record, attempt in zip(pending, attempts, strict=True):
        record.update(funding_sha256=digest, funding_bundle=bundle.path.name,
                      funding_maximum_usd=str(attempt['maximum_usd']))


def settle_funding(bundle: 'Bundle', started: dict, finished: Path) -> None:
    """Keep the full reservation when the provider supplied no usable usage."""
    if 'funding_sha256' not in started:
        return
    from .live_accounting import task_lock, validate_authorization

    row = json.loads(finished.read_bytes())
    with task_lock(bundle.task_ledger):
        authority = validate_authorization(bundle)
        shared = _shared_start(bundle, started)
        if json.loads(shared.read_bytes()) != started or started['funding_sha256'] != authority.get('rolling_funding_sha256'):
            raise ValueError('Monetary settlement differs from the shared reservation')
        allowance = _allowance(bundle, authority, started)
        if str(allowance['maximum_usd']) != started['funding_maximum_usd']:
            raise ValueError('Monetary hold differs from the frozen provider envelope')
        response = _provider_response(bundle, started, row)
        if response is None:
            return
        try:
            charge = _charge(response, allowance)
        except BudgetExceeded:
            anomaly = bundle.task_ledger / 'rolling-anomalies' / (
                f"{started['funding_sha256']}-{bundle.path.name}-{started['attempt_id']}.json")
            write_json_once(anomaly, {'finished_sha256': checksum(finished.read_bytes())})
            raise
        if charge is None:
            return
        write_json_once(_settlement_path(bundle, started),
            {'funding_sha256': started['funding_sha256'], 'finished_sha256': checksum(finished.read_bytes()),
             'charged_usd': str(charge)})


def _allowance(bundle: 'Bundle', authority: dict, record: dict) -> dict:
    assert isinstance(bundle.plan, RunPlan)
    stage = bundle.plan.evidence_stage
    judge = record['request'].get('stage') == 'evidence_equivalence'
    if judge:
        if stage is None or stage.judge_context_tokens is None:
            raise ValueError('Funded semantic judging requires a frozen context envelope')
        pricing, context, output = stage.pricing, stage.judge_context_tokens, stage.judge_output_tokens
    else:
        pricing = stage.agent_peak_pricing if stage else flash_peak_pricing(bundle.plan.pricing)
        context, output = authority['graph_provider_context_tokens'], authority['graph_output_tokens']
    return dict(pricing=pricing, context=context, output=output,
                maximum_usd=pricing.maximum_context_usd(context, output, 1))


def _shared_start(bundle: 'Bundle', record: dict) -> Path:
    return bundle.task_ledger / 'reservations' / f"{bundle.manifest['experiment_id']}-{record['attempt_id']}.json"


def _settlement_path(bundle: 'Bundle', record: dict) -> Path:
    identity, attempt = record['funding_bundle'], record['attempt_id']
    if not re.fullmatch('[a-f0-9]{32}', identity) or not re.fullmatch('[a-zA-Z0-9_-]+', attempt):
        raise ValueError('Invalid monetary reservation identity')
    return bundle.task_ledger / 'rolling-settlements' / f'{identity}-{attempt}.json'


def _retained_charge(bundle: 'Bundle', record: dict) -> Decimal:
    maximum = Decimal(record['funding_maximum_usd'])
    path = _settlement_path(bundle, record)
    if not path.is_file():
        return maximum
    settlement = json.loads(path.read_bytes())
    finished = (bundle.path.parent / record['funding_bundle'] / 'attempts'
                / f"{record['attempt_id']}.finished.json")
    charge = Decimal(settlement['charged_usd'])
    if (settlement['funding_sha256'] != record['funding_sha256'] or not charge.is_finite()
            or not 0 <= charge <= maximum or checksum(finished.read_bytes()) != settlement['finished_sha256']):
        raise ValueError('Invalid monetary settlement receipt')
    return charge


def _provider_response(bundle: 'Bundle', started: dict, finished: dict) -> ModelResponse | None:
    if started['request'].get('stage') != 'evidence_equivalence':
        return ModelResponse.model_validate(finished['response']) if finished.get('response') else None
    from .semantic_evidence.assessment import Receipt

    pair = started['attempt_id'].removeprefix('evidence-')
    if not re.fullmatch('[a-f0-9]{64}', pair):
        raise ValueError('Invalid semantic receipt identity')
    directory = bundle.path.parent / 'semantic-evidence' / bundle.path.name
    raw = (directory / 'receipts' / f'{pair}.json').read_bytes()
    if (checksum(raw) != finished['artifact_sha256']
            or finished.get('assessment_sha256') != started['request']['assessment_sha256']
            or finished.get('request_sha256') != started['request']['request_sha256']):
        raise ValueError('Semantic financial receipt differs from the frozen assessment')
    receipt = Receipt.model_validate_json(raw)
    if receipt.request_sha256 != started['request']['request_sha256']:
        raise ValueError('Semantic receipt differs from the authorized request')
    return receipt.response


def _charge(response: ModelResponse, allowance: dict) -> Decimal | None:
    pricing, usage = allowance['pricing'], response.usage
    if response.returned_model != pricing.model:
        return None
    inputs, outputs, cached = usage.input_tokens, usage.output_tokens, usage.cached_tokens or 0
    if inputs is None or outputs is None:
        return None
    if (min(inputs, outputs, cached) < 0 or cached > inputs
            or exceeds_provider_limits(usage, allowance['context'], allowance['output'])):
        raise BudgetExceeded('Provider usage exceeded the monetary reservation envelope')
    # Settle input at its peak rate even when some tokens were cached.
    amount = (Decimal(str(pricing.input_per_million)) * inputs
               + Decimal(str(pricing.output_per_million)) * outputs) / 1_000_000
    if amount > allowance['maximum_usd']:
        raise BudgetExceeded('Provider usage exceeded the monetary reservation')
    return amount
