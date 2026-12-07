"""Owner-only untouched Evaluation for either RSI development mode."""

import json
from pathlib import Path

from pydantic import Field

from private_client_graph.research.benchmark_v5.comparison import (
    ComparisonPlan, ConfigurationChange, compare_runs, freeze_comparison,
)
from private_client_graph.research.benchmark_v5.contracts import Contract, Text
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation,
)
from private_client_graph.research.benchmark_v5.protected_rsi import ProtectedPair, precommit_rsi_pair
from private_client_graph.research.benchmark_v5.snapshot import load_cases, verify_snapshot
from private_client_graph.research.benchmark_v5.storage import LiveAuthority, locked, private_root, put_record, read_record
from private_client_graph.research.evidence_stage import JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT, JUDGE_PRICING, _maximum
from private_client_graph.research.live_accounting import initialize_task, read_task, task_state
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence.assessment import Judge
from private_client_graph.rsi.contracts import Digest

from .authority import ProviderLimits, open_grant
from .rsi_development_exposure import is_open_development
from .rsi_rounds import GraphTransport, admitted_runtime, baseline_runtime, publish_arm
from .study import study_directory, verify_study


class FinalPolicy(Contract):
    snapshot: Digest
    rationale: Text
    minimum_graph_delta: float = Field(ge=-1, le=1)
    minimum_evidence_delta: float = Field(ge=-1, le=1)
    task_attempts: int = Field(gt=0)
    judge_calls_per_arm: int = Field(gt=0)
    seconds_per_arm: int = Field(gt=0)
    provider_limits: ProviderLimits


def preview_final(study_root: Path, root: Path, policy: FinalPolicy, *, owner_reference: str) -> dict:
    root = private_root(root)
    _require_separate_custody(study_root.resolve(), root)
    owner, _ = open_grant(study_root)
    study = owner.spec.rsi_study
    if study is None:
        raise ValueError('Final RSI Evaluation requires a study grant')
    verified = verify_study(study_root)
    status = verified['status']
    if status['terminal'] is None or status['terminal']['reason'] == 'integrity_stop':
        raise ValueError('Close and reconcile development before selecting the final seal')
    if not verified['promotions']:
        return {'outcome': 'no_eligible_finalist', 'study': owner.digest, 'policy': policy.model_dump(mode='json')}
    snapshot = _unexposed_snapshot(root, policy, owner_reference)
    _verify_development_exposure(study_root, root, snapshot, verified, study.fixed_snapshot)
    baseline = baseline_runtime(study)
    finalist = admitted_runtime(study_root, study_directory(study_root), owner, status['rsi']['incumbent'])
    prior = task_state(Path(read_task(root)['ledger']))['used'] if (root / 'live-task.json').exists() else 0
    consumed_judgments = _retained_final_judgments(root)
    if prior - consumed_judgments + 2 * policy.judge_calls_per_arm > policy.task_attempts:
        raise ValueError('The final task cannot protect two semantic assessments')
    maximum = policy.judge_calls_per_arm * _maximum(JUDGE_PRICING, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT)
    if 2 * maximum > policy.provider_limits.deepseek:
        raise ValueError('Independent DeepSeek authority cannot cover both semantic assessments')
    plan = {'study': owner.digest, 'policy': policy.model_dump(mode='json'), 'baseline': baseline.model_dump(mode='json'),
            'finalist': finalist.model_dump(mode='json'), 'max_usd_per_arm': str(maximum)}
    return plan | {'digest': value_digest(plan)}


def _require_separate_custody(study_root: Path, root: Path) -> None:
    if root.is_relative_to(study_root) or study_root.is_relative_to(root):
        raise ValueError('Final Evaluation requires a separate owner custody root')
    if (root / 'live-task.json').exists() and read_task(root)['ledger'] == read_task(study_root)['ledger']:
        raise ValueError('Final Evaluation cannot debit the development task ledger')


def _unexposed_snapshot(root: Path, policy: FinalPolicy, owner_reference: str):
    if not owner_reference or (root / 'v5-releases' / f'{policy.snapshot}.json').exists():
        raise ValueError('Final Evaluation requires an unreleased, independently controlled snapshot')
    snapshot = verify_snapshot(root, policy.snapshot, owner_reference=owner_reference)
    if snapshot.selection.purpose != 'untouched':
        raise ValueError('Final Evaluation requires an unreleased, independently controlled snapshot')
    return snapshot


def _verify_development_exposure(study_root, root, snapshot, verified, fixed_snapshot):
    development_ids = {row['case_id'] for result in verified['rounds'].values()
                       for row in result['commissioning']['cases']}
    snapshots = {result['snapshot'] for result in verified['rounds'].values() if 'snapshot' in result}
    if fixed_snapshot:
        snapshots.add(fixed_snapshot)
    documents = set()
    for digest in snapshots:
        admitted = load_cases(study_root, verify_snapshot(study_root, digest))
        development_ids.update(case.case_id for case in admitted)
        documents.update(source.text for case in admitted for source in case.reference.sources)
    for case in load_cases(root, snapshot):
        if case.case_id in development_ids or any(
                source.text in documents or is_open_development(case.case_id, source.text)
                for source in case.reference.sources):
            raise ValueError('Final Evaluation includes a previously used development Case or Source')


