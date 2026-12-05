"""Interpret the precommitted thresholds using native results and paired bounds."""

import json
from pathlib import Path

from private_client_graph.research.benchmark_v5.comparison import compare_runs

from .contracts import Guardrails, RoundPlan


def round_result(root: Path, plan: RoundPlan, snapshot: str, baseline: str, treatment: str) -> dict:
    comparison = json.loads(json.dumps(compare_runs(root, baseline, treatment)))
    bounds = _bounds(comparison, plan.outcome.metric)
    rows = _removal_diagnostics(comparison)
    guardrails = _check_guardrails(plan.guardrails, comparison, rows)
    verdict = _verdict(plan, comparison, bounds, guardrails if plan.intervention is None else {})
    result = {'verdict': verdict, 'primary_metric': plan.outcome.metric, 'bounds': bounds, 'guardrails': guardrails,
              'comparison': comparison, 'snapshot': snapshot, 'baseline': baseline, 'treatment': treatment, 'cases': rows}
    if plan.intervention is not None:
        result['hypothesis_disposition'] = {'supports': 'supported', 'disconfirms': 'refuted'}.get(verdict, verdict)
        result['intervention_success'] = _intervention_success(verdict, guardrails)
    return result


def _intervention_success(verdict: str, guardrails: dict) -> str:
    if verdict == 'disconfirms' or 'fail' in guardrails.values():
        return 'failed'
    if verdict == 'supports' and all(value == 'pass' for value in guardrails.values()):
        return 'passed'
    return 'inconclusive'


def _bounds(comparison: dict, metric: str) -> dict:
    delta = comparison['deltas'].get(metric)
    if delta is not None:
        return {'lower': delta, 'upper': delta}
    if comparison['evidence_classification'] in ('controlled_intervention', 'complete_architectures'):
        native = comparison.get('evidence', {}).get('paired_bounds', {}).get(metric)
        if native is not None:
            return {'lower': native['lower'], 'upper': native['upper']}
    return {'lower': None, 'upper': None}


def _check_guardrails(policy: Guardrails, comparison: dict, rows: list[dict]) -> dict:
    if not rows or any(arm['graph_state'] != 'complete' for arm in (comparison['left'], comparison['right'])):
        return {key: 'inconclusive' for key, value in policy.model_dump().items() if value is not None}
    checks = {}
    if policy.maximum_new_unavailable is not None:
        unavailable = sum(row['baseline_delivery'] == 'scored' and row['treatment_delivery'] != 'scored'
                          for row in rows)
        checks['new_unavailable'] = 'pass' if unavailable <= policy.maximum_new_unavailable else 'fail'
    if policy.minimum_false_positive_removals is not None:
        removed = sum(len(row.get('false_positive_removals', ())) for row in rows)
        checks['false_positive_removals'] = 'pass' if removed >= policy.minimum_false_positive_removals else 'fail'
    if policy.maximum_true_positive_removals is not None:
        removed = sum(len(row.get('true_positive_removals', ())) for row in rows)
        checks['true_positive_removals'] = 'pass' if removed <= policy.maximum_true_positive_removals else 'fail'
    if policy.evidence is not None:
        bounds = _bounds(comparison, policy.evidence.metric)
        if bounds['lower'] is not None and bounds['lower'] >= policy.evidence.minimum_delta:
            checks['evidence'] = 'pass'
        elif bounds['upper'] is not None and bounds['upper'] < policy.evidence.minimum_delta:
            checks['evidence'] = 'fail'
        else:
            checks['evidence'] = 'inconclusive'
    return checks


def _verdict(plan: RoundPlan, comparison: dict, bounds: dict, guards: dict) -> str:
    if plan.exploratory:
        return 'exploratory'
    if comparison['classification'] not in ('controlled_intervention', 'complete_architectures'):
        return 'inconclusive'
    lower, upper = bounds['lower'], bounds['upper']
    if plan.outcome.direction == 'decrease':
        lower, upper = (-upper if upper is not None else None, -lower if lower is not None else None)
    if 'fail' in guards.values() or (upper is not None and upper <= plan.outcome.disconfirm_at_most):
        return 'disconfirms'
    if lower is not None and lower >= plan.outcome.support_at_least and all(value == 'pass' for value in guards.values()):
        return 'supports'
    return 'inconclusive'

def _removal_diagnostics(comparison: dict) -> list[dict]:
    rows = []
    left = {case['case_id']: case for case in comparison['left']['cases']}
    for after in comparison['right']['cases']:
        before = left[after['case_id']]
        delivered = before['outcome'] == after['outcome'] == 'scored'
        removals = {}
        if delivered and comparison['right']['operations']['upstream_run_id'] == comparison['left']['run_id']:
            old = {tuple(edge) for edge in before['fp']}
            new = {tuple(edge) for edge in after['fp']}
            removals = {'false_positive_removals': [list(edge) for edge in sorted(old - new)],
                        'true_positive_removals': [list(edge) for edge in sorted(
                            {tuple(edge) for edge in after['fn']} - {tuple(edge) for edge in before['fn']})]}
        rows.append({'case_id': after['case_id'], 'baseline_delivery': before['outcome'],
                     'treatment_delivery': after['outcome'], 'baseline_proofs': before['proofs'],
                     'treatment_proofs': after['proofs'], **removals})
    return rows


def round_summary(result: dict) -> dict:
    scientific = result.get('scientific_result')
    summary = {key: value for key, value in result.items()
               if key not in ('comparison', 'cases', 'commissioning', 'scientific_result')}
    if scientific is not None:
        summary['scientific_result'] = {key: value for key, value in scientific.items() if key != 'histories'}
    return summary | {
        'case_count': len(result['cases']), 'withheld': result['comparison']['withheld'],
    }
