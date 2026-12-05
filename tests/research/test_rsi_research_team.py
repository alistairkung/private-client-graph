"""Read-only team roles, evidence custody and protected completion windows."""

from types import SimpleNamespace

import pytest

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError
from private_client_graph.research.coordinator.rsi_contracts import DecisionContinuation, TeamAllowance
from private_client_graph.research.coordinator.rsi_team import TeamState, _team_result
from private_client_graph.research.coordinator.rsi_team_contracts import (
    AnalysisHandoff, CoordinatorDecision, TeamRevision,
)
from private_client_graph.research.coordinator import rsi_team_evidence
from private_client_graph.research.coordinator.rsi_team_evidence import catalogue, read_team_evidence


ALLOWANCE = TeamAllowance(direction=2, analysis=4, design=3, selection=4)


def record(phase, tool='', result=None, *, status='accepted'):
    return {'team_phase': phase, 'status': status, 'tool': tool, 'result': result or {}}


def test_role_budgets_are_immutable_and_completion_survives_repeated_reads():
    with pytest.raises(ValueError, match='fixed sum'):
        DecisionContinuation(history_sha256='a' * 64, progress_profile='protected-decision-v1',
                             reasoning_calls=ALLOWANCE.total - 1, team=ALLOWANCE)
    team = TeamState(ALLOWANCE)
    assert team.menu() == ('delegate_research',)
    assert team.downstream_calls() == 11
    team.consume(record('direction', 'delegate_research'))
    assert team.phase == 'analysis' and team.downstream_calls() == 7
    assert 'read_team_evidence' in team.menu()
    read = record('analysis', 'read_team_evidence', {'evidence': 'comparison'})
    team.consume(read)
    team.consume(read)
    assert team.progress['analysis'].observations == 1
    assert team.menu() == ('submit_analysis',)
    team.consume(record('analysis', status='rejected'))
    assert team.menu() == ('submit_analysis',)
    team.consume(record('analysis', 'submit_analysis'))
    assert team.phase == 'design' and team.downstream_calls() == 4
    assert team.menu() == ('submit_proposals', 'clarify_team_evidence')
    team.consume(record('design', 'clarify_team_evidence', {'evidence': 'case-a'}))
    assert team.menu() == ('submit_proposals',)


def test_revision_uses_original_role_capacity_and_leaves_final_coordinator_turns():
    team = TeamState(ALLOWANCE)
    team.consume(record('direction', 'delegate_research'))
    team.consume(record('analysis', 'submit_analysis'))
    team.consume(record('design', 'submit_proposals', {'proposals': []}))
    assert team.can_revise('analyst') and team.can_revise('designer')
    team.consume(record('selection', 'revise_team_handoff', {'role': 'designer'}))
    assert team.phase == 'design' and team.remaining('design') == 2
    assert team.menu() == ('submit_proposals',)
    team.consume(record('design', status='provider_attempt_unavailable'))
    team.consume(record('design', 'submit_proposals', {'proposals': []}))
    assert team.menu() == ('decide_research',)
    assert team.remaining('selection') == 3
    team.consume(record('selection', 'decide_research'))
    with pytest.raises(JournalIntegrityError, match='outside its authorized phase'):
        team.consume(record('selection', 'decide_research'))


def test_analyst_must_cite_custodied_evidence_and_coordinator_may_decline():
    history = {'completed_round': 'r2', 'rounds': {'r1': {}, 'r2': {}}, 'cases': {'a': {}},
               'checkpoint_reads': [], 'observations': {}}
    team = TeamState(ALLOWANCE, phase='analysis')
    analyst = AnalysisHandoff(disposition='insufficient_evidence',
        facts=[{'observation': 'Unresolved.', 'evidence': ['untouched-final']}],
        recurring_patterns=[], mechanisms=[], limitations='Insufficient evidence.', open_questions=[])
    with pytest.raises(ValueError, match='Cite evidence already supplied'):
        _team_result(None, team, history, {}, 'submit_analysis', analyst)
    coordinator = CoordinatorDecision(decision='decline', interpretation='The outcome is inconclusive.',
        rationale='The paired case remains unresolved.', alternatives_considered='No discriminating proposal.',
        evidence=['comparison'])
    team.phase = 'selection'
    assert _team_result(None, team, history, {}, 'decide_research', coordinator)['team_decline']
    with pytest.raises(ValueError, match='enough role capacity'):
        team.spent['design'] = 2
        request = TeamRevision(role='designer', question='Review the contrast.', evidence=['comparison'])
        _team_result(None, team, history, {}, 'revise_team_handoff', request)