def run_final_fixture(study_root: Path, root: Path, policy: FinalPolicy, *, owner_reference: str,
                      approved_digest: str, graphs: GraphTransport, judge: Judge) -> dict:
    root = private_root(root)
    _require_separate_custody(study_root.resolve(), root)
    owner, _ = open_grant(study_root)
    study = owner.spec.rsi_study
    if study is None or not study.fixture:
        raise ValueError('Final RSI currently requires provider-free execution')
    plan = preview_final(study_root, root, policy, owner_reference=owner_reference)
    if 'digest' not in plan:
        return plan
    if plan['digest'] != approved_digest:
        raise ValueError('Final authority must approve the exact Evaluation plan')
    with locked(root / '.rsi-final.lock'):
        put_record(root / 'rsi-final-grant.json', {'plan': plan, 'owner_reference': owner_reference})
        if not (root / 'live-task.json').exists():
            initialize_task(root, 'Independent RSI final Evaluation fixture')
        snapshot = _unexposed_snapshot(root, policy, owner_reference)
        baseline = baseline_runtime(study)
        finalist = admitted_runtime(study_root, study_directory(study_root), owner, plan['finalist']['candidate'])
        pair = ProtectedPair(snapshot=snapshot.digest, baseline=baseline, treatment=finalist, commitment=approved_digest)
        precommit_rsi_pair(root, pair, owner_reference=owner_reference)
        runs = _run_final_pair(root, snapshot, policy, study, graphs, judge, pair, plan, owner_reference)
        comparison = json.loads(json.dumps(compare_runs(root, *runs, owner_reference=owner_reference)))
        value = {'outcome': _generalization(policy, comparison), 'plan': approved_digest, 'comparison': comparison}
        put_record(root / 'rsi-final-result.json', value)
        return value


def _retained_final_judgments(root: Path) -> int:
    if not (root / 'rsi-final-grant.json').exists():
        return 0
    ledger = Path(read_task(root)['ledger'])
    authorities = {f"{value_digest(['pcg-v5-run', f'final-rsi-{label}'])[:32]}-v5-authorized"
                   for label in ('baseline', 'finalist')}
    return sum(read_record(path).get('authorization') in authorities
               for path in (ledger / 'reservations').glob('*.json'))


def _run_final_pair(root, snapshot, policy, study, graphs, judge, pair, plan, owner_reference):
    runs = []
    preceding_graph = None
    for label, runtime in (('baseline', pair.baseline), ('finalist', pair.treatment)):
        publication = publish_arm(root, root / 'rsi-final-observations' / label, pair, snapshot, runtime, study, graphs,
                                  seconds=policy.seconds_per_arm, owner_reference=owner_reference)
        task_cap = policy.task_attempts
        request = EvaluationRequest(snapshot=snapshot.digest, execution_mode='live',
            max_usd=plan['max_usd_per_arm'], task_cap=task_cap, judge_calls=policy.judge_calls_per_arm,
            seconds=policy.seconds_per_arm, protected_rsi_graph=publication)
        arm = preflight_evaluation(root, request, owner_reference=owner_reference)
        comparison = None
        if preceding_graph is not None:
            comparison = freeze_comparison(root, ComparisonPlan(
                incumbent=runs[0], candidate=arm, intended_treatment=policy.rationale,
                comparison_kind='complete_architectures',
                permitted_differences=(ConfigurationChange(path='protected_rsi_graph',
                    before=preceding_graph, after=publication),)), owner_reference=owner_reference)
        authority = LiveAuthority(plan_digest=arm.digest, task_cap=task_cap, approval_reference=owner_reference)
        identity = submit_evaluation(root, arm, request_key=f'final-rsi-{label}', authority=authority,
                                     comparison=comparison, owner_reference=owner_reference)
        continue_evaluation(root, identity, judge=judge, owner_reference=owner_reference)
        runs.append(identity)
        preceding_graph = publication
    return runs


def _generalization(policy: FinalPolicy, comparison: dict) -> str:
    graph = comparison['deltas'].get('graph_f1')
    evidence = comparison.get('evidence', {}).get('paired_bounds', {}).get('evidence_adjusted_f1', {})
    lower, upper = evidence.get('lower'), evidence.get('upper')
    if comparison['classification'] != 'complete_architectures' or graph is None or lower is None or upper is None:
        return 'inconclusive'
    if graph < policy.minimum_graph_delta or upper < policy.minimum_evidence_delta:
        return 'criteria_not_met'
    return 'criteria_met' if lower >= policy.minimum_evidence_delta else 'inconclusive'
