import json

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.coordinator.rsi_follow_on_checks import checked_extraction
from private_client_graph.rsi.execution import Exchange, Observation


def _observation(*, finish='tool_calls', candidate=None, provider_result=()):
    prediction = [] if candidate is None else candidate
    function = {'name': 'SourcedExtractionResult', 'arguments': json.dumps({'relationships': provider_result})}
    msg = {'tool_calls': [{'type': 'function', 'function': function}]}
    response = {'choices': [{'finish_reason': finish, 'message': msg}]}
    return Observation(sources_sha256='a' * 64, outcome='scored',
        prediction=SourcedExtractionResult.model_validate({'relationships': prediction}),
        exchanges=(Exchange(request={}, response=response, disposition='substituted'),))


def test_known_failure_stays_unavailable_when_prediction_is_empty():
    observation = checked_extraction(_observation(finish='length'))
    assert observation.outcome == 'provider_failure'
    assert observation.prediction is None
    assert observation.exchanges[0].response['choices'][0]['finish_reason'] == 'length'


def test_valid_empty_is_scoreable_without_relationships():
    observation = _observation()
    assert checked_extraction(observation) == observation
    assert observation.prediction is not None and not observation.prediction.relationships


_EDGE = {'source_name': 'A', 'target_name': 'B', 'relationship_type': 'parent_of',
         'supporting_text': 'A is the parent of B', 'source_id': 's1'}


def test_empty_output_cannot_replace_a_nonempty_provider_reply():
    observation = checked_extraction(_observation(provider_result=[_EDGE]))
    assert (observation.outcome, observation.prediction) == ('parse_failure', None)


def test_candidate_cannot_invent_edges_over_empty_provider_reply():
    observation = checked_extraction(_observation(candidate=[_EDGE]))
    assert (observation.outcome, observation.prediction) == ('parse_failure', None)


def _audit_inputs():
    from private_client_graph.research.coordinator.rsi_contracts import ConfirmedGuardrails

    roster = ('delivery', 'no_missing', 'watch', 'remaining')
    substantive = _observation(candidate=[_EDGE], provider_result=[_EDGE])
    empty = _observation()
    assigned = {key: substantive for key in roster}
    assigned['watch'] = empty
    report = {'state': 'complete', 'true_positive': 3, 'false_positive': 0, 'cases': [
        {'case_id': key, 'outcome': 'scored', 'tp': int(key != 'watch'), 'fp': [], 'proofs': [],
         'fn': []} for key in roster]}
    limits = ConfirmedGuardrails(minimum_true_positives=3, maximum_false_positives=0, delivery_cases=('delivery',),
                                 no_missing_edges_cases=('no_missing',), watch_cases=('watch',))
    return limits, assigned, report


def test_empty_publication_neither_hides_a_delivery_regression_nor_earns_credit():
    from copy import deepcopy

    from private_client_graph.research.coordinator.rsi_follow_on_checks import apply_confirmed_guardrails

    limits, baseline, left = _audit_inputs()
    candidate = baseline | {'delivery': _observation()}
    right = deepcopy(left)
    item = right['cases'][0]
    item.update(tp=0, fn=[['A', 'parent_of', 'B']])
    right['true_positive'] = 2
    result = {'comparison': {'classification': 'complete_architectures', 'left': left, 'right': right}, 'verdict': 'supports', 'guardrails': {}}
    apply_confirmed_guardrails(result, limits, baseline, candidate)
    assert result['primary_metric_verdict'] == 'supports'
    assert result['hypothesis_disposition'] == 'inconclusive'
    assert result['intervention_success'] == 'failed'
    assert result['guardrails']['substantive_delivery'] == result['guardrails']['true_positive_removals'] == 'fail'
    row = result['confirmed_diagnostics']['conditions']['delivery']['treatment']
    assert row['publication'] == 'empty' and row['missing_edges'] == 1 and row['true_positives'] == 0
    assert result['comparison']['right']['cases'][0] == item


def test_condition_and_false_positive_disconfirmation_are_applied_beside_primary_metric():
    from copy import deepcopy

    from private_client_graph.research.coordinator.rsi_follow_on_checks import apply_confirmed_guardrails

    limits, baseline, left = _audit_inputs()
    right = deepcopy(left)
    right['cases'][1]['fn'] = [['A', 'parent_of', 'B']]
    right['false_positive'] = 1
    result = {'comparison': {'classification': 'complete_architectures', 'left': left, 'right': right}, 'verdict': 'supports', 'guardrails': {}}
    apply_confirmed_guardrails(result, limits, baseline, baseline)
    assert result['primary_metric_verdict'] == 'supports'
    assert result['hypothesis_disposition'] == 'refuted'
    assert result['guardrails']['aggregate_false_positive_ceiling'] == 'fail'
    assert result['guardrails']['focal_missing_edges'] == 'fail'


def test_prompt_scope_allows_only_append_to_existing_sourced_prompt(tmp_path):
    from private_client_graph.rsi.contracts import Change, ImplementationRequest, Resources
    from private_client_graph.rsi.git_store import git
    from private_client_graph.rsi.opencode import _prompt
    from private_client_graph.rsi.scope import SOURCED_PROMPT, scope_problems

    git(tmp_path, 'init', '--quiet')
    path = tmp_path / SOURCED_PROMPT
    path.parent.mkdir(parents=True)
    original = 'SOURCED_EXTRACTION_PROMPT = f"""Keep the baseline rules.\n"""\n'
    path.write_text(original)
    git(tmp_path, 'add', '.')
    git(tmp_path, 'commit', '--quiet', '-m', 'baseline')
    parent = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    request = ImplementationRequest(parent=parent, intervention='A synthetic prompt scope probe.',
        acceptance=('Keep existing instructions.',), model='rsi/deepseek-v4-pro',
        resources=Resources(substituted_calls=0), edit_scope='sourced_prompt_append')
    instructions = _prompt(request)
    assert f'SOURCED_EXTRACTION_PROMPT in {SOURCED_PROMPT}' in instructions
    assert 'Preserve all existing prompt text and every other file and code statement.' in instructions
    assert 'You may refactor' not in instructions
    for candidate_text, accepted in [
        (original.replace('rules.\n', 'rules.\nFixture text.\n'), True),
        (original.replace('Keep the baseline rules.', 'Replace the baseline.'), False),
        (original + 'SOURCED_EXTRACTION_PROMPT = "Override"\n', False),
    ]:
        path.write_text(candidate_text)
        git(tmp_path, 'add', '.')
        git(tmp_path, 'commit', '--quiet', '-m', 'candidate')
        candidate = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
        assert bool(scope_problems(tmp_path, request, candidate, (Change(path=SOURCED_PROMPT, status='modified'),))) != accepted


def test_incomplete_evaluation_does_not_establish_a_scientific_refutation():
    from copy import deepcopy

    from private_client_graph.research.coordinator.rsi_follow_on_checks import apply_confirmed_guardrails

    limits, baseline, left = _audit_inputs()
    right = deepcopy(left)
    right['state'] = 'partial'
    right['false_positive'] = 1
    result = {'comparison': {'classification': 'complete_architectures', 'left': left, 'right': right},
              'verdict': 'disconfirms', 'guardrails': {}}
    apply_confirmed_guardrails(result, limits, baseline, baseline)
    assert result['guardrails']['aggregate_false_positive_ceiling'] == 'fail'
    assert result['hypothesis_disposition'] == 'inconclusive'
    assert 'incomplete_canonical_comparison' in result['confirmed_diagnostics']['inconclusive_reasons']
