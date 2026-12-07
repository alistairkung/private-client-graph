from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from private_client_graph.research.benchmark_v5.providers import construction_route
from private_client_graph.research.coordinator.authority import Budget, CapacityError
from private_client_graph.research.coordinator.rsi_contracts import (
    LiveFixedPolicy, RetainedAttempt, RetainedMeasurements,
)
from private_client_graph.research.coordinator.rsi_campaign_turn import turn_path
from private_client_graph.research.coordinator.rsi_live_fixed import graph_budget, judge_budget
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.git_store import git


def _attempt(index: int, repository: Path) -> RetainedAttempt:
    first = f'{index + 1:040x}'
    second = f'{index + 10:040x}'
    third = f'{index + 20:040x}'
    return RetainedAttempt(
        job=f'rsi-live-implementation-round-{index + 1}', round_id=f'round-{index + 1}',
        attempt=f'{index + 1:032x}', candidate=second, parent=first, tree=third,
        comparator=first, implementation='a' * 64, commitment='b' * 64,
        lineage='c' * 64, trusted_tests='d' * 64, repository=repository,
    )


def _scope(tmp_path: Path, count: int = 2) -> RetainedMeasurements:
    source = tmp_path / 'source-study'
    destination = tmp_path / 'measurement-study'
    repositories = tuple(tmp_path / f'application-{index}' for index in range(count))
    return RetainedMeasurements(
        source_root=source, source_grant='1' * 64, source_terminal='2' * 64,
        source_baseline='baseline', source_publication='3' * 64,
        destination_root=destination,
        attempts=tuple(_attempt(index, repository) for index, repository in enumerate(repositories)),
        review_requests=3,
    )


def _operation_owner(scope: RetainedMeasurements):
    live = SimpleNamespace(retained_measurements=scope, judge_calls_per_architecture=8)
    policy = SimpleNamespace(live=live, graph_calls_per_case=4, baseline='f' * 40)
    spec = SimpleNamespace(rsi_study=policy, desired_cases=6)
    route = SimpleNamespace(reservation=Decimal('0.01'))
    return SimpleNamespace(spec=spec, route=route, digest='e' * 64)


def test_retained_measurement_authority_accepts_only_exact_reserved_operations(tmp_path):
    from private_client_graph.research.coordinator.rsi_retained_measurement import verify_operation

    scope = _scope(tmp_path)
    owner = _operation_owner(scope)

    for index, attempt in enumerate(scope.attempts):
        reasoning = Budget(attempts=1, usd=owner.route.reservation)
        for offset in range(scope.review_requests):
            key = f'reason-{turn_path(scope.destination_root, index, 40 + offset).name}'
            verify_operation(owner, 'reasoning', key, reasoning)

        verify_operation(owner, 'rsi_graph', f'rsi-graph-{attempt.candidate}',
                         graph_budget(owner.spec.rsi_study.graph_calls_per_case * owner.spec.desired_cases))
        evaluation = value_digest([owner.digest, 'fixed-semantic', attempt.candidate])[:32]
        verify_operation(owner, 'evaluation', evaluation,
                         judge_budget(owner.spec.rsi_study.live.judge_calls_per_architecture))


def test_retained_measurement_authority_rejects_unlisted_or_nonmeasurement_work(tmp_path):
    from private_client_graph.research.coordinator.rsi_retained_measurement import verify_operation

    scope = _scope(tmp_path)
    owner = _operation_owner(scope)
    graph_bound = graph_budget(owner.spec.rsi_study.graph_calls_per_case * owner.spec.desired_cases)
    judge_bound = judge_budget(owner.spec.rsi_study.live.judge_calls_per_architecture)
    unlisted_reason = f'reason-{turn_path(scope.destination_root, 0, 43).name}'
    rejected = (
        ('reasoning', unlisted_reason, Budget(attempts=1, usd=owner.route.reservation)),
        ('rsi_implementation', scope.attempts[0].job, Budget(attempts=1, usd=owner.route.reservation)),
        ('rsi_graph', f'rsi-graph-{owner.spec.rsi_study.baseline}', graph_bound),
        ('evaluation', 'unlisted-evaluation', judge_bound),
    )
    for kind, key, bound in rejected:
        try:
            verify_operation(owner, kind, key, bound)
        except CapacityError:
            continue
        pytest.fail(f'Retained authority accepted {kind} operation {key}')


def test_legacy_live_policy_serialization_omits_retained_measurement_authority(tmp_path):
    legacy = LiveFixedPolicy(
        acceptance_file=tmp_path / 'acceptance.json', acceptance_sha256='a' * 64,
        judge_calls_per_architecture=8, evaluation_seconds=300, max_rounds=2,
    )

    assert 'retained_measurements' not in legacy.model_dump(mode='json')


@pytest.mark.parametrize(('verdict', 'classification', 'disposition'), [
    ('faithful', 'faithful_development_test', 'supported'),
    ('unfaithful', 'exploratory', 'untested'),
    ('uncertain', 'exploratory', 'untested'),
])
def test_retained_measurement_keeps_performance_but_only_faithful_results_test_hypothesis(
    tmp_path, monkeypatch, verdict, classification, disposition,
):
    from private_client_graph.research.coordinator import rsi_retained_measurement as measurement

    comparison = {'state': 'complete', 'graph_state': 'complete', 'evidence_state': 'complete',
                  'execution_stop': None}
    monkeypatch.setattr(measurement, 'read_round_plan', lambda _path: object())
    monkeypatch.setattr(measurement, 'round_result', lambda *_args: {
        'hypothesis_disposition': 'supported',
        'comparison': {'classification': 'complete_architectures', 'right': comparison},
    })
    attempt = SimpleNamespace(job='attempt-one', round_id='round-one', attempt='a' * 32,
                              candidate='1' * 40, parent='2' * 40, comparator='2' * 40,
                              commitment='3' * 64)
    review = {'verdict': verdict, 'rationale': 'Review assessment.', 'discrepancies': []}

    result = measurement._result(tmp_path, SimpleNamespace(digest='4' * 64), {'run_id': 'baseline'},
                                 attempt, tmp_path / 'source-round', {'run_id': 'treatment'}, review)

    assert result['measurement_classification'] == classification
    assert result['recovered_hypothesis_disposition'] == disposition
    assert result['comparison'] == {'classification': 'complete_architectures', 'right': comparison}
    assert result['original_disposition'] == 'untested'
    assert result['promotion_eligibility'] == 'not_authorized'


