"""Canonical fixed-benchmark observations from one authorized runtime per architecture."""

from collections.abc import Callable
from datetime import datetime, timezone
from math import ceil
from pathlib import Path

from pydantic import TypeAdapter

from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v5.comparison import (
    ComparisonPlan, ConfigurationChange, operational_changes, freeze_comparison,
)
from private_client_graph.research.benchmark_v5.contracts import Key
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationPlan, EvaluationRequest, EvaluationResult, continue_evaluation, preflight_evaluation,
    replay_bound_evaluation, submit_evaluation, verify_evaluation, verify_native_binding,
)
from private_client_graph.research.benchmark_v5.protected_rsi import (
    ProtectedPair, precommit_rsi_pair, read_rsi_publication, runtime_digest,
)
from private_client_graph.research.benchmark_v5.snapshot import Snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.evidence_stage import JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT, JUDGE_PRICING, _maximum
from private_client_graph.research.live_accounting import read_run_authorization
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.execution import Admission

from .authority import Budget, StudyPlan, graph_budget, reserve_capacity, settle_capacity, study_ledger
from .rsi_live_graphs import LiveGraphTransport, publish_live_arm


class BaselineEvaluationError(ValueError):
    """The completed baseline operation did not produce a usable Evaluation."""


def judge_budget(calls: int) -> Budget:
    return Budget(attempts=calls, usd=calls * _maximum(JUDGE_PRICING, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT))


def architecture_budget(owner: StudyPlan) -> Budget:
    policy = owner.spec.rsi_study
    assert policy is not None and policy.live is not None
    return graph_budget(owner.spec.desired_cases * policy.graph_calls_per_case) + judge_budget(
        policy.live.judge_calls_per_architecture)


def treatment_window(owner: StudyPlan) -> int:
    from private_client_graph.rsi.test_authority import verification_seconds

    from .rsi_acceptance import live_acceptance

    policy = owner.spec.rsi_study
    assert policy and policy.live
    return policy.implementation_seconds + 2 * policy.live.evaluation_seconds + verification_seconds(live_acceptance(policy))


def completion_window(source: Path, owner: StudyPlan) -> dict[str, int]:
    """Conservatively reserve observed custody work plus all serial phase ceilings."""
    from .rsi_baseline_recovery import settled_source_clock

    directory = study_ledger(source) / 'coordinator'
    authorized = datetime.fromisoformat(read_record(directory / 'grant.json')['authorized_at'])
    authorization = read_record(directory / 'reason-authority.json')['authorization']
    attempts = source / 'external-invocations' / authorization / 'attempts'
    first = read_record(attempts / 'reason-000000.started.json')
    preparation = ceil((datetime.fromisoformat(first['created_at']) - authorized).total_seconds())
    closing, _ = settled_source_clock(source, team_proposal=True)
    terminal = datetime.fromtimestamp((directory / 'terminal.json').stat().st_mtime, tz=timezone.utc)
    decision_replay = max(0, ceil((terminal - authorized).total_seconds()) - closing)
    if preparation <= 0 or preparation >= closing:
        raise JournalIntegrityError('Confirmed execution needs a retained baseline preparation interval')
    phases = treatment_window(owner)
    return {'baseline_preparation_seconds': preparation, 'decision_and_commit_replay_seconds': decision_replay,
            'treatment_and_independent_tests_seconds': phases,
            'minimum_seconds': preparation + decision_replay + phases + 2}


def architecture_directory(root: Path, runtime: Admission) -> Path:
    directory = study_ledger(root) / 'coordinator' / 'fixed-evaluations' / runtime.candidate
    if directory.parent.is_symlink() or directory.is_symlink():
        raise JournalIntegrityError('Fixed Evaluation requires trusted architecture custody')
    return directory


def verified_comparator(root: Path, snapshot: str, runtime: Admission) -> dict:
    from .authority import open_grant
    from .rsi_open_cycle import inherited_comparator

    directory = architecture_directory(root, runtime)
    if not (directory / 'result.json').exists() and (directory.parent.parent / 'open-cycle-source.json').is_file():
        carried = inherited_comparator(root, open_grant(root)[0], runtime.candidate)
        if carried:
            if carried['runtime'] != runtime.model_dump(mode='json') or carried['result']['snapshot'] != snapshot:
                raise ValueError('The inherited comparator differs from the frozen runtime and snapshot')
            return carried['result']
    if not (directory / 'result.json').exists():
        raise ValueError('Select the incumbent or an admitted parent with a settled fixed Evaluation')
    record = read_record(directory / 'run.json')
    identity = TypeAdapter(Key).validate_python(record['run_id'])
    try:
        bundle = Bundle.open(root / identity)
        binding, fixed, _ = verify_native_binding(bundle)
        read_run_authorization(bundle, 'v5-authorized')
        publication = read_rsi_publication(root, record['publication'])
        report = replay_bound_evaluation(bundle, fixed).model_dump(mode='json')
    except (ValueError, OSError) as error:
        raise JournalIntegrityError('Fixed comparator could not be replayed from its sealed Evaluation') from error
    if (report != read_record(directory / 'result.json') or report != read_record(bundle.path / 'v5-report.json')
            or publication.admission != runtime_digest(runtime) or fixed.digest != snapshot
            or publication.snapshot != snapshot or binding.request.protected_rsi_graph != record['publication']):
        raise JournalIntegrityError('Fixed comparator differs from its admitted runtime, roster or canonical replay')
    return report


