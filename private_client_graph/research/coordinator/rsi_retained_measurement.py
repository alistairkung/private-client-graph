"""Measure an owner-sealed inventory without reopening its research campaign."""

from pathlib import Path
from typing import TYPE_CHECKING

from private_client_graph.research.benchmark_v5.evaluation import EvaluationResult, verify_evaluation
from private_client_graph.research.benchmark_v5.protected_rsi import ProtectedPair, read_protected_pair
from private_client_graph.research.benchmark_v5.providers import CaseProvider
from private_client_graph.research.benchmark_v5.snapshot import Snapshot, verify_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.execution import Admission

from .authority import (
    Budget, CapacityError, OperationKind, ProviderLimits, StudyPlan, graph_budget, study_ledger, verify_capacity,
)
from .outcomes import round_result
from .rsi_campaign_review import _review, review_start
from .rsi_campaign_turn import role_turn, turn_path
from .rsi_contracts import ImplementationAdmission, LiveFixedPolicy, RetainedAttempt, RetainedMeasurements
from .rsi_live_fixed import (
    architecture_budget, architecture_directory, evaluate_architecture, judge_budget, verified_comparator,
)
from .rsi_live_graphs import LiveGraphTransport
from .rsi_rounds import baseline_runtime, implementation_diagnostics
from .study import read_round_plan, study_directory, study_status

if TYPE_CHECKING:
    from .study import Study


def _scope(owner: StudyPlan) -> tuple[LiveFixedPolicy, RetainedMeasurements]:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.retained_measurements
    return policy.live, policy.live.retained_measurements


def _review_budget(owner: StudyPlan) -> Budget:
    _, scope = _scope(owner)
    return Budget(attempts=scope.review_requests, usd=scope.review_requests * owner.route.reservation)


def verify_terms(owner: StudyPlan) -> None:
    spec = owner.spec
    policy = spec.rsi_study
    assert policy
    live, scope = _scope(owner)
    per_candidate = architecture_budget(owner) + _review_budget(owner)
    exact = Budget(attempts=per_candidate.attempts * len(scope.attempts), usd=per_candidate.usd * len(scope.attempts))
    duration = live.evaluation_seconds * (len(scope.attempts) + 1)
    duration += owner.route.timeout_seconds * scope.review_requests * len(scope.attempts)
    if (owner.reasoning_provider != 'deepseek' or spec.rolling_funding is None or policy.uses_frontier_coding
            or spec.rsi_runner != 'native' or spec.standalone_execution or spec.precommitment
            or spec.provider_limits != ProviderLimits(deepseek=exact.usd) or spec.budget != exact
            or spec.dispatch_window_seconds is None or spec.dispatch_window_seconds <= duration
            or policy.repository != scope.attempts[0].repository):
        raise ValueError('Retained measurement requires the exact DeepSeek-only rolling envelope and isolated inventory')


def verify_operation(owner: StudyPlan, kind: OperationKind, key: str, bound: Budget) -> None:
    live, scope = _scope(owner)
    policy = owner.spec.rsi_study
    assert policy
    if kind == 'reasoning' and bound == Budget(attempts=1, usd=owner.route.reservation):
        base = scope.destination_root
        if any(key == f'reason-{turn_path(base, index, review_start(False) + offset).name}'
               for index in range(len(scope.attempts)) for offset in range(scope.review_requests)):
            return
    if kind == 'rsi_graph' and bound == graph_budget(policy.graph_calls_per_case * owner.spec.desired_cases):
        if key in {f'rsi-graph-{attempt.candidate}' for attempt in scope.attempts}:
            return
    if kind == 'evaluation' and bound == judge_budget(live.judge_calls_per_architecture):
        # The comparator reserves and settles a native record, but its adopted
        # publication has no paid judge authority.
        if key in {value_digest([owner.digest, 'fixed-semantic', candidate])[:32]
                   for candidate in (policy.baseline, *(attempt.candidate for attempt in scope.attempts))}:
            return
    raise CapacityError('Retained measurement cannot reserve work outside the sealed comparison and reviewer inventory')


