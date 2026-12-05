"""Apply the confirmed delivery experiment's guardrails beside canonical scoring."""
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError
from private_client_graph.rsi.execution import Observation

from .outcomes import _intervention_success
from .rsi_contracts import ConfirmedGuardrails


def checked_extraction(observation: Observation) -> Observation:
    """Credit scored output only when it matches a complete, trusted structured reply."""
    if observation.outcome != 'scored':
        return observation
    exchanges = observation.exchanges
    if len(exchanges) != 1 or exchanges[0].disposition != 'substituted':
        return observation.model_copy(update={'outcome': 'provider_failure', 'prediction': None})
    try:
        response = exchanges[0].response or {}
        choice, = response['choices']
        message = choice['message']
        if not isinstance(message, dict):
            raise ValueError('Expected a structured assistant message')
        if choice['finish_reason'] != 'tool_calls' or message.get('refusal'):
            return observation.model_copy(update={'outcome': 'provider_failure', 'prediction': None})
        call, = message['tool_calls']
        function = call['function']
        if call['type'] != 'function' or function['name'] != 'SourcedExtractionResult':
            raise ValueError('Unexpected extraction tool')
        prediction = SourcedExtractionResult.model_validate_json(function['arguments'])
        if prediction != observation.prediction:
            raise ValueError('Prediction differs from the provider tool arguments')
    except (KeyError, TypeError, ValueError):
        return observation.model_copy(update={'outcome': 'parse_failure', 'prediction': None})
    return observation


def apply_confirmed_guardrails(result: dict, limits: ConfirmedGuardrails,
                               comparator: dict[str, Observation], candidate: dict[str, Observation]) -> None:
    comparison = result['comparison']
    before, after = comparison['left'], comparison['right']
    left = _case_diagnostics(before, comparator)
    right = _case_diagnostics(after, candidate)
    named = set(limits.delivery_cases + limits.no_missing_edges_cases + limits.watch_cases)
    if set(left) != set(right) or not named <= left.keys():
        raise JournalIntegrityError('Confirmed guardrails require the complete frozen roster and named Conditions')

    lost = [key for key in left if left[key]['publication'] == 'substantive'
            and right[key]['publication'] != 'substantive']
    new_unavailable = [key for key in left if left[key]['delivery'] == 'scored' and right[key]['delivery'] != 'scored']
    for key, record in right.items():
        if record['publication'] == 'empty' and (record['true_positives'] or record['spurious_edges']
                or record['missing_edges'] != left[key]['true_positives'] + left[key]['missing_edges']):
            raise JournalIntegrityError('Empty publication must retain all canonical false negatives and no credited edges')
    missing = [key for key in limits.no_missing_edges_cases if right[key]['missing_edges']]
    unresolved = [key for key in limits.delivery_cases if right[key]['publication'] != 'substantive']
    empty_losses = [key for key in right if right[key]['publication'] == 'empty' and right[key]['missing_edges']]
    watched_improvement = any(_improved(left[key], right[key]) for key in limits.watch_cases)
    named_improvement = any(_improved(left[key], right[key]) for key in named)
    primary = result['verdict']
    fp_regression = after['false_positive'] > limits.maximum_false_positives

    result['guardrails'].update(
        aggregate_true_positive_floor='pass' if after['true_positive'] >= limits.minimum_true_positives else 'fail',
        aggregate_false_positive_ceiling='fail' if fp_regression else 'pass',
        substantive_delivery='fail' if lost else 'pass',
        new_unavailable='fail' if lost or new_unavailable else 'pass',
        true_positive_removals='fail' if _confirmed_removals(before, after) else 'pass',
        focal_delivery='fail' if unresolved else 'pass',
        focal_missing_edges='fail' if missing else 'pass',
        empty_publication_with_missing_edges='inconclusive' if empty_losses else 'pass',
    )
    reasons = []
    if (comparison['classification'] not in ('controlled_intervention', 'complete_architectures')
            or any(report['state'] != 'complete' for report in (before, after))):
        reasons.append('incomplete_canonical_comparison')
    if empty_losses:
        reasons.append('empty_publication_with_missing_edges')
    if unresolved and watched_improvement:
        reasons.append('mixed_focal_delivery_recovery')
    if primary == 'supports' and not named_improvement and not (missing or unresolved or fp_regression):
        reasons.append('support_without_named_case_improvement')

    disconfirmations = [
        name for name, occurred in (
            ('primary_metric_disconfirmation', primary == 'disconfirms'),
            ('focal_delivery_failure', bool(unresolved)),
            ('focal_missing_edges', bool(missing)),
            ('excess_false_positives', fp_regression),
        ) if occurred
    ]
    # The Designer's inconclusive conditions qualify interpretation of the
    # experiment. Preserve all disconfirming observations and the metric verdict.
    verdict = 'inconclusive' if reasons else 'disconfirms' if disconfirmations else primary
    result.update(
        primary_metric_verdict=primary, verdict=verdict,
        hypothesis_disposition={'supports': 'supported', 'disconfirms': 'refuted'}.get(verdict, verdict),
        intervention_success=_intervention_success(verdict, result['guardrails']),
        confirmed_diagnostics={'conditions': {key: {'baseline': left[key], 'treatment': right[key]} for key in sorted(named)},
                               'lost_substantive_delivery': lost, 'empty_publications_with_missing_edges': empty_losses,
                               'inconclusive_reasons': reasons, 'disconfirming_observations': disconfirmations},
    )


def _case_diagnostics(report: dict, observations: dict[str, Observation]) -> dict:
    rows = {}
    for case in report['cases']:
        key = case['case_id']
        observation = observations[key]
        if observation.outcome != case['outcome']:
            raise JournalIntegrityError('Canonical Condition outcome differs from its protected observation')
        publication: str = observation.outcome
        if observation.prediction is not None:
            publication = 'substantive' if observation.prediction.relationships else 'empty'
        proof_gaps = sum(target['coverage_bounds']['lower'] is None
                         or target['coverage_bounds']['lower'] < 1 for target in case['proofs'])
        rows[key] = {'delivery': case['outcome'], 'publication': publication, 'true_positives': case['tp'],
                     'missing_edges': len(case['fn']), 'spurious_edges': len(case['fp']),
                     'proof_gaps_or_uncertainties': proof_gaps}
    if set(rows) != observations.keys() or len(rows) != len(report['cases']):
        raise JournalIntegrityError('Canonical diagnostics differ from the protected observation inventory')
    return rows


def _improved(before: dict, after: dict) -> bool:
    if after['publication'] != 'substantive':
        return False
    return (before['publication'] != 'substantive' or after['true_positives'] > before['true_positives']
            or any(after[key] < before[key] for key in ('missing_edges', 'spurious_edges', 'proof_gaps_or_uncertainties')))


def _confirmed_removals(before: dict, after: dict) -> bool:
    left = {case['case_id']: {tuple(edge) for edge in case['fn']} for case in before['cases']}
    return any({tuple(edge) for edge in case['fn']} - left[case['case_id']] for case in after['cases'])
