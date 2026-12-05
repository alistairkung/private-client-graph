from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
import json

import pytest

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5 import snapshot as snapshot_module
from private_client_graph.research.benchmark_v5.fixed_development import load_v4_development_cases
from private_client_graph.research.benchmark_v5.protected_rsi import BaselineRecovery
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, private_root, put_record, read_record
from private_client_graph.research.coordinator import (
    __main__ as cli, rsi_baseline_recovery, rsi_continuation, rsi_contracts, rsi_live_fixed,
)
from private_client_graph.research.coordinator.authority import (
    ProviderLimits, StudySpec, authorize_study, available, implementation_budget, preview_study, study_ledger,
)
from private_client_graph.research.coordinator.contracts import RoundPlan
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_PROFILE
from private_client_graph.research.coordinator.rsi_confirmed import require_candidate_review
from private_client_graph.research.coordinator.rsi_contracts import (
    ConfirmedExecution, ConfirmedGuardrails, DecisionContinuation, ImplementationAdmission,
    LiveFixedPolicy, RsiStudyPolicy, StandingRequirements, TeamAllowance,
)
from private_client_graph.research.live_accounting import initialize_task
from private_client_graph.research.retained_inputs import value_digest

from test_benchmark_v5_fixed_development import v4_archive
from test_coordinator_rsi_implementation import _owner_grant
from test_rsi_improvement_study import intervention_plan


_HASH = 'a' * 64


def _existing_grant(root, plan):
    initialize_task(private_root(root), 'Provider-free retained execution')
    started = datetime.now(timezone.utc)
    directory = study_ledger(root) / 'coordinator'
    put_record(directory / 'grant.json', {'plan': plan.model_dump(mode='json'), 'digest': plan.digest,
        'approval_reference': 'fixture', 'authorized_at': started.isoformat(),
        'dispatch_deadline': (started + timedelta(seconds=plan.spec.dispatch_window_seconds)).isoformat()})
    return directory


