from decimal import Decimal
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
import json

import httpx
import pytest

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.coordinator import rsi_development as development
from private_client_graph.research.coordinator.authority import Budget, ProviderLimits
from private_client_graph.research.live_accounting import initialize_task, read_task
from private_client_graph.research.provider_funding import RollingFunds, WalletPolicy, funding_status
from private_client_graph.rsi import opencode
from private_client_graph.rsi.live_authority import allowance


@pytest.mark.parametrize('settled', [True, False])
def test_development_inference_is_separately_bound_metered_and_replayed(tmp_path, monkeypatch, settled):
    root = tmp_path / 'study'
    root.mkdir(mode=0o700)
    initialize_task(root, 'development inference integration test')
    ledger = Path(read_task(root)['ledger'])
    key = 'rsi-live-implementation-r1'
    coordinator = ledger / 'coordinator'
    job = SimpleNamespace(key=key, path=coordinator / key, directory=coordinator,
                          kind='rsi_implementation', commitment='1' * 64,
                          plan=SimpleNamespace(spec=SimpleNamespace(attempts=20, rsi_study=SimpleNamespace(
                              live=SimpleNamespace(campaign=SimpleNamespace(development_requests=1))))))
    put_record(job.path / 'request.json', {'commitment':job.commitment})
    policy = WalletPolicy(directory=tmp_path/'wallet', openrouter_protected_usd=Decimal(12),
                          deepseek_protected_usd=Decimal(12))
    funds = RollingFunds(policy, root, openrouter='unused', deepseek='placeholder',
                         headroom=lambda name, key: Decimal(24))
    monkeypatch.setattr(development, 'funds_for', lambda _root: funds)
    monkeypatch.setattr(development, 'open_grant', lambda _root: (job.plan, 'fixture owner'))
    cap = allowance('candidate').reserve_usd
    protected = Budget(attempts=2, usd=Decimal('0.1'))
    providers = ProviderLimits(deepseek=Decimal('0.1'))

    def reserve(study, operation, commitment, budget, *, kind, protected, protected_providers):
        assert (study, operation, commitment) == (root, development.PREFIX+key, job.commitment)
        assert kind == 'rsi_development' and budget == Budget(attempts=1, usd=cap)
        assert protected.attempts == 2 and protected_providers == providers
        put_record(coordinator / 'capacity' / f'{operation}.json', {'digest': commitment, 'bound': budget.model_dump(mode='json')})
        return SimpleNamespace(task_cap=20, approval_reference='fixture owner')

    monkeypatch.setattr(development, 'reserve_capacity', reserve)
    charges = []
    monkeypatch.setattr(development, 'settle_capacity', lambda study, operation, usage: charges.append(usage))
    seen = []

    def provider(request):
        assert str(request.url) == 'https://api.deepseek.com/chat/completions'
        body = json.loads(request.content)
        seen.append(body)
        assert body['model'] == 'deepseek-flash' and body['stream'] is False and body['max_tokens'] == 2048
        if not settled:
            raise httpx.ReadError('Provider result is uncertain')
        return httpx.Response(200, json={'model':'deepseek-flash','choices':[{'message':{'content':'fixture'}}],
                                         'usage':{'prompt_tokens':100,'completion_tokens':20,'total_tokens':120}})

    with httpx.Client(transport=httpx.MockTransport(provider), trust_env=False) as client:
        transport = SimpleNamespace(client=client, api_key='placeholder')
        execute = development.completion(root, job, transport, protected, providers, lambda: None)
        assert execute is not None
        body = {'model':'deepseek-flash','messages':[{'role':'user','content':'Synthetic development Source'}]}
        with pytest.raises(ValueError, match='model differs'):
            execute({**body, 'model':'deepseek-v4-pro'}, monotonic()+10)
        if settled:
            receipt, answer = execute(body, monotonic()+10)
            assert json.loads(answer)['choices'][0]['message']['content'] == 'fixture'
        else:
            with pytest.raises(ValueError, match='Unable to reconcile'):
                execute(body, monotonic()+10)
        with pytest.raises(ValueError):
            execute(body, monotonic()+10)
        assert len(seen) == 1
        development.settle(root, job)
        with pytest.raises(ValueError, match='coding job is closed'):
            execute(body, monotonic()+10)
    assert charges == [Budget(attempts=1, usd=Decimal('0.000054') if settled else cap)]
    wallet = funding_status(policy, root)
    assert Decimal(wallet['deepseek']['verified_usd']) == (Decimal('0.000054') if settled else 0)
    assert Decimal(wallet['deepseek']['outstanding_usd']) == (0 if settled else cap)
    assert wallet['openrouter']['verified_usd'] == '0'
    assert len(list((ledger/'reservations').glob('*.json'))) == 1
    if settled:
        replay = read_record(coordinator/'capacity'/f'{development.PREFIX+key}.json')
        file = coordinator/(development.PREFIX+key)/'receipts'/f'{receipt}.response.json'
        preserved = read_record(file)
        file.write_text(json.dumps({**preserved, 'body': '{}'}))
        with pytest.raises(JournalIntegrityError, match='retained model exchange'):
            development.verified_charge(root, ledger, development.PREFIX+key, replay)


def test_development_bridge_routing_does_not_abort_coding_after_a_denial(monkeypatch):
    packets = iter([b'{"model":"other"}', b'{"model":"deepseek-flash"}', b''])
    stream = SimpleNamespace(line=lambda **_kwargs: next(packets), deadline=monotonic()+10)
    seen = []

    def completion(body, deadline):
        if body['model'] != 'deepseek-flash':
            raise ValueError('Disallowed')
        return 'attempt', b'{"choices":[{"message":{"content":"fixture"}}]}'

    monkeypatch.setattr(opencode, 'write_input', lambda _stdin, payload, _deadline: seen.append(json.loads(payload)))
    opencode._serve_development(None, stream, completion)
    assert [response['status'] for response in seen] == [403, 200]
    assert {response['content_type'] for response in seen} == {'application/json'}


@pytest.mark.parametrize('same_id', [True, False])
def test_open_development_history_cannot_enter_final_evaluation_under_another_id(monkeypatch, same_id):
    from hashlib import sha256

    from private_client_graph.research.coordinator import rsi_development_exposure, rsi_final

    source = 'An open synthetic development Source.'
    monkeypatch.setattr(rsi_development_exposure, 'OPEN_CASE_IDS', {'open-case'})
    monkeypatch.setattr(rsi_development_exposure, 'OPEN_SOURCE_SHA256', {sha256(source.encode()).hexdigest()})
    reference = SimpleNamespace(sources=[SimpleNamespace(text='Reworded Source.' if same_id else source.replace(' ', '\n'))])
    result = SimpleNamespace(case_id='open-case' if same_id else 'renamed-case', reference=reference)
    monkeypatch.setattr(rsi_final, 'load_cases', lambda *_args: [result])
    with pytest.raises(ValueError, match='previously used development Case or Source'):
        rsi_final._verify_development_exposure(None, None, None, {'rounds': {}}, None)


def test_host_integrity_fault_does_not_become_a_local_request_denial(monkeypatch):
    stream = SimpleNamespace(line=lambda **_kwargs: b'{}', deadline=monotonic()+10)

    def bad_binding(*_args):
        raise JournalIntegrityError('changed authority')

    monkeypatch.setattr(opencode, 'write_input', lambda *_args: pytest.fail('Host integrity fault returned as a 403'))
    with pytest.raises(JournalIntegrityError, match='changed authority'):
        opencode._serve_development(None, stream, bad_binding)
