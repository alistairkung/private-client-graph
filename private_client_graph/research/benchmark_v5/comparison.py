"""Provider-free, precommitted comparisons of native v5 Runs."""
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, TypeAdapter

from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence.comparison import compare_reports

from .contracts import Contract, Key, Text
from .evaluation import EvaluationPlan, _open_verified, verify_evaluation
from .storage import locked, private_root, put_record, read_record


ConfigurationPath = Literal['design', 'settings.model', 'settings.temperature', 'settings.timeout_seconds']


class ConfigurationChange(Contract):
    path: ConfigurationPath
    before: str | float | None
    after: str | float | None


class ComparisonPlan(Contract):
    incumbent: Key
    candidate: EvaluationPlan
    intended_treatment: Text
    comparison_kind: Literal['controlled_intervention', 'complete_architectures']
    permitted_differences: tuple[ConfigurationChange, ...] = Field(min_length=1)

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
    first = verify_evaluation(root, incumbent, owner_reference=owner_reference)
    second = verify_evaluation(root, candidate, owner_reference=owner_reference)
    result: dict[str, Any] = {'left': first.model_dump(mode='json'), 'right': second.model_dump(mode='json'),
              'classification': 'incompatible', 'deltas': {}, 'withheld': [], 'matched_cases': 0}
    if first.snapshot != second.snapshot:
        result['withheld'].append('Benchmark snapshots differ')
        return result
    result['classification'] = 'descriptive'
    result['matched_cases'] = len(first.cases)
    baseline, treatment = _binding(root, incumbent), _binding(root, candidate)
    result['intervention'] = [change.model_dump() for change in _configuration_changes(baseline, treatment)]
    binding = read_record(private_root(root) / candidate / 'v5-comparison.json')['comparison']
    if binding:
        plan = verify_comparison_candidate(root, binding, treatment,
                                           owner_reference=owner_reference)
        if plan.incumbent == incumbent:
            result['classification'] = plan.comparison_kind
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
    if baseline.run.execution_mode != treatment.run.execution_mode:
        result['withheld'].append('Semantic Evidence requires the same observation origin')
        return result
    evidence = compare_reports(first.assessment, second.assessment)
    bounds = evidence.get('paired_bounds')
    result['evidence'] = evidence
    if not evidence['comparable'] or bounds is None:
        result['withheld'].append('Semantic Evidence requires compatible settled assessments')
        return result
    for metric, bound in bounds.items():
        if bound['determinate'] and bound['lower'] is not None:
            result['deltas'][metric] = bound['lower']
    return result


def _binding(root, identity):
    return EvaluationPlan.model_validate(read_record(
        private_root(root) / TypeAdapter(Key).validate_python(identity) / 'v5-binding.json'))


def _verify_controls(root, plan, *, owner_reference=None):
    from .snapshot import inspect_snapshot
    inspect_snapshot(root, plan.candidate.request.snapshot, owner_reference=owner_reference)
    _, incumbent, _ = _open_verified(root, plan.incumbent, owner_reference=owner_reference)
    candidate = plan.candidate
    if (incumbent.request.snapshot != candidate.request.snapshot
            or incumbent.run.execution_mode != candidate.run.execution_mode):
        raise ValueError('Matched Runs require the exact snapshot and observation origin')
    actual = _configuration_changes(incumbent, candidate)
    declared = plan.permitted_differences
    if not actual or sorted(actual, key=lambda change: change.path) != sorted(declared, key=lambda change: change.path):
        raise ValueError('Actual configuration differences must exactly match the predeclared treatment')
    if plan.comparison_kind == 'controlled_intervention':
        if len(actual) != 1:
            raise ValueError('Controlled interventions require one controlled configuration change')
        before, after = incumbent.run.agent_design, candidate.run.agent_design
        if actual[0].path == 'design' and (before is None or after is None or before.stages != after.stages):
            raise ValueError('Design changes across execution stages require a complete architecture comparison')


def _configuration_changes(incumbent: EvaluationPlan, candidate: EvaluationPlan) -> list[ConfigurationChange]:
    before, after = incumbent.run, candidate.run
    changes = []
    left, right = before.agent_design, after.agent_design
    if left != right:
        if left is None or right is None:
            raise ValueError('Comparison requires two registered Agent Designs')
        changes.append(ConfigurationChange(path='design', before=f'{left.id}@{left.version}',
                                           after=f'{right.id}@{right.version}'))
    old_settings, new_settings = before.settings.model_dump(), after.settings.model_dump()
    for key, value in old_settings.items():
        if value != new_settings[key]:
            changes.append(ConfigurationChange.model_validate(
                {'path': f'settings.{key}', 'before': value, 'after': new_settings[key]}))
    return changes
