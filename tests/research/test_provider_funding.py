"""Exercise the shared wallet controls without a paid provider connection."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest

from private_client_graph.research.provider_funding import (
    FinancialCapacityExceeded, RollingFunds, WalletPolicy, funding_status,
)


def _scope(tmp_path, name, headroom):
    policy = WalletPolicy(directory=tmp_path / 'account', openrouter_protected_usd=Decimal('1'),
                          deepseek_protected_usd=Decimal('1'))
    return RollingFunds(policy, tmp_path / name, openrouter='router', deepseek='direct',
                        headroom=lambda *_: headroom[0])


@pytest.mark.parametrize('provider', ['openrouter', 'deepseek'])
def test_verified_receipt_releases_unused_exposure_across_restarts(tmp_path, provider):
    observed = [Decimal('2')]
    owner = _scope(tmp_path, 'study', observed)
    first = owner.reserve(provider, 'first', Decimal('.8'))
    with pytest.raises(FinancialCapacityExceeded, match='cannot fund'):
        owner.reserve(provider, 'second', Decimal('.3'))
    owner.settle(first, Decimal('.1'), evidence_sha256='1' * 64)
    observed[0] = Decimal('1.9')
    resumed = _scope(tmp_path, 'study', observed)
    resumed.reserve(provider, 'second', Decimal('.8'))
    assert funding_status(owner.policy, owner.study_root)[provider] == {
        'verified_usd': '0.1', 'outstanding_usd': '0.8', 'protected_usd': '1',
        'settlement_basis': 'provider_receipt' if provider == 'openrouter' else 'committed_tariff',}
    with pytest.raises(FinancialCapacityExceeded, match='cannot fund'):
        resumed.reserve(provider, 'third', Decimal('.11'))


def test_independent_native_tasks_share_one_account_reservation_lock(tmp_path):
    observed = [Decimal('2')]
    gate = Barrier(2)

    def reserve(name):
        scope = _scope(tmp_path, name, observed)
        gate.wait(timeout=6)
        try:
            scope.reserve('openrouter', name, Decimal('.6'))
        except FinancialCapacityExceeded:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve, ['arh', 'rsi'])) == [False, True]


def test_an_uncertain_provider_result_leaves_the_full_hold(tmp_path):
    observed = [Decimal('2')]
    scope = _scope(tmp_path, 'study', observed)

    scope.reserve('deepseek', 'unknown', Decimal('.8'))
    assert funding_status(scope.policy, scope.study_root)['deepseek']['outstanding_usd'] == '0.8'
    resumed = _scope(tmp_path, 'study', observed)
    with pytest.raises(FinancialCapacityExceeded):
        resumed.reserve('deepseek', 'another', Decimal('.3'))


def test_a_missing_or_reduced_provider_limit_blocks_the_next_dispatch(tmp_path):
    observed = [Decimal('2.3')]
    scope = _scope(tmp_path, 'study', observed)
    hold = scope.reserve('openrouter', 'first', Decimal('.2'))
    scope.settle(hold, Decimal('.05'), evidence_sha256='2' * 64)
    observed[0] = Decimal('1.1')
    with pytest.raises(FinancialCapacityExceeded):
        scope.reserve('openrouter', 'second', Decimal('.2'))
    observed[0] = Decimal('NaN')
    with pytest.raises(FinancialCapacityExceeded, match='finite credit'):
        scope.reserve('openrouter', 'third', Decimal('.02'))


def test_later_wallet_drop_reduces_the_baseline_for_stale_future_reads(tmp_path):
    observed = [Decimal('100')]
    scope = _scope(tmp_path, 'study', observed)
    first = scope.reserve('openrouter', 'first', Decimal('2'))
    scope.settle(first, Decimal('2'), evidence_sha256='1' * 64)
    observed[0] = Decimal('30')
    second = scope.reserve('openrouter', 'second', Decimal('20'))
    scope.settle(second, Decimal('20'), evidence_sha256='2' * 64)
    with pytest.raises(FinancialCapacityExceeded):
        scope.reserve('openrouter', 'third', Decimal('20'))


def test_wallet_rechecks_native_admission_after_metadata_before_any_reservation(tmp_path):
    state = {'cancelled': False}

    def observed(*_):
        state['cancelled'] = True
        return Decimal('2')

    def check():
        if state['cancelled']:
            raise FinancialCapacityExceeded('The owner cancelled during wallet admission')

    scope = _scope(tmp_path, 'study', [Decimal('2')])
    scope.headroom = observed
    scope.check_dispatch = check
    with pytest.raises(FinancialCapacityExceeded, match='owner cancelled'):
        scope.reserve('openrouter', 'cancelled', Decimal('.8'))
    assert funding_status(scope.policy, scope.study_root)['openrouter']['outstanding_usd'] == '0'


def test_openrouter_probes_wallet_and_key_with_separate_credentials(monkeypatch):
    import httpx
    from private_client_graph.research.provider_funding import read_provider_headroom

    requests = []

    def send(_client, request, **_kwargs):
        requests.append((request.url.path, request.headers['Authorization']))
        if request.url.path.endswith('/credits'):
            body = {'total_credits': '21', 'total_usage': '1'}
        else:
            body = {'limit': '30', 'limit_remaining': '28', 'expires_at': None,
                    'effective_budget': {'remaining_usd': '15'}, 'organization_id': 'research',
                'workspace_id': 'lab' if request.headers['Authorization'] == 'Bearer inference' else None}
        return httpx.Response(200, json={'data': body}, request=request)

    monkeypatch.setattr(httpx.Client, 'send', send)
    assert read_provider_headroom('openrouter', 'inference', management_key='metadata') == Decimal(15)
    assert requests == [('/api/v1/key', 'Bearer inference'), ('/api/v1/key', 'Bearer metadata'),
                        ('/api/v1/credits', 'Bearer metadata')]


def test_a_funded_task_cannot_resume_without_its_exact_policy(tmp_path):
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.research.provider_funding import funds_for, rolling_funding

    scope = _scope(tmp_path, 'study', [Decimal('2')])
    initialize_task(scope.study_root, 'Wallet binding fixture')
    with rolling_funding(scope.study_root, scope.policy, openrouter='router', deepseek='direct'):
        assert funds_for(scope.study_root) is not None
    with pytest.raises(FinancialCapacityExceeded, match='previously bound'):
        funds_for(scope.study_root)
    wrong_policy = scope.policy.model_copy(update={'directory': tmp_path / 'other-wallet'})
    with rolling_funding(scope.study_root, wrong_policy, openrouter='router', deepseek='direct'):
        with pytest.raises(FinancialCapacityExceeded, match='native task binding'):
            funds_for(scope.study_root)


def test_rsi_bridge_rejects_wallet_shortfall_before_native_attempt(tmp_path):
    from contextlib import nullcontext
    from time import monotonic
    from types import SimpleNamespace

    import httpx

    from private_client_graph.rsi.deepseek_relay import DeepSeekRelay

    scope = _scope(tmp_path, 'rsi', [Decimal('1.00001')])
    events = []
    ledger = SimpleNamespace(root=tmp_path / 'rsi-ledger', coding_profile=None, serial_dispatch=nullcontext,
                             reserve=lambda *_: pytest.fail('Native attempt was reserved without wallet funds'),
                             stop=lambda reason: events.append(reason))
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail('RSI tried a paid call'))) as client:
        relay = DeepSeekRelay(client, 'direct', ledger, scope)
        with pytest.raises(FinancialCapacityExceeded, match='cannot fund'):
            relay.send('candidate', {'model': 'deepseek-flash', 'messages': [{'role': 'user', 'content': 'Fixture'}]},
                       deadline=monotonic() + 10)
    assert len(events) == 1 and 'cannot fund' in events[0]


@pytest.mark.parametrize('integrity', [False, True])
def test_rsi_known_native_refusal_releases_wallet_exposure(tmp_path, integrity):
    from contextlib import nullcontext
    from time import monotonic
    from types import SimpleNamespace

    import httpx

    from private_client_graph.research.artifacts import BudgetExceeded
    from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError
    from private_client_graph.rsi.deepseek_relay import DeepSeekRelay

    scope = _scope(tmp_path, 'rsi', [Decimal('2')])
    refusal = JournalIntegrityError if integrity else BudgetExceeded

    def reject(*_):
        raise refusal('The native phase allowance is closed')

    ledger = SimpleNamespace(root=tmp_path / 'rsi-ledger', coding_profile=None, serial_dispatch=nullcontext,
                             reserve=reject, stop=lambda _: pytest.fail('A native admission refusal closed the relay'))
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail('RSI tried a paid call'))) as client:
        relay = DeepSeekRelay(client, 'direct', ledger, scope)
        with pytest.raises(refusal, match='native phase'):
            relay.send('candidate', {'model': 'deepseek-flash', 'messages': [{'role': 'user', 'content': 'Fixture'}]},
                       deadline=monotonic() + 10)
    assert funding_status(scope.policy, scope.study_root)['deepseek']['outstanding_usd'] == '0'


def test_openrouter_rejects_a_cross_account_wallet_reader(monkeypatch):
    import httpx
    from private_client_graph.research.provider_funding import read_provider_headroom

    def send(_client, request, **_kwargs):
        assert request.url.path == '/api/v1/key'
        return httpx.Response(200, request=request, json={'data': {
            'organization_id': request.headers['Authorization'], 'workspace_id': 'lab'}})

    monkeypatch.setattr(httpx.Client, 'send', send)
    with pytest.raises(FinancialCapacityExceeded, match='different accounts'):
        read_provider_headroom('openrouter', 'inference', management_key='wrong-account')
