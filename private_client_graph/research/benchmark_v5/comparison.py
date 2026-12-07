"""Provider-free, precommitted comparisons of native v5 Runs."""
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, TypeAdapter

from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence.assessment import open_plan, verify_judgment_donor
from private_client_graph.research.semantic_evidence.comparison import compare_reports

from .contracts import Contract, Key, Text
from .evidence import assessment_directory
from .evaluation import EvaluationPlan, EvaluationResult, _open_verified, verify_evaluation
from .protected_rsi import GraphPublication, protected_pair, read_protected_pair, read_rsi_publication, runtime_digest
from .storage import locked, private_root, put_record, read_record


ConfigurationPath = Literal['design', 'upstream_run', 'protected_rsi_graph', 'settings.model',
                            'settings.temperature', 'settings.timeout_seconds']


class ConfigurationChange(Contract):
    path: ConfigurationPath
    before: str | float | None
    after: str | float | None


OperationalPath = Literal['judge_calls', 'reuse_from', 'seconds', 'max_usd', 'task_cap', 'stop_on_unavailable']


class OperationalChange(Contract):
    path: OperationalPath
    before: int | str | tuple[str, ...]
    after: int | str | tuple[str, ...]


class ComparisonPlan(Contract):
    incumbent: Key
    candidate: EvaluationPlan
    intended_treatment: Text
    comparison_kind: Literal['controlled_intervention', 'complete_architectures']
    permitted_differences: tuple[ConfigurationChange, ...] = Field(min_length=1)
    operational_differences: tuple[OperationalChange, ...] = Field(default=(), exclude_if=lambda value: not value)

    evidence_pairing: Literal['exact-parent-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def digest(self):
        return value_digest(self.model_dump(mode='json'))


def freeze_comparison(root: Path, plan: ComparisonPlan, *, owner_reference: str | None = None) -> str:
    root = private_root(root)
    _verify_controls(root, plan, owner_reference=owner_reference)
    with locked(root / '.v5-comparison.lock'):
        put_record(root / 'v5-comparisons' / f'{plan.digest}.json', plan.model_dump(mode='json'))
    return plan.digest


def verify_comparison_candidate(root: Path, identity: str, candidate: EvaluationPlan, *,
                                owner_reference: str | None = None) -> ComparisonPlan:
    path = private_root(root) / 'v5-comparisons' / f'{TypeAdapter(Key).validate_python(identity)}.json'
    plan = ComparisonPlan.model_validate(read_record(path))
    if plan.digest != identity or candidate != plan.candidate:
        raise ValueError('Run does not match the precommitted comparison')
    _verify_controls(root, plan, owner_reference=owner_reference)
    return plan


def compare_runs(root: Path, incumbent: str, candidate: str, *, owner_reference: str | None = None) -> dict:
    if incumbent == candidate:
        raise ValueError('Select distinct native Runs')
    from private_client_graph.research.coordinator.rsi_open_cycle import inherited_run

    carried = inherited_run(root, incumbent)
    first = (EvaluationResult.model_validate(carried['result']) if carried else
             verify_evaluation(root, incumbent, owner_reference=owner_reference))
    second = verify_evaluation(root, candidate, owner_reference=owner_reference)
    result: dict[str, Any] = {'left': first.model_dump(mode='json'), 'right': second.model_dump(mode='json'),
              'classification': 'incompatible', 'evidence_classification': 'withheld',
              'deltas': {}, 'withheld': [], 'matched_cases': 0,
              'cost_deltas_usd': _cost_deltas(first.operations, second.operations)}
    if first.snapshot != second.snapshot:
        result['withheld'].append('Benchmark snapshots differ')
        return result
    result['classification'] = 'descriptive'
    result['matched_cases'] = len(first.cases)
    baseline = EvaluationPlan.model_validate(carried['binding']) if carried else _binding(root, incumbent)
    treatment = _binding(root, candidate)
    if bool(baseline.run.protected_rsi_graph) != bool(treatment.run.protected_rsi_graph):
        result['cost_deltas_usd'] = {}
    result['intervention'] = [change.model_dump() for change in _configuration_changes(baseline, treatment)]
    controls = operational_changes(baseline, treatment)
    result['operational_differences'] = [change.model_dump(mode='json') for change in controls]
    result['execution_allowances'] = {
        'incumbent': _allowances(baseline),
        'candidate': _allowances(treatment),
    }
    binding = read_record(private_root(root) / candidate / 'v5-comparison.json')['comparison']
    exact_parent_evidence = False
    if binding:
        plan = verify_comparison_candidate(root, binding, treatment,
                                           owner_reference=owner_reference)
        if plan.incumbent == incumbent:
            result['classification'] = plan.comparison_kind
            exact_parent_evidence = plan.evidence_pairing == 'exact-parent-v1'
            if exact_parent_evidence:
                result['evidence_pairing'] = plan.evidence_pairing
        else:
            result['withheld'].append('Incumbent differs from the precommitted comparison')
    if first.graph_state != 'complete' or second.graph_state != 'complete':
        result['withheld'].append('At least one graph stage is unfinished')
        return result
    result['deltas']['graph_f1'] = second.graph_f1 - first.graph_f1
    if first.state != 'complete' or second.state != 'complete':
        result['withheld'].append('Semantic Evidence assessment was stopped or cancelled')
        return result
    if 'pending' in (first.evidence_state, second.evidence_state):
        result['withheld'].append('Semantic Evidence assessment is pending')
        return result
    if (baseline.run.execution_mode != treatment.run.execution_mode
            or first.assessment['evaluator']['observation_origin'] != second.assessment['evaluator']['observation_origin']):
        result['withheld'].append('Semantic Evidence requires the same observation origin')
        return result
    evidence = compare_reports(first.assessment, second.assessment)
    bounds = evidence.get('paired_bounds')
    result['evidence'] = evidence
    if not evidence['comparable'] or bounds is None:
        result['withheld'].append('Semantic Evidence requires compatible settled assessments')
        return result
    if exact_parent_evidence and not _verified_exact_parent_evidence(root, first, second, baseline, treatment):
        result['withheld'].append('Exact-parent Evidence requires complete, identical assessment requests and verified coverage')
        return result
    fixed_live_pair = (treatment.request.rsi_pair is not None
                       and result['classification'] == 'complete_architectures')
    # The fixed study reuses only native hash-matched judgments in its own grant.
    unequal = {'judge_calls', 'seconds'} if fixed_live_pair or exact_parent_evidence else {'judge_calls', 'reuse_from', 'seconds'}
    if any(change.path in unequal for change in controls):
        result['evidence_classification'] = 'descriptive_unequal_assessment'
        result['withheld'].append('Formal Evidence deltas require equal assessment allowances, donor commitments and time limits')
        return result
    result['evidence_classification'] = result['classification']
    for metric, bound in bounds.items():
        if bound['determinate'] and bound['lower'] is not None:
            result['deltas'][metric] = bound['lower']
    return result


def _verified_exact_parent_evidence(root: Path, first: EvaluationResult, second: EvaluationResult,
                                    baseline: EvaluationPlan, treatment: EvaluationPlan) -> bool:
    """Verify a matched assessment on the exact parent and child, including native receipts."""
    if (first.evidence_state != 'complete' or second.evidence_state != 'complete'
            or second.operations['upstream_run_id'] != first.run_id
            or baseline.request.judge_calls != treatment.request.judge_calls
            or baseline.request.seconds != treatment.request.seconds
            or any(case['outcome'] != 'scored' or not case['proofs'] for arm in (first, second) for case in arm.cases)
            or not first.assessment['plan_sha256'] or not second.assessment['plan_sha256']):
        return False
    parent_directory = assessment_directory(root.resolve(), first.run_id)
    child_directory = assessment_directory(root.resolve(), second.run_id)
    parent, digest, _ = open_plan(parent_directory)
    child, _, _ = open_plan(child_directory)
    if (parent.task_id != child.task_id or parent.ledger_root != child.ledger_root
            or parent.request_sha256 != child.request_sha256
            or any(getattr(parent, field) != getattr(child, field) for field in (
                'version', 'system_prompt', 'settings', 'base_url', 'max_input_tokens', 'max_output_tokens',
                'reliability_policy', 'dependencies', 'pricing', 'workbench_call_ceiling'))
            or parent.reused or parent.carried_failures or child.carried_failures):
        return False
    if not treatment.request.reuse_from:
        return not (child.reused or child.donor_directories)
    if (treatment.donor_commitments != {first.run_id: digest}
            or child.donor_directories not in ((), (str(parent_directory),))
            or child.reused.keys() != parent.request_sha256.keys()
            or any(receipt.origin_run != first.run_id or receipt.origin_plan_sha256 != digest
                   for receipt in child.reused.values())):
        return False
    verify_judgment_donor(child, parent_directory)
    return True


def _binding(root, identity):
    return EvaluationPlan.model_validate(read_record(
        private_root(root) / TypeAdapter(Key).validate_python(identity) / 'v5-binding.json'))


def _verify_controls(root, plan, *, owner_reference=None):
    from .snapshot import inspect_snapshot
    from private_client_graph.research.coordinator.rsi_open_cycle import inherited_run

    inspect_snapshot(root, plan.candidate.request.snapshot, owner_reference=owner_reference)
    carried = inherited_run(root, plan.incumbent)
    if carried is None:
        _, incumbent, _ = _open_verified(root, plan.incumbent, owner_reference=owner_reference)
    else:
        incumbent = EvaluationPlan.model_validate(carried['binding'])
    candidate = plan.candidate
    if incumbent.run.protected_rsi_graph is not None or candidate.run.protected_rsi_graph is not None:
        _verify_protected_pair(root, incumbent, candidate, carried)
        if plan.comparison_kind != 'complete_architectures':
            raise ValueError('Protected RSI pairs compare complete sealed architectures')
    if (incumbent.request.snapshot != candidate.request.snapshot
            or incumbent.run.execution_mode != candidate.run.execution_mode):
        raise ValueError('Matched Runs require the exact snapshot and observation origin')
    if plan.evidence_pairing == 'exact-parent-v1':
        before = incumbent.request
        after = candidate.request
        if (plan.comparison_kind != 'controlled_intervention'
                or incumbent.run.protected_rsi_graph is not None or candidate.run.protected_rsi_graph is not None
                or (before.design, before.design_version) != ('parallel-discovery', 1)
                or (after.design, after.design_version) != ('parallel-discovery-reflector', 2)
                or before.upstream_run_id is not None or after.upstream_run_id != plan.incumbent
                or before.reuse_from or after.reuse_from not in ((), (plan.incumbent,))):
            raise ValueError('Exact-parent Evidence pairing requires the native Discovery parent and Reflector child')
    actual = _configuration_changes(incumbent, candidate)
    declared = plan.permitted_differences
    if not actual or sorted(actual, key=lambda change: change.path) != sorted(declared, key=lambda change: change.path):
        raise ValueError('Actual configuration differences must exactly match the predeclared treatment')
    operational = operational_changes(incumbent, candidate)
    if operational != sorted(plan.operational_differences, key=lambda change: change.path):
        raise ValueError('Actual operational differences must exactly match the comparison commitment')
    if plan.comparison_kind == 'controlled_intervention':
        before_parent, after_parent = incumbent.request.upstream_run_id, candidate.request.upstream_run_id
        parent_is_incumbent = before_parent is None and after_parent == plan.incumbent
        shared_parent = before_parent is not None and before_parent == after_parent
        treatment = [change for change in actual if not (parent_is_incumbent and change.path == 'upstream_run')]
        if len(treatment) != 1 or treatment[0].path == 'upstream_run':
            raise ValueError('Controlled interventions require one controlled configuration change')
        if any(change.path == 'seconds' for change in operational):
            raise ValueError('Controlled interventions require the same execution time limit')
        before, after = incumbent.run.agent_design, candidate.run.agent_design
        if (treatment[0].path == 'design' and (before is None or after is None or before.stages != after.stages)
                and not (parent_is_incumbent or shared_parent)):
            raise ValueError('Design changes across execution stages require a common parent or complete architecture comparison')


def _verify_protected_pair(root: Path, incumbent: EvaluationPlan, candidate: EvaluationPlan,
                           carried: dict | None) -> None:
    before, after = incumbent.run.protected_rsi_graph, candidate.run.protected_rsi_graph
    if before is None or after is None:
        raise ValueError('Precommitted comparisons require registered native Agent Designs or both protected arms')
    baseline = GraphPublication.model_validate(carried['publication']) if carried else read_rsi_publication(root, before)
    if baseline.digest != before or (carried and baseline.live is None):
        raise ValueError('The inherited publication differs from the sealed comparator')
    treatment = read_rsi_publication(root, after)
    if baseline.live is None or treatment.live is None:
        pair = protected_pair(root, baseline)
        valid_pair = (baseline.live is None and treatment.live is None
                      and pair is not None and pair == protected_pair(root, treatment))
    else:
        identity = candidate.request.rsi_pair
        if identity is None:
            raise ValueError('Live protected comparison requires the precommitted runtime pair')
        pair = read_protected_pair(root, identity)
        grants_match = baseline.live.grant == treatment.live.grant
        if carried:
            from private_client_graph.research.coordinator.authority import open_grant
            from private_client_graph.research.coordinator.rsi_open_cycle import inherited_comparator_grant

            owner, _ = open_grant(root)
            grants_match = owner.digest == treatment.live.grant and inherited_comparator_grant(
                root, owner, pair.baseline.candidate, carried, baseline.live.grant)
        valid_pair = (pair.digest == identity and grants_match
                      and pair.snapshot == baseline.snapshot == treatment.snapshot)
    if (not valid_pair or pair is None or baseline.admission != runtime_digest(pair.baseline)
            or treatment.admission != runtime_digest(pair.treatment)):
        raise ValueError('Protected Evaluation differs from the precommitted paired architectures')


def _configuration_changes(incumbent: EvaluationPlan, candidate: EvaluationPlan) -> list[ConfigurationChange]:
    before, after = incumbent.run, candidate.run
    changes = []
    if before.protected_rsi_graph != after.protected_rsi_graph:
        changes.append(ConfigurationChange(path='protected_rsi_graph', before=before.protected_rsi_graph,
                                           after=after.protected_rsi_graph))
    left, right = before.agent_design, after.agent_design
    if left != right:
        changes.append(ConfigurationChange(path='design', before=f'{left.id}@{left.version}' if left else None,
                                           after=f'{right.id}@{right.version}' if right else None))
    if incumbent.request.upstream_run_id != candidate.request.upstream_run_id:
        changes.append(ConfigurationChange(path='upstream_run', before=incumbent.request.upstream_run_id,
                                           after=candidate.request.upstream_run_id))
    old_settings, new_settings = before.settings.model_dump(), after.settings.model_dump()
    for key, value in old_settings.items():
        if value != new_settings[key]:
            changes.append(ConfigurationChange.model_validate(
                {'path': f'settings.{key}', 'before': value, 'after': new_settings[key]}))
    return changes


def _control_values(plan: EvaluationPlan) -> dict[OperationalPath, int | str | tuple[str, ...]]:
    request = plan.request
    return {'judge_calls': request.judge_calls, 'seconds': request.seconds,
            'max_usd': format(request.max_usd.normalize(), 'f'), 'task_cap': request.task_cap,
            'reuse_from': tuple(f'{identity}@{plan.donor_commitments[identity]}' for identity in request.reuse_from)}


def operational_changes(incumbent: EvaluationPlan, candidate: EvaluationPlan) -> list[OperationalChange]:
    before, after = _control_values(incumbent), _control_values(candidate)
    changes = [OperationalChange(path=key, before=before[key], after=after[key])
               for key in before if before[key] != after[key]]
    if incumbent.request.stop_on_unavailable != candidate.request.stop_on_unavailable:
        changes.append(OperationalChange(path='stop_on_unavailable', before=int(incumbent.request.stop_on_unavailable),
                                         after=int(candidate.request.stop_on_unavailable)))
    return sorted(changes, key=lambda change: change.path)


def _allowances(plan: EvaluationPlan) -> dict[str, Any]:
    stage = plan.run.evidence_stage
    controls: dict[str, Any] = {key: value for key, value in _control_values(plan).items()}
    if plan.request.stop_on_unavailable:
        controls['stop_on_unavailable'] = 1
    return {**controls, 'graph_calls': plan.run.maximum_attempts,
            'maximum_usd': str(plan.maximum_usd),
            'graph_input_tokens': stage.agent_input_tokens if stage else None,
            'graph_output_tokens': stage.agent_output_tokens if stage else None,
            'judge_input_tokens': stage.judge_input_tokens if stage else None,
            'judge_output_tokens': stage.judge_output_tokens if stage else None}


def _cost_deltas(incumbent: dict, candidate: dict) -> dict[str, float | None]:
    keys = {'incremental_evaluation': 'incremental_evaluation_usd', 'architecture': 'architecture_usd',
            'evaluation_including_upstream': 'evaluation_usd_including_upstream'}
    result = {}
    for metric, key in keys.items():
        before, after = incumbent.get(key), candidate.get(key)
        result[metric] = after - before if before is not None and after is not None else None
    return result