def test_retained_reviewer_packet_is_blinded_during_recovery_review(tmp_path):
    from private_client_graph.research.coordinator.rsi_campaign_review import _review
    from private_client_graph.research.coordinator.rsi_contracts import ImplementationAdmission

    repository = tmp_path / 'application'
    repository.mkdir()
    source = repository / 'candidate.py'
    source.write_text('VALUE = 1\n')
    git(repository, 'init', '--quiet')
    git(repository, 'add', 'candidate.py')
    git(repository, 'commit', '-qm', 'baseline')
    parent = git(repository, 'rev-parse', 'HEAD').decode().strip()
    source.write_text('VALUE = 2\n')
    git(repository, 'commit', '-qam', 'candidate')
    candidate = git(repository, 'rev-parse', 'HEAD').decode().strip()
    tree = git(repository, 'rev-parse', f'{candidate}^{{tree}}').decode().strip()

    round_dir = tmp_path / 'source-study' / 'rounds' / 'round-1'
    round_dir.mkdir(parents=True)
    plan = {
        'hypothesis': {'contrast': 'candidate versus comparator'},
        'intervention': {'acceptance': ['The candidate changes its output.'], 'specification': 'Change output.'},
    }
    (round_dir / 'plan.json').write_text(json.dumps({'plan': plan, 'digest': 'd' * 64}))
    admission = ImplementationAdmission(
        commitment='a' * 64, candidate=candidate, parent=parent, tree=tree,
        disposition='passed', trusted_tests='b' * 64,
    )
    retained = SimpleNamespace(review_requests=2)
    policy = SimpleNamespace(
        repository=repository, allows_application_test_edits=False,
        live=SimpleNamespace(retained_measurements=retained, campaign=None, evaluates_before_review=False),
    )
    owner = SimpleNamespace(spec=SimpleNamespace(rsi_study=policy), route=construction_route('deepseek-v4-pro'),
                            digest='c' * 64)
    captured = []

    def dispatch(_turn, packet, _decode):
        captured.append(packet)
        return {'status': 'accepted', 'tool': 'submit_implementation_review',
                'result': {'verdict': 'faithful', 'rationale': 'The specified output change is present.',
                           'discrepancies': []}}

    result = _review(tmp_path, tmp_path / 'measurement-study', owner, round_dir, admission,
                     cycle=0, recovery=True, dispatch=dispatch, repository=repository)

    assert result['verdict'] == 'faithful'
    assert len(captured) == 1
    packet = captured[0]
    assert 'Performance is withheld' in packet.prompt
    assert 'comparison' not in packet.payload
    assert 'graph_f1' not in packet.payload and 'evidence_adjusted_f1' not in packet.payload


def test_closed_round_recovery_pins_both_attempts_and_diagnostic_receipts(tmp_path):
    from private_client_graph.research.benchmark_v5.storage import put_record
    from private_client_graph.research.coordinator.rsi_retained_source import (
        _verify_acceptance_recheck, acceptance_recheck_path,
    )
    from private_client_graph.rsi.execution import Admission
    from private_client_graph.rsi.test_authority import TestAuthority, TrustedTestReceipt

    legacy = _scope(tmp_path)
    first, repair = legacy.attempts
    target = Admission(candidate=first.candidate, parent=first.parent, tree=first.tree,
                       image='e' * 64, implementation_attempt=first.attempt)
    authority = TestAuthority(baseline=first.parent, baseline_tree='f' * 40,
                              regression_tests=2, acceptance='retry_pilot')
    receipt = TrustedTestReceipt(commitment='1' * 64, target=target, application={'error': 'TimeoutError'},
                                 acceptance={'scenarios': dict.fromkeys(authority.scenarios, False)})
    document = receipt.model_dump(mode='json')
    first = first.model_copy(update={'acceptance_recheck': value_digest(document)})
    repair = repair.model_copy(update={
        'job': 'rsi-live-implementation-repair-round-1', 'round_id': first.round_id,
        'acceptance_recheck': '2' * 64,
    })
    scope = RetainedMeasurements.model_validate({
        **legacy.model_dump(exclude={'source_terminal', 'attempts'}), 'source_round_closure': '3' * 64,
        'attempts': (first, repair),
    })
    assert 'source_terminal' not in scope.model_dump(mode='json')
    assert 'source_round_closure' not in legacy.model_dump(mode='json')
    with pytest.raises(ValueError, match='both rechecked attempts'):
        RetainedMeasurements.model_validate({**scope.model_dump(), 'attempts': (first,)})
    path = acceptance_recheck_path(scope, first)
    path.parent.mkdir(mode=0o700)
    put_record(path, document)
    _verify_acceptance_recheck(scope, first, receipt, authority, receipt.commitment)
    with pytest.raises(ValueError, match='authorized receipt'):
        altered = first.model_copy(update={'acceptance_recheck': '4' * 64})
        _verify_acceptance_recheck(scope, altered, receipt, authority, receipt.commitment)