def evaluate_architecture(root: Path, owner: StudyPlan, snapshot: Snapshot, runtime: Admission,
                          transport: LiveGraphTransport, *, pair: ProtectedPair | None = None,
                          round_id: str | None = None, comparator: dict | None = None,
                          treatment: str | None = None, check_dispatch: Callable[[], None],
                          should_stop_dispatch: Callable[[], bool]) -> dict:
    policy = owner.spec.rsi_study
    assert policy is not None and policy.live is not None
    directory = architecture_directory(root, runtime)
    run_path = directory / 'run.json'
    retained = directory / 'result.json'
    if retained.exists():
        record = read_record(run_path)
        result = verify_evaluation(root, record['run_id'])
        if result.model_dump(mode='json') != read_record(retained):
            raise JournalIntegrityError('Cached fixed Evaluation differs from canonical replay')
        return record

    if pair is None and runtime.candidate != policy.baseline:
        raise ValueError('Only the sealed baseline can execute without a committed comparison')
    pair_digest = precommit_rsi_pair(root, pair) if pair else None
    retained_measurements = policy.live.retained_measurements
    replay_only = pair is None and (retained_measurements is not None or policy.live.confirmed_execution is not None
                                   or bool(policy.live.campaign and policy.live.campaign.continuation))
    allowance = judge_budget(policy.live.judge_calls_per_architecture)
    interpretation = owner.interpretation
    if pair is not None and policy.live.evaluates_before_review:
        from .rsi_campaign_budget import reasoning_budget

        assert policy.live.campaign
        interpretation += reasoning_budget(owner, policy.live.campaign.review_requests)
    if pair is not None and retained_measurements:
        count = retained_measurements.review_requests
        interpretation += Budget(attempts=count, usd=count * owner.route.reservation)
    publication = publish_live_arm(root, owner, pair, snapshot, runtime, transport,
        round_id=round_id, seconds=policy.live.evaluation_seconds, protected=allowance + interpretation,
        protected_providers=owner.provider_capacity(deepseek=allowance, reasoning=interpretation),
        check_dispatch=check_dispatch)
    operation = value_digest([owner.digest, 'fixed-semantic', runtime.candidate])[:32]
    donors = _settled_donors(directory) if pair is not None else ()
    request_path = directory / 'evaluation-request.json'
    if request_path.exists():
        donors = EvaluationRequest.model_validate(read_record(request_path)).reuse_from
    request = EvaluationRequest(snapshot=snapshot.digest, execution_mode='live',
        max_usd=allowance.usd, task_cap=owner.spec.attempts, seconds=policy.live.evaluation_seconds,
        judge_calls=allowance.attempts, protected_rsi_graph=publication, rsi_pair=pair_digest, reuse_from=donors)
    put_record(request_path, request.model_dump(mode='json'))
    plan = preflight_evaluation(root, request)
    comparison = None
    if pair is not None:
        if comparator is None or treatment is None:
            raise ValueError('The live treatment requires an evaluated comparator and intervention')
        from .rsi_open_cycle import inherited_run

        carried = inherited_run(root, comparator['run_id'])
        binding = carried['binding'] if carried else read_record(root / comparator['run_id'] / 'v5-binding.json')
        left = EvaluationPlan.model_validate(binding)
        comparison = freeze_comparison(root, ComparisonPlan(
            incumbent=comparator['run_id'], candidate=plan, intended_treatment=treatment,
            comparison_kind='complete_architectures',
            permitted_differences=(ConfigurationChange(
                path='protected_rsi_graph', before=comparator['publication'], after=publication),),
            operational_differences=tuple(operational_changes(left, plan))))
    authority = reserve_capacity(root, operation, plan.digest,
        Budget(attempts=plan.run.max_calls, usd=plan.maximum_usd), kind='evaluation', protected=interpretation,
        protected_providers=owner.provider_capacity(reasoning=interpretation))
    identity = submit_evaluation(root, plan, request_key=operation, comparison=comparison, authority=authority)
    record = {'run_id': identity, 'operation': operation, 'plan_digest': plan.digest,
              'usd_ceiling': str(request.max_usd), 'publication': publication, 'pair': pair_digest,
              'comparison': comparison}
    put_record(run_path, record)
    check_dispatch()
    result = continue_evaluation(root, identity, api_key='' if replay_only else transport.api_key,
                                 parent_should_stop=should_stop_dispatch,
                                 judge_client=None if replay_only else transport.client)
    check_dispatch()
    settle_architecture(root, directory, record, result)
    return record


def _settled_donors(directory: Path) -> tuple[str, ...]:
    reports = (read_record(path) for path in sorted(directory.parent.glob('*/result.json'))
               if path.parent != directory)
    return tuple(report['run_id'] for report in reports if report['state'] == 'complete'
                 and report['evidence_state'] in ('complete', 'complete_with_failures'))


def settle_architecture(root: Path, directory: Path, record: dict, result: EvaluationResult) -> None:
    if result.state == 'complete' and result.evidence_state == 'pending' and not result.execution_stop:
        raise ValueError('Fixed Evaluation has no settled semantic assessment')
    settle_capacity(root, record['operation'], judge_budget(result.operations['attempts']))
    put_record(directory / 'result.json', result.model_dump(mode='json'))
