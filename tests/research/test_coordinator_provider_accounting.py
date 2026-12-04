from decimal import Decimal

import pytest

from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case, verify_case
from private_client_graph.research.benchmark_v5.contracts import preferred_qualification
from private_client_graph.research.benchmark_v5.providers import OpenRouter, ProviderResponse
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, LiveAuthority, read_record
from private_client_graph.research.coordinator.authority import (
    Budget, CapacityError, ProviderLimits, provider_available, reserve_capacity, settle_capacity,
    settle_case_capacity, study_ledger, verify_capacity,
)
from private_client_graph.research.retained_inputs import value_digest

from test_benchmark_v5_case import DocumentaryProvider, request
from test_research_coordinator import approval


def test_development_provider_holds_cannot_borrow_from_other_provider_or_final(tmp_path):
    root = tmp_path / 'study'
    plan = approval(root, provider_limits={'deepseek': '35', 'openrouter': '16'}, max_usd='51')
    amount = Budget(attempts=1, usd=Decimal('14'))
    reserve_capacity(root, 'case-first', value_digest('case'), amount, kind='case')

    with pytest.raises(CapacityError, match='openrouter development capacity'):
        reserve_capacity(root, 'reason-first', value_digest('reason'), Budget(attempts=1, usd=3),
                         kind='reasoning')
    with pytest.raises(CapacityError, match='deepseek development capacity'):
        reserve_capacity(root, 'graph-first', value_digest('eval'), Budget(attempts=1, usd=36),
                         kind='evaluation')
    with pytest.raises(CapacityError, match='approved development operations'):
        reserve_capacity(root, 'final', value_digest('final'), Budget(attempts=1, usd=1), kind='final')

    reserve_capacity(root, 'evaluation', value_digest('eval'), Budget(attempts=1, usd=35), kind='evaluation')
    assert provider_available(root, plan) == ProviderLimits(deepseek=0, openrouter=2)


def test_provider_protection_is_checked_even_with_aggregate_room(tmp_path):
    root = tmp_path / 'study'
    approval(root, provider_limits={'deepseek': '35', 'openrouter': '16'}, max_usd='51')
    with pytest.raises(CapacityError, match='openrouter development capacity'):
        reserve_capacity(root, 'case-first', value_digest('case'), Budget(attempts=10, usd=14), kind='case',
                         protected=Budget(attempts=2, usd=3), protected_providers=ProviderLimits(openrouter=3))


class MeteredCase(OpenRouter):
    def __init__(self):
        self.calls = 0

    def __call__(self, packet):
        self.calls += 1
        response = DocumentaryProvider()(packet)
        if packet.stage != 'design':
            return response
        return ProviderResponse(output=response.output, model=packet.route.model, provider=packet.route.provider,
                                generation_id='gen-design', usd='0.001', prompt_tokens=100, completion_tokens=100)


def _reserve_case(root, plan, key):
    case = preflight_case(plan.spec.case_policy)
    limits = case.request.limits
    authority = reserve_capacity(root, key, case.digest, Budget(attempts=limits.attempts, usd=limits.max_usd),
                                 kind='case')
    identity = submit_case(root, case, request_key=key, authority=authority)
    return case, identity


def test_case_reconciles_only_individually_verified_costs_and_protects_unknowns(tmp_path):
    root = tmp_path / 'study'
    plan = approval(root, provider_limits={'deepseek': '35', 'openrouter': '16'}, max_usd='51')
    key = 'case-first'
    case, identity = _reserve_case(root, plan, key)
    outcome = continue_case(root, identity, MeteredCase())
    assert outcome.disposition == 'admitted'
    assert outcome.reported_usd is None
    assert verify_case(root, identity) == outcome

    settle_case_capacity(root, key)
    expected = outcome.reserved_usd - case.request.qualification.designer.reservation + Decimal('0.001')
    ledger = study_ledger(root)
    charge = Budget.model_validate(read_record(ledger / 'coordinator' / 'settled' / f'{key}.json'))
    assert charge == Budget(attempts=outcome.attempts, usd=expected)
    verify_capacity(root, plan, terminal=True)
    assert provider_available(root, plan).openrouter == Decimal('16') - expected

    (ledger / 'v5-case-completions' / f'v5-{identity}-design.json').unlink()
    with pytest.raises(JournalIntegrityError, match='verified charge'):
        provider_available(root, plan)