def test_candidate_code_reads_the_verified_historical_admission_only(monkeypatch, tmp_path):
    checkpoint = tmp_path / 'checkpoint'
    recovery = tmp_path / 'recovery'
    candidate_repo = tmp_path / 'candidate'
    policy = SimpleNamespace(repository=tmp_path / 'base', baseline='base',
        live=SimpleNamespace(baseline_recovery=SimpleNamespace(source_root=checkpoint), decision_continuation=None))
    donor = SimpleNamespace(spec=SimpleNamespace(rsi_study=SimpleNamespace(
        live=SimpleNamespace(baseline_recovery=SimpleNamespace(source_root=recovery)))))
    recovered = SimpleNamespace(spec=SimpleNamespace(rsi_study=SimpleNamespace(repository=candidate_repo)))
    monkeypatch.setattr(rsi_team_evidence, 'open_grant', lambda root: ({checkpoint: donor, recovery: recovered}[root], None))
    monkeypatch.setattr(rsi_team_evidence, 'study_ledger', lambda root: root)
    called = []
    monkeypatch.setattr(rsi_team_evidence, 'admitted_runtime', lambda root, directory, owner, sha: called.append((root, sha)))

    def git(repo, *args):
        assert repo == candidate_repo
        if args == ('rev-parse', 'admitted^{tree}'):
            return b'candidate-tree'
        assert args == ('show', 'admitted:private_client_graph/app.py')
        return b'candidate implementation'

    monkeypatch.setattr(rsi_team_evidence, 'git', git)
    history = {'completed_round': 'r2', 'cases': {}, 'observations': {},
               'rounds': {'r2': {'completed_recovery': {'admission': {'candidate': 'admitted', 'tree': 'candidate-tree'}}}}}
    plan = SimpleNamespace(spec=SimpleNamespace(rsi_study=policy))
    handles = catalogue(history, {'application_paths': ['private_client_graph/app.py']})
    result = read_team_evidence(plan, history, handles, 'candidate-code-0')
    assert result['observation']['excerpt'] == 'candidate implementation'
    assert called == [(recovery, 'admitted')]
    with pytest.raises(ValueError, match='listed in the current packet'):
        read_team_evidence(plan, history, handles, 'historical-human-architecture')


def test_analyst_revision_needs_one_read_and_two_completion_opportunities():
    allowance = ALLOWANCE.model_copy(update={'analysis': 3})
    team = TeamState(allowance)
    team.consume(record('direction', 'delegate_research'))
    team.consume(record('analysis', 'submit_analysis'))
    team.consume(record('design', 'submit_proposals', {'proposals': []}))
    assert not team.can_revise('analyst')
    assert team.can_revise('designer')


def test_team_terminal_cannot_claim_a_scientific_decline_without_native_handoff(tmp_path):
    from private_client_graph.research.benchmark_v5.storage import put_record
    from private_client_graph.research.coordinator.rsi_team_replay import _verify_team_terminal

    put_record(tmp_path / 'terminal.json', {'reason': 'no_useful_action', 'interpretation': 'A conclusion.'})
    with pytest.raises(JournalIntegrityError, match='differs from the Coordinator decision'):
        _verify_team_terminal(tmp_path, record('selection', status='rejected'), None)
    previous = record('selection', 'decide_research', {'team_decline': True, 'interpretation': 'A conclusion.'})
    _verify_team_terminal(tmp_path, previous, None)


@pytest.mark.parametrize('trailing', ['following-outcome', 'undispatched-request', 'same-turn-response'])
def test_exhaustion_replay_rejects_unverified_trailing_artifacts(tmp_path, trailing):
    from private_client_graph.research.coordinator.rsi_team_replay import _verify_exhaustion

    team = TeamState(ALLOWANCE)
    team.consume(record('direction', status='rejected'))
    team.consume(record('direction', status='rejected'))
    stop = tmp_path / '000002'
    stop.mkdir()
    outcome = {'status': 'team_exhausted', 'team_phase': 'direction'}
    receipt = stop / 'outcome.json'
    receipt.write_text('{}')
    _verify_exhaustion(receipt, team, outcome)
    if trailing == 'same-turn-response':
        artifact = stop / 'response.json'
    else:
        later = tmp_path / '000003'
        later.mkdir()
        artifact = later / ('outcome.json' if trailing == 'following-outcome' else 'request.json')
    artifact.write_text('{}')
    with pytest.raises(JournalIntegrityError, match='trailing turns'):
        _verify_exhaustion(receipt, team, outcome)
