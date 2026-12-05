"""Check scientific thresholds against the sealed fixed-roster comparator."""

from decimal import Decimal

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError

from .contracts import Guardrails, Metric, Outcome
from .tool_feedback import ToolValidationError


def comparator_diagnostic(report: dict, comparator: str, metric: Metric, direction: str = 'increase') -> dict:
    score = report[metric]
    if report['state'] != 'complete' or report['graph_state'] != 'complete':
        lower, upper = None, None
    elif score is not None:
        lower, upper = score, score
    else:
        bounds = report['assessment'].get('score_bounds', {}).get(metric, {})
        lower, upper = bounds.get('lower'), bounds.get('upper')
    unknown = lower is None and upper is None
    low = Decimal(str(lower)) if lower is not None else Decimal(0)
    high = Decimal(str(upper)) if upper is not None else Decimal(1)
    if not (0 <= low <= high <= 1):
        raise JournalIntegrityError('Canonical fixed comparator score bounds fall outside [0, 1]')

    # The union can rule out any possible effect. The intersection is reachable
    # for every comparator value and keeps a threshold from relying on unknown credit.
    if direction == 'decrease':
        possible = (low - 1, high)
        guaranteed = (high - 1, low)
        units = 'comparator minus treatment'
    else:
        possible = (-high, 1 - low)
        guaranteed = (-low, 1 - high)
        units = 'treatment minus comparator'
    return {
        'metric': metric, 'metric_range': [0, 1], 'comparator': comparator,
        'comparator_run': report['run_id'], 'comparator_score_range': [str(low), str(high)],
        'comparator_score_state': 'unresolved' if unknown else ('exact' if low == high else 'bounded'),
        'units': f'paired score delta ({units})',
        'possible_delta': list(map(str, possible)), 'reachable_for_all_comparator_scores': list(map(str, guaranteed)),
    }


def require_feasible_thresholds(outcome: Outcome, guardrails: Guardrails, report: dict, comparator: str) -> None:
    """Reject unreachable or uncertainty-dependent thresholds without converting submitted values."""
    primary = comparator_diagnostic(report, comparator, outcome.metric, outcome.direction)
    checks = [
        ('outcome.support_at_least', outcome.support_at_least, primary),
        ('outcome.disconfirm_at_most', outcome.disconfirm_at_most, primary),
    ]
    evidence = guardrails.evidence
    if evidence is not None:
        raw = comparator_diagnostic(report, comparator, evidence.metric)
        checks.append(('guardrails.evidence.minimum_delta', evidence.minimum_delta, raw))
    issues = []
    for field, submitted, diagnostic in checks:
        issue = _threshold_issue(field, submitted, diagnostic)
        if issue:
            issues.append(issue)
    if issues:
        error = ToolValidationError('commit_round', field='outcome', code='comparator_thresholds',
                                    message='; '.join(f"{issue['field']}: {issue['message']}" for issue in issues))
        error.issues = issues
        raise error


def _threshold_issue(field: str, submitted: float, diagnostic: dict) -> dict | None:
    value = Decimal(str(submitted))
    floor, ceiling = map(Decimal, diagnostic['reachable_for_all_comparator_scores'])
    possible_floor, possible_ceiling = map(Decimal, diagnostic['possible_delta'])
    if not possible_floor <= value <= possible_ceiling:
        code = 'unreachable_delta'
    elif diagnostic['comparator_score_state'] == 'unresolved':
        code = 'unresolved_comparator'
    elif not floor <= value <= ceiling:
        code = 'comparator_uncertainty'
    else:
        return None
    score = ', '.join(diagnostic['comparator_score_range'])
    correction = ('Choose a metric with a resolved comparator score or decline this comparison.'
                  if code == 'unresolved_comparator' else 'Submit a reachable paired delta or decline this comparison.')
    message = (f"{submitted} uses {diagnostic['units']} for {diagnostic['metric']}. "
               f"Comparator {diagnostic['comparator']} scores [{score}]. "
               f"Possible deltas [{possible_floor}, {possible_ceiling}]; "
               f"reachable for all comparator scores [{floor}, {ceiling}]. {correction}")
    return {'field': field, 'code': code, 'message': message}