@pytest.fixture
def stopped_confirmed(tmp_path, monkeypatch, v4_archive):
    proposal_root, stopped = tmp_path / 'proposal', tmp_path / 'stopped'
    template = _owner_grant(tmp_path)
    baseline = template.request.parent
    monkeypatch.setattr(rsi_contracts, 'HACKATHON_BASELINE', baseline)
    custody, _, _ = v4_archive
    selection = SnapshotSelection(v4_development=('v4_a0', 'v4_a1', 'v4_a2'), rationale='Test the full fixture snapshot')
    case, = load_v4_development_cases(custody, ('v4_a0',))
    cases = {key: case.model_copy(update={'case_id': key}) for key in selection.v4_development}
    monkeypatch.setattr(snapshot_module, 'load_v4_development_cases', lambda _, keys: tuple(cases[key] for key in keys))
    snapshot = publish_snapshot(stopped, selection, v4_custody=custody)
    acceptance = tmp_path / 'acceptance.json'
    acceptance.write_text(json.dumps(template.test_authority.model_dump(mode='json')['acceptance']))
    acceptance.chmod(0o600)
    round_plan = RoundPlan.model_validate(intervention_plan() | {'judge_calls': 8})
    data = round_plan.model_dump(mode='json')
    lineage = {'parent': baseline, 'incumbent': baseline, 'comparator': baseline, 'additional_ancestry': []}
    proposal = {'plan': data, 'digest': value_digest(data), 'lineage': value_digest(lineage)}
    decision = {'team_decision': {'decision': 'select'}, 'proposal': {'kind': 'new_intervention_proposal',
                                                                    'proposal': proposal, 'round_id': round_plan.round_id}}
    old_recovery = BaselineRecovery(source_root=tmp_path / 'preceding', destination_root=proposal_root,
        source_grant=_HASH, source_run='baseline', source_publication=_HASH, source_assessment=_HASH,
        source_receipts=_HASH, source_result=_HASH, source_terminal=_HASH, reused_judgments=1, payable_judgments=0)
    continuation = DecisionContinuation(history_sha256=_HASH, reasoning_calls=4,
        progress_profile='protected-decision-v1', resume_team_proposal=True,
        team=TeamAllowance(direction=0, analysis=0, design=1, selection=1, recovery=2))
    live = LiveFixedPolicy(acceptance_file=acceptance, acceptance_sha256=checksum(acceptance.read_bytes()),
                           judge_calls_per_architecture=8, evaluation_seconds=30, max_rounds=1,
                           baseline_recovery=old_recovery, decision_continuation=continuation)
    policy = RsiStudyPolicy(mode='fixed', fixed_snapshot=snapshot.digest, repository=template.repository,
        baseline=baseline, baseline_tree=template.parent_tree, image=template.image, regression_tests=3,
        implementation_attempts=2, coding_profile='compacting-v1', live=live,
        standing=StandingRequirements(graph_f1=0, evidence_adjusted_f1=0, maximum_unavailable=0))
    original_spec = StudySpec(objective='Verify one delivery intervention', desired_cases=3, attempts=254,
        max_usd=Decimal('10'), provider_limits=ProviderLimits(deepseek=10), dispatch_window_seconds=3600,
        rsi_study=policy, reasoning_profile=DIRECT_PROFILE)
    proposal_plan = preview_study(original_spec)
    proposal_dir = _existing_grant(proposal_root, proposal_plan)
    put_record(proposal_dir / 'recursive-decision.json', decision)
    confirmed = ConfirmedExecution(round_id=round_plan.round_id, proposal_sha256=proposal['digest'],
        decision_sha256=checksum((proposal_dir / 'recursive-decision.json').read_bytes()), additional_dispatch_seconds=30,
        guardrails=ConfirmedGuardrails(minimum_true_positives=1, maximum_false_positives=0, delivery_cases=('v4_a0',),
                                      no_missing_edges_cases=('v4_a1',), watch_cases=('v4_a2',)))
    old = old_recovery.model_copy(update={'source_root': proposal_root, 'source_grant': proposal_plan.digest,
                                          'destination_root': stopped})
    live = live.model_copy(update={'baseline_recovery': old, 'confirmed_execution': confirmed, 'decision_continuation': None})
    policy = policy.model_copy(update={'live': live})
    budget = implementation_budget(policy.implementation_attempts, policy.coding_profile) + rsi_live_fixed.architecture_budget(
        proposal_plan.model_copy(update={'spec': original_spec.model_copy(update={'rsi_study': policy})}))
    old_spec = original_spec.model_copy(update={'rsi_study': policy, 'dispatch_window_seconds': 3300,
        'attempts': budget.attempts, 'max_usd': budget.usd, 'provider_limits': ProviderLimits(deepseek=budget.usd)})
    owner = preview_study(old_spec)
    donor = _existing_grant(stopped, owner)
    rsi_baseline_recovery.claim_replacement(owner, old)
    terminal = {'reason': 'limits_reached', 'interpretation': 'The native Run window exceeds the remaining study deadline',
                'rounds': [round_plan.round_id], 'partial_rounds': [round_plan.round_id]}
    put_record(donor / 'terminal.json', terminal)
    directory = donor / 'rounds' / round_plan.round_id
    put_record(directory / 'plan.json', proposal)
    put_record(directory / 'lineage.json', lineage)
    baseline_dir = donor / 'fixed-baseline'
    put_record(baseline_dir / 'baseline-run.json', {'run_id': 'baseline', 'publication': _HASH, 'pair': None, 'comparison': None})
    put_record(baseline_dir / 'baseline-result.json', {'true_positive': 1, 'false_positive': 0})
    recovery = old.model_copy(update={'source_root': stopped, 'source_grant': owner.digest,
        'source_terminal': checksum((donor / 'terminal.json').read_bytes()),
        'source_result': checksum((baseline_dir / 'baseline-result.json').read_bytes())})

    monkeypatch.setattr(rsi_baseline_recovery, '_verify_source_evaluation', lambda *_: None)
    monkeypatch.setattr(rsi_continuation, 'verify_decision', lambda root, *_: decision if root == proposal_root else None)
    monkeypatch.setattr(rsi_live_fixed, 'completion_window', lambda source, _: {'minimum_seconds': 600}
                        if source == proposal_root else {})

    def replacement(root, **changes):
        publish_snapshot(root, selection, v4_custody=custody)
        execution = confirmed.model_copy(update={'resume_before_coding': True, 'additional_dispatch_seconds': 7200} | changes)
        rules = live.model_copy(update={'baseline_recovery': recovery.model_copy(update={'destination_root': root}),
                                        'confirmed_execution': execution})
        return old_spec.model_copy(update={'dispatch_window_seconds': 7200,
                                           'rsi_study': policy.model_copy(update={'live': rules})})

    return owner, donor, recovery, replacement