def run_measurements(study: 'Study', reason: CaseProvider) -> None:
    from .agent import _terminal
    from .authority import verify_study_inputs

    owner, root = study.plan, study.root
    if (study.directory / 'terminal.json').is_file():
        return
    verify_study_inputs(root, owner)
    policy = owner.spec.rsi_study
    assert policy and policy.fixed_snapshot
    fixed = verify_snapshot(root, policy.fixed_snapshot)
    transport = study.rsi_graphs
    assert isinstance(transport, LiveGraphTransport)
    baseline = evaluate_architecture(root, owner, fixed, baseline_runtime(policy), transport,
                                     check_dispatch=study.check_dispatch,
                                     should_stop_dispatch=study.should_stop_dispatch)
    verified_comparator(root, fixed.digest, baseline_runtime(policy))
    _, scope = _scope(owner)
    for index, attempt in enumerate(scope.attempts):
        _run_attempt(study, reason, transport, fixed, baseline, attempt, index)
    _terminal(study, 'retained_measurement_complete', 'Completed the owner-authorized retained measurement inventory.')


def _attempt_directory(base: Path, attempt: RetainedAttempt) -> Path:
    directory = base / 'retained-measurements' / attempt.job
    if directory.is_symlink() or directory.parent.is_symlink():
        raise JournalIntegrityError('Retained measurement custody cannot be relocated')
    return directory


def _pair(owner: StudyPlan, snapshot: Snapshot, attempt: RetainedAttempt, target: Admission) -> ProtectedPair:
    policy = owner.spec.rsi_study
    assert policy
    return ProtectedPair(snapshot=snapshot.digest, baseline=baseline_runtime(policy), treatment=target,
                         commitment=attempt.commitment)


def _run_attempt(study: 'Study', reason: CaseProvider, transport: LiveGraphTransport, snapshot: Snapshot,
                 baseline: dict, attempt: RetainedAttempt, index: int) -> None:
    from .rsi_retained_source import source_attempt

    owner, root = study.plan, study.root
    directory = _attempt_directory(study.directory, attempt)
    if (directory / 'result.json').is_file():
        _verify_attempt(root, owner, snapshot, baseline, attempt, index)
        return
    admission, target, original = source_attempt(owner, attempt)
    plan = read_round_plan(original)
    assert plan.hypothesis and plan.intervention
    comparison = _pair(owner, snapshot, attempt, target)
    measured = evaluate_architecture(root, owner, snapshot, target, transport,
        pair=comparison, round_id=attempt.job, comparator=baseline, treatment=plan.hypothesis.contrast,
        check_dispatch=study.check_dispatch, should_stop_dispatch=study.should_stop_dispatch)
    _verified_measurement(root, comparison, measured)
    put_record(directory / 'measurement.json', measured)
    diagnostics = _recovery_diagnostics(owner, attempt, admission)
    verdict = _review(root, study.directory, owner, original, admission, index, False,
                      lambda turn, packet, decode: role_turn(study, turn, reason, packet, Budget(), decode),
                      repository=attempt.repository, diagnostics=diagnostics)
    put_record(directory / 'review.json', verdict)
    put_record(directory / 'result.json', _result(root, snapshot, baseline, attempt, original, measured, verdict,
                                                   diagnostics=diagnostics))


def _verified_measurement(root: Path, pair: ProtectedPair, measured: dict) -> EvaluationResult:
    if measured['pair'] != pair.digest or read_protected_pair(root, measured['pair']) != pair:
        raise JournalIntegrityError('Measurement differs from the committed retained contrast')
    report = verify_evaluation(root, measured['run_id'])
    if report.snapshot != pair.snapshot:
        raise JournalIntegrityError('Retained measurement differs from the qualified roster')
    return report


def _recovery_diagnostics(owner: StudyPlan, attempt: RetainedAttempt,
                          admission: ImplementationAdmission) -> dict | None:
    if attempt.acceptance_recheck is None:
        return None
    from .rsi_retained_source import acceptance_recheck_path

    _, scope = _scope(owner)
    original = study_ledger(scope.source_root) / 'coordinator' / attempt.job / 'trusted-tests.json'
    return {'original': implementation_diagnostics(original, admission),
            'recheck': implementation_diagnostics(acceptance_recheck_path(scope, attempt), admission,
                                                  recheck_digest=attempt.acceptance_recheck)}


def _result(root: Path, fixed: Snapshot, baseline: dict, attempt: RetainedAttempt, original: Path,
            measured: dict, verdict: dict | None, *, diagnostics: dict | None = None) -> dict:
    result = round_result(root, read_round_plan(original), fixed.digest, baseline['run_id'], measured['run_id'])
    report = result['comparison']['right']
    complete = (report['state'] == report['graph_state'] == 'complete'
                and report['evidence_state'] in ('complete', 'complete_with_failures') and not report['execution_stop']
                and result['comparison']['classification'] == 'complete_architectures')
    faithful = complete and verdict is not None and verdict['verdict'] == 'faithful'
    classification = 'incomplete' if not complete else 'faithful_development_test' if faithful else 'exploratory'
    return {'job': attempt.job, 'round': attempt.round_id, 'implementation_attempt': attempt.attempt,
            'candidate': attempt.candidate, 'parent': attempt.parent, 'comparator': attempt.comparator,
            'original_commitment': attempt.commitment, 'original_disposition': 'untested',
            'measurement_classification': classification, 'fidelity_review': verdict,
            'recovered_hypothesis_disposition': result['hypothesis_disposition'] if faithful else 'untested',
            'promotion_eligibility': 'not_authorized', 'comparison': result['comparison'],
            **({'implementation_diagnostics': diagnostics} if diagnostics is not None else {})}


