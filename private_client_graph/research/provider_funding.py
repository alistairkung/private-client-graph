"""Wallet liquidity for native research dispatches with separate scientific authority."""
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import os
from typing import Literal, TYPE_CHECKING
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .artifacts import BudgetExceeded, write_json_once
from .live_accounting import read_task, task_lock
from .retained_inputs import value_digest

if TYPE_CHECKING:
    from .provider import ModelResponse
    from .plan import Pricing


ProviderName = Literal['openrouter', 'deepseek']


class FinancialCapacityExceeded(BudgetExceeded):
    """The next request could not be safely admitted against live provider credit."""


class WalletPolicy(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    version: Literal['pcg-rolling-provider-funding-v1'] = 'pcg-rolling-provider-funding-v1'
    directory: Path
    openrouter_protected_usd: Decimal = Field(ge=0)
    deepseek_protected_usd: Decimal = Field(ge=0)

    def check_directory(self, study_root: Path) -> None:
        directory = self.directory
        if (not directory.is_absolute() or directory.resolve() != directory
                or directory.is_relative_to(study_root) or study_root.is_relative_to(directory)):
            raise ValueError('Rolling funding requires its canonical account directory outside study custody')


def _money(value: object) -> Decimal:
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError('Provider credit and monetary reservations must be finite')
    return amount


def read_provider_headroom(provider: ProviderName, key: str, *, management_key: str = '') -> Decimal:
    """Read available USD through account metadata endpoints, with no inference dispatch."""
    with httpx.Client(trust_env=False, timeout=10) as client:
        def account(url: str, token: str = key) -> dict:
            response = client.get(url, headers={'Authorization': f'Bearer {token}'}, follow_redirects=False)
            response.raise_for_status()
            return json.loads(response.text, parse_float=Decimal)

        if provider == 'deepseek':
            balance = account('https://api.deepseek.com/user/balance')
            if balance['is_available'] is not True:
                return Decimal(0)
            return _money(next(row['total_balance'] for row in balance['balance_infos'] if row['currency'] == 'USD'))
        key_endpoint = 'https://openrouter.ai/api/v1/key'
        key_status = account(key_endpoint)['data']
        if management_key and management_key != key:
            reader = account(key_endpoint, management_key)['data']
            if _openrouter_owner(reader) != _openrouter_owner(key_status):
                raise FinancialCapacityExceeded('OpenRouter accounting and serving credentials identify different accounts')
        try:
            wallet = account('https://openrouter.ai/api/v1/credits', management_key or key)['data']
        except httpx.HTTPStatusError as error:
            if not management_key and error.response.status_code in (401, 403):
                raise FinancialCapacityExceeded('OpenRouter credits require OPENROUTER_MANAGEMENT_API_KEY') from None
            raise
        capacity = _money(wallet['total_credits']) - _money(wallet['total_usage'])
        expiry = key_status['expires_at']
        if expiry and datetime.fromisoformat(expiry) <= datetime.now(timezone.utc):
            return Decimal(0)
        if key_status['limit_remaining'] is not None:
            capacity = min(capacity, _money(key_status['limit_remaining']))
        elif key_status['limit'] is not None:
            raise ValueError('OpenRouter did not return the configured key limit headroom')
        effective = key_status.get('effective_budget')
        if isinstance(effective, dict) and effective.get('remaining_usd') is not None:
            capacity = min(capacity, _money(effective['remaining_usd']))
        return capacity


def _openrouter_owner(row: dict) -> tuple[str, str]:
    organization = row.get('organization_id')
    if isinstance(organization, str) and organization:
        return 'organization', organization
    creator = row.get('creator_user_id')
    if not isinstance(creator, str) or not creator:
        raise FinancialCapacityExceeded('OpenRouter credential account identity is unavailable')
    return 'personal', creator


class RollingFunds:
    """Track account exposure shared across runs using one owner-only wallet directory."""

    def __init__(self, policy: WalletPolicy, study_root: Path, *, openrouter: str, deepseek: str,
                 headroom: Callable[[ProviderName, str], Decimal] = read_provider_headroom,
                 check_dispatch: Callable[[], None] = lambda: None):
        policy.check_directory(study_root)
        self.policy = policy
        self.study_root = study_root
        self.keys = {'openrouter': openrouter, 'deepseek': deepseek}
        self.headroom = headroom
        self.check_dispatch = check_dispatch

    def reserve(self, provider: ProviderName, request_digest: str, maximum: Decimal,
                *, check: Callable[[], None] = lambda: None) -> Path:
        return self.reserve_batch(provider, [(request_digest, maximum)], check=check)[0]

    def reserve_batch(self, provider: ProviderName, requests: Sequence[tuple[str, Decimal]],
                      *, check: Callable[[], None] = lambda: None) -> list[Path]:
        from .benchmark_v5.storage import private_root

        key = self.keys[provider]
        if not key or not requests or any(not maximum.is_finite() or maximum <= 0 for _, maximum in requests):
            raise FinancialCapacityExceeded(f'{provider} requires a funded credential and a positive priced request')
        account = private_root(self.policy.directory) / provider
        account.mkdir(mode=0o700, exist_ok=True)
        if account.is_symlink() or account.stat().st_mode & 0o077:
            raise ValueError('Rolling funding requires private provider custody')
        protected = getattr(self.policy, f'{provider}_protected_usd')
        with task_lock(account):
            try:
                observed = self.headroom(provider, key)
            except FinancialCapacityExceeded:
                raise
            except (httpx.HTTPError, ValueError, ArithmeticError, KeyError, TypeError, StopIteration) as error:
                raise FinancialCapacityExceeded(f'{provider} wallet or key headroom could not be verified') from error
            if not observed.is_finite():
                raise FinancialCapacityExceeded(f'{provider} did not return a finite credit limit')
            binding = account / 'wallet.json'
            identity = {'policy': self.policy.version, 'credential': sha256(key.encode()).hexdigest(),
                        'protected_usd': str(protected)}
            if binding.exists():
                origin = _read(binding)
                if any(origin.get(name) != value for name, value in identity.items()):
                    raise FinancialCapacityExceeded(f'{provider} credential or protected account allocation changed')
            else:
                origin = {**identity, 'opening_headroom_usd': str(observed)}
                write_json_once(binding, origin)
            spent, pending = _exposure(account)
            anchor = _money(origin['opening_headroom_usd'])
            for watermark in account.glob('watermark-*.json'):
                anchor = min(anchor, _money(_read(watermark)['capacity_anchor_usd']))
            observed_anchor = observed + spent
            if observed_anchor < anchor:
                anchor = observed_anchor
                write_json_once(account / f'watermark-{uuid4().hex}.json', {'capacity_anchor_usd': str(anchor)})
            available = anchor - spent - protected - pending
            if sum(maximum for _, maximum in requests) > available:
                raise FinancialCapacityExceeded(f'{provider} cannot fund the next provider request after protected funds')
            self.check_dispatch()
            check()
            holds = []
            for request_digest, maximum in requests:
                path = account / f'{uuid4().hex}.held.json'
                write_json_once(path, {'study_root': str(self.study_root), 'request_digest': request_digest,
                                       'maximum_usd': str(maximum)})
                holds.append(path)
            return holds

    def release_unsent(self, hold: Path, reason: str) -> None:
        self.settle(hold, Decimal(0), evidence_sha256=value_digest({'outcome': 'undispatched', 'reason': reason}))

    def settle(self, hold: Path, charge: Decimal, *, evidence_sha256: str) -> None:
        if len(evidence_sha256) != 64 or any(char not in '0123456789abcdef' for char in evidence_sha256):
            raise ValueError('Rolling settlement requires a SHA-256 provider evidence commitment')
        if hold.parent.parent != self.policy.directory:
            raise ValueError('The reservation belongs to a different rolling funding scope')
        with task_lock(hold.parent):
            record = _read(hold)
            if record['study_root'] != str(self.study_root):
                raise ValueError('The reservation belongs to a different research task')
            maximum = _money(record['maximum_usd'])
            if not charge.is_finite() or charge < 0 or charge > maximum:
                raise FinancialCapacityExceeded('Verified provider usage exceeded the reserved exposure')
            receipt = hold.with_suffix('.settled.json')
            record = {'verified_usd': str(charge), 'evidence_sha256': evidence_sha256}
            if receipt.exists() and _read(receipt) != record:
                raise ValueError('Rolling funding settlement changed its retained usage')
            if not receipt.exists():
                write_json_once(receipt, record)


def _read(path: Path) -> dict:
    return json.loads(path.read_text())


def _exposure(account: Path, *, study_root: Path | None = None) -> tuple[Decimal, Decimal]:
    spent = pending = Decimal(0)
    for path in account.glob('*.held.json'):
        receipt = path.with_suffix('.settled.json')
        record = _read(path)
        if study_root is not None and record['study_root'] != str(study_root):
            continue
        maximum = _money(record['maximum_usd'])
        if not receipt.exists():
            pending += maximum
            continue
        verified = _money(_read(receipt)['verified_usd'])
        if not 0 <= verified <= maximum:
            raise ValueError('Rolling funding receipt exceeds its retained exposure')
        spent += verified
    return spent, pending


_ACTIVE: dict[Path, RollingFunds] = {}


@contextmanager
def rolling_funding(root: Path, policy: WalletPolicy | None, *, openrouter: str, deepseek: str,
                    management_key: str = '', check_dispatch: Callable[[], None] = lambda: None) -> Iterator[None]:
    root = root.resolve()
    if policy is None:
        yield
        return
    if root in _ACTIVE:
        raise ValueError('The research task already has an active provider funding scope')
    management_key = management_key or os.environ.get('OPENROUTER_MANAGEMENT_API_KEY', '')

    def headroom(provider: ProviderName, key: str) -> Decimal:
        return read_provider_headroom(provider, key, management_key=management_key)

    _ACTIVE[root] = RollingFunds(policy, root, openrouter=openrouter, deepseek=deepseek, headroom=headroom,
                                 check_dispatch=check_dispatch)
    try:
        yield
    finally:
        del _ACTIVE[root]


def funds_for(root: Path) -> RollingFunds | None:
    root = root.resolve()
    selected = _ACTIVE.get(root)
    if not (root / 'live-task.json').is_file():
        if selected is not None:
            raise FinancialCapacityExceeded('Initialize the native live task before binding its rolling funding scope')
        return None
    ledger = Path(read_task(root)['ledger'])
    binding = ledger / 'rolling-funding.json'
    grant = ledger / 'coordinator' / 'grant.json'
    authorized = _read(grant)['plan']['spec'].get('rolling_funding') if grant.is_file() else None
    if authorized and (selected is None or selected.policy.model_dump(mode='json') != authorized):
        raise FinancialCapacityExceeded('This Coordinator grant requires its exact rolling funding scope')
    if selected is None:
        if binding.exists():
            raise FinancialCapacityExceeded('This task requires its previously bound rolling funding scope')
        return None
    policy = selected.policy.model_dump(mode='json')
    with task_lock(ledger):
        if binding.exists():
            if _read(binding) != policy:
                raise FinancialCapacityExceeded('The rolling funding policy differs from its native task binding')
        else:
            write_json_once(binding, policy)
    return selected


def deepseek_tariff_charge(response: 'ModelResponse', pricing: 'Pricing', *,
                           input_limit: int, output_limit: int) -> Decimal | None:
    usage = response.usage
    inputs, outputs = usage.input_tokens, usage.output_tokens
    if (response.returned_model != pricing.model or inputs is None or outputs is None
            or not response.raw_response.get('id') or not 0 <= inputs <= input_limit
            or not 0 <= outputs <= output_limit):
        return None
    cached = usage.cached_tokens
    if cached is None:
        cached = 0  # Charge at the maximum committed input tariff when no cache split is reported.
    if not 0 <= cached <= inputs:
        return None
    uncached_rate = _money(pricing.input_per_million)
    cache_rate = _money(pricing.cached_input_per_million) if pricing.cached_input_per_million is not None else uncached_rate
    return ((inputs - cached) * uncached_rate + cached * cache_rate
            + outputs * _money(pricing.output_per_million)) / 1_000_000


def funding_status(policy: WalletPolicy, root: Path) -> dict:
    summary = {}
    for provider in ('openrouter', 'deepseek'):
        account = policy.directory / provider
        if account.exists():
            with task_lock(account):
                spent, pending = _exposure(account, study_root=root.resolve())
        else:
            spent = pending = Decimal(0)
        summary[provider] = {'verified_usd': str(spent), 'outstanding_usd': str(pending),
                             'settlement_basis': 'provider_receipt' if provider == 'openrouter' else 'committed_tariff',
                             'protected_usd': str(getattr(policy, f'{provider}_protected_usd'))}
    return summary