def test_before_coding_authority_moves_once_from_the_stopped_execution(tmp_path, stopped_confirmed):
    owner, donor, recovery, replacement = stopped_confirmed
    first, second = tmp_path / 'first', tmp_path / 'second'
    spec = replacement(first)
    preview = preview_study(spec)
    terminal = (donor / 'terminal.json').read_bytes()
    assert authorize_study(first, spec, approved_digest=preview.digest, approval_reference='fixture') == preview
    assert read_record(rsi_baseline_recovery._replacement_claim_path(recovery)) == {'replacement_grant': preview.digest}
    assert available(first, preview) == owner.spec.budget
    assert (donor / 'terminal.json').read_bytes() == terminal
    another = replacement(second)
    with pytest.raises(JournalIntegrityError, match='already transferred'):
        authorize_study(second, another, approved_digest=preview_study(another).digest, approval_reference='fixture')
    assert not (second / 'live-task.json').exists()


@pytest.mark.parametrize(('alteration', 'rejection'), [('proposal', 'preserve the confirmed experiment'),
    ('provider_request', 'sealed time stop before coding'), ('deadline', 'preserve the confirmed experiment')])
def test_before_coding_grant_refuses_changed_scope_or_provider_use(tmp_path, stopped_confirmed, alteration, rejection):
    _, donor, recovery, replacement = stopped_confirmed
    root = tmp_path / 'replacement'
    changes = {'proposal_sha256': 'b' * 64} if alteration == 'proposal' else {}
    if alteration == 'deadline':
        changes['additional_dispatch_seconds'] = 8000
    if alteration == 'provider_request':
        put_record(donor.parent / 'reservations' / 'prior.json', {'provider': 'deepseek'})
    spec = replacement(root, **changes)
    with pytest.raises(JournalIntegrityError, match=rejection):
        authorize_study(root, spec, approved_digest=preview_study(spec).digest, approval_reference='fixture')
    assert not rsi_baseline_recovery._replacement_claim_path(recovery).exists()


def test_review_is_required_and_bound_to_the_admitted_candidate(tmp_path, stopped_confirmed):
    owner, _, _, replacement = stopped_confirmed
    plan = preview_study(replacement(tmp_path / 'replacement'))
    admission = ImplementationAdmission(commitment=_HASH, candidate='a' * 40, parent=owner.spec.rsi_study.baseline,
                                        tree='b' * 40, disposition='passed', trusted_tests='c' * 64)
    with pytest.raises(JournalIntegrityError, match='requires operator review'):
        require_candidate_review(tmp_path, plan, admission)
    with pytest.raises(JournalIntegrityError, match='declined'):
        require_candidate_review(tmp_path, plan, admission, lambda *_: False)
    recorded = []

    def inspect(repository, parent, candidate):
        recorded.append((repository, parent, candidate))
        return True

    require_candidate_review(tmp_path, plan, admission, inspect)
    require_candidate_review(tmp_path, plan, admission)
    assert recorded == [(plan.spec.rsi_study.repository, admission.parent, admission.candidate)]
    with pytest.raises(JournalIntegrityError, match='requires operator review'):
        require_candidate_review(tmp_path, plan, admission.model_copy(update={'candidate': 'd' * 40}))


def test_operator_review_prints_safe_diff_and_requires_exact_commit(monkeypatch, tmp_path, capsys):
    candidate = 'a' * 40
    monkeypatch.setattr(cli.subprocess, 'check_output', lambda *_, **__: '+fixture\x1b[2J\n')
    monkeypatch.setattr(cli.sys, 'stdin', StringIO(candidate + '\n'))
    assert cli._review_admitted_diff(tmp_path, 'b' * 40, candidate)
    assert '\\x1b' in capsys.readouterr().err
    monkeypatch.setattr(cli.sys, 'stdin', StringIO('yes\n'))
    assert not cli._review_admitted_diff(tmp_path, 'b' * 40, candidate)