def _verify_attempt(root: Path, owner: StudyPlan, snapshot: Snapshot, baseline: dict,
                    attempt: RetainedAttempt, index: int) -> dict:
    from .rsi_retained_source import source_attempt

    base = study_directory(root)
    directory = _attempt_directory(base, attempt)
    admission, target, original = source_attempt(owner, attempt)
    measured = read_record(directory / 'measurement.json')
    _verified_measurement(root, _pair(owner, snapshot, attempt, target), measured)
    if read_record(architecture_directory(root, target) / 'run.json') != measured:
        raise JournalIntegrityError('Recovered comparison differs from the canonical operation')
    diagnostics = _recovery_diagnostics(owner, attempt, admission)
    review = _review(root, base, owner, original, admission, index, False, repository=attempt.repository,
                     diagnostics=diagnostics)
    result = _result(root, snapshot, baseline, attempt, original, measured, review, diagnostics=diagnostics)
    if read_record(directory / 'review.json') != review or read_record(directory / 'result.json') != result:
        raise JournalIntegrityError('Recovered measurement or independent review differs from replay')
    return result


def _verify_pending_measurement(root: Path, owner: StudyPlan, fixed: Snapshot,
                                baseline: dict, attempt: RetainedAttempt) -> dict:
    from .rsi_retained_source import source_attempt

    admission, runtime, original = source_attempt(owner, attempt)
    directory = _attempt_directory(study_directory(root), attempt)
    measured = read_record(directory / 'measurement.json')
    if read_record(architecture_directory(root, runtime) / 'run.json') != measured:
        raise JournalIntegrityError('Recovered measurement differs from its canonical operation')
    _verified_measurement(root, _pair(owner, fixed, attempt, runtime), measured)
    return _result(root, fixed, baseline, attempt, original, measured, None,
                   diagnostics=_recovery_diagnostics(owner, attempt, admission))


def verify_measurements(root: Path, owner: StudyPlan) -> dict:
    from .rsi_retained_source import verify_scope

    _, scope = _scope(owner)
    policy = owner.spec.rsi_study
    assert policy and policy.fixed_snapshot
    if root != scope.destination_root:
        raise JournalIntegrityError('Recovered measurements cannot be replayed from a different custody')
    snapshot = verify_snapshot(root, policy.fixed_snapshot)
    verify_scope(owner, snapshot)
    base = study_directory(root)
    status = study_status(root)
    verify_capacity(root, owner, terminal=bool(status['terminal']))
    if any(any((base / path).glob('*')) for path in ('rounds', 'promotions')):
        raise JournalIntegrityError('Retained measurement contains unauthorized scientific or promotion state')
    if not {directory.name for directory in (base / 'retained-measurements').glob('*')} <= {
            attempt.job for attempt in scope.attempts}:
        raise JournalIntegrityError('Recovered results contain an unknown implementation attempt')
    runtime = baseline_runtime(policy)
    baseline_path = architecture_directory(root, runtime) / 'result.json'
    baseline = None
    results = []
    if baseline_path.is_file():
        verified_comparator(root, snapshot.digest, runtime)
        baseline = read_record(baseline_path.parent / 'run.json')
        for index, attempt in enumerate(scope.attempts):
            directory = _attempt_directory(base, attempt)
            if (directory / 'result.json').is_file():
                results.append(_verify_attempt(root, owner, snapshot, baseline, attempt, index))
            elif (directory / 'measurement.json').is_file():
                results.append(_verify_pending_measurement(root, owner, snapshot, baseline, attempt))
    if status['terminal'] and status['terminal']['reason'] == 'retained_measurement_complete':
        if len(results) != len(scope.attempts) or any(result['fidelity_review'] is None for result in results):
            raise JournalIntegrityError('Completed retained inventory must cover every authorized attempt and review')
    return {'status': status, 'source_grant': scope.source_grant, 'source_baseline': scope.source_baseline,
            'snapshot': snapshot.digest, 'measurements': results}