def test_case_receipt_without_shared_completion_keeps_full_reservation(tmp_path):
    root = tmp_path / 'study'
    plan = approval(root, provider_limits={'deepseek': 35, 'openrouter': 16}, max_usd=51)
    key = 'case-first'
    _, identity = _reserve_case(root, plan, key)
    outcome = continue_case(root, identity, MeteredCase())
    (study_ledger(root) / 'v5-case-completions' / f'v5-{identity}-design.json').unlink()

    with pytest.raises(JournalIntegrityError, match='verified charge'):
        settle_capacity(root, key, Budget(attempts=outcome.attempts, usd=0))
    settle_case_capacity(root, key)
    assert provider_available(root, plan).openrouter == Decimal(16) - outcome.reserved_usd


def test_understated_case_hold_is_refused_before_dispatch(tmp_path):
    root = tmp_path / 'study'
    plan = approval(root, provider_limits={'deepseek': 35, 'openrouter': 16}, max_usd=51)
    case = preflight_case(plan.spec.case_policy)
    authority = reserve_capacity(root, 'case-first', case.digest, Budget(attempts=1, usd=1), kind='case')

    with pytest.raises(ValueError, match='Coordinator capacity commitment'):
        submit_case(root, case, request_key='case-first', authority=authority)


def test_staged_case_can_fund_first_qualification_without_all_optional_work(tmp_path):
    root = tmp_path / 'study'
    policy = request(limits={
        'attempts': 14, 'max_usd': 3, 'repairs': 1,
        'tool_execution': {'stages': ['author'], 'model_turns': 1, 'tool_actions': 1},
    }, qualification={'max_sources': 2})
    with pytest.raises(ValueError, match='Insufficient authorization'):
        approval(root, case_policy=policy)

    plan = approval(root, case_policy=policy, staged_case_capacity=True,
                    provider_limits={'deepseek': 35, 'openrouter': 16}, max_usd=51)
    assert plan.case_path.attempts == 12
    _, identity = _reserve_case(root, plan, 'case-first')
    outcome = continue_case(root, identity, MeteredCase())

    assert outcome.disposition == 'admitted'
    assert verify_case(root, identity) == outcome


def test_native_case_cannot_draw_a_provider_capped_task_without_a_hold(tmp_path):
    root = tmp_path / 'study'
    plan = approval(root, provider_limits={'deepseek': 35, 'openrouter': 16}, max_usd=51)
    case = preflight_case(plan.spec.case_policy)
    identity = submit_case(root, case, request_key='outside-hold',
                           authority=LiveAuthority(plan_digest=case.digest, task_cap=plan.spec.attempts,
                                                   approval_reference='fixture-owner'))
    transport = MeteredCase()

    outcome = continue_case(root, identity, transport)

    assert outcome.disposition == 'failed'
    assert 'requires a Coordinator hold' in outcome.reason
    assert outcome.attempts == transport.calls == 0


def test_staged_draft_calls_cannot_spend_the_independent_qualification_hold(tmp_path):
    root = tmp_path / 'study'
    profile = preferred_qualification().model_copy(update={'max_sources': 1})
    policy = request(qualification=profile, coordination={'reflection': {'draft_turns': 3, 'draft_repairs': 0}},
                     limits={'attempts': 15, 'max_usd': 4, 'repairs': 0, 'total_input_tokens': 1000000,
                             'total_output_tokens': 1000000})
    plan = approval(root, case_policy=policy, staged_case_capacity=True,
                    provider_limits={'deepseek': 35, 'openrouter': 16}, max_usd=51)
    assert plan.case_path.attempts == policy.limits.attempts
    _, identity = _reserve_case(root, plan, 'case-first')

    class UnresolvedDraft(MeteredCase):
        def __call__(self, packet):
            if packet.stage == 'reflect':
                self.calls += 1
                return ProviderResponse(output={})
            return super().__call__(packet)

    transport = UnresolvedDraft()
    outcome = continue_case(root, identity, transport)
    assert outcome.disposition == 'limits_reached'
    assert outcome.attempts == transport.calls == 3
    assert verify_case(root, identity) == outcome


def test_unset_provider_accounting_preserves_serialized_grant_and_authority(tmp_path):
    root = tmp_path / 'study'
    plan = approval(root)
    assert provider_available(root, plan) is None
    assert not {'provider_limits', 'rsi_study', 'staged_case_capacity'} & plan.spec.model_dump().keys()
    case = preflight_case(plan.spec.case_policy)
    authority = reserve_capacity(root, 'case-first', case.digest, Budget(attempts=1, usd=1), kind='case')
    assert not {'case_capacity', 'staged_completion'} & authority.model_dump().keys()
    assert 'provider' not in read_record(study_ledger(root) / 'coordinator' / 'capacity' / 'case-first.json')
