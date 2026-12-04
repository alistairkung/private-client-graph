"""Native v5 exercises the canonical evaluator with substituted transports."""
import json

import pytest

from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case
from private_client_graph.research.benchmark_v5.comparison import compare_runs
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation, verify_evaluation,
)
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import LiveAuthority
from private_client_graph.research.live_accounting import initialize_task
from private_client_graph.research.provider import ModelResponse, TokenUsage
from test_benchmark_v5_case import DocumentaryProvider, request

APPROVED = 'Marta Bell is trustee of Alder Trust.'
INHERITED = 'The appointment register identifies Marta Bell as the trustee of Alder Trust.'
ADDED = 'As named trustee, Marta Bell administers Alder Trust.'
THIRD = 'At the review date Marta Bell continues to act as trustee of Alder Trust.'


class DocumentaryVariants(DocumentaryProvider):
    def __call__(self, packet):
        response = super().__call__(packet)
        if packet.stage == 'author':
            return response.model_copy(update={'output': {'title': 'Appointment',
                'text': '\n\n'.join((APPROVED, INHERITED, ADDED, THIRD))}})
        return response


@pytest.fixture
def benchmark(tmp_path):
    tmp_path.chmod(0o700)
    initialize_task(tmp_path, 'Substituted v5 pair fixture')
    identity = submit_case(tmp_path, preflight_case(request()), request_key='case')
    assert continue_case(tmp_path, identity, DocumentaryVariants()).disposition == 'admitted'
    return publish_snapshot(tmp_path, SnapshotSelection(case_ids=[identity], rationale='Fixture scope'))


def submit(root, snapshot, key, *, calls, donors=()):
    plan = preflight_evaluation(root, EvaluationRequest(snapshot=snapshot.digest, execution_mode='live',
        max_usd=3, task_cap=30, judge_calls=calls, reuse_from=donors))
    return submit_evaluation(root, plan, request_key=key,
        authority=LiveAuthority(plan_digest=plan.digest, task_cap=30, approval_reference='offline fixture'))


def candidate(*citations):
    return lambda _: ModelResponse(payload={'relationships': [
        {'source_name': 'Marta Bell', 'relationship_type': 'trustee_of', 'target_name': 'Alder Trust',
         'source_id': 'deed', 'supporting_text': text} for text in citations]})


def judgment(packet, verdict='Equivalent', *, differences=()):
    pair, = packet.pairs
    findings = [{'id': row.id, 'basis': 'standalone' if verdict == 'Equivalent' else 'insufficient', 'citations': []}
                for row in packet.occurrences[pair.quotation_id]]
    return observation({'decisions': [{**pair.model_dump(), 'verdict': verdict, 'reason': 'Documentary fixture.',
                          'material_differences': differences, 'occurrences': findings}],
                        'exact_context_reviews': []})


def observation(payload):
    return ModelResponse(returned_model='deepseek-v4-pro', usage=TokenUsage(input_tokens=150, output_tokens=40),
        raw_response={'response_metadata': {'finish_reason': 'stop'}, 'content': json.dumps(payload)})


@pytest.mark.parametrize('verdict,expected', [('Equivalent', 1.0), ('Not Equivalent', 0.0)])
def test_native_pair_reuse_preserves_positive_and_negative_credit(tmp_path, benchmark, verdict, expected):
    control = submit(tmp_path, benchmark, 'control', calls=1)
    first = continue_evaluation(tmp_path, control, candidate(INHERITED), lambda packet: judgment(packet, verdict))
    assert first.proof_completion == expected
    treatment = submit(tmp_path, benchmark, 'treatment', calls=1, donors=(control,))

    def assess_added(packet):
        assert [quote.text for quote in packet.quotations] == [ADDED]
        return judgment(packet, 'Not Equivalent')

    second = continue_evaluation(tmp_path, treatment, candidate(INHERITED, ADDED), assess_added)
    assert second.proof_completion == expected
    assert second.operations['evidence']['reused_judgments'] == 1
    assert second.operations['evidence']['reserved_attempts'] == 1
    assert second.assessment['target_summary']['pair_verdicts'][verdict] >= 1
    assert verify_evaluation(tmp_path, treatment) == second

    other = publish_snapshot(tmp_path, SnapshotSelection(case_ids=[benchmark.roster[0][0]],
                                                       rationale='Another snapshot of the same Matter'))
    with pytest.raises(ValueError, match='exact frozen v5 snapshot'):
        submit(tmp_path, other, 'incompatible', calls=0, donors=(control,))


@pytest.mark.parametrize('third_verdict', ['Equivalent', 'Not Equivalent'])
def test_isolated_failures_and_warning_bearing_matched_bounds(tmp_path, benchmark, third_verdict):
    control = submit(tmp_path, benchmark, 'exact', calls=0)
    assert continue_evaluation(tmp_path, control, candidate(APPROVED)).proof_completion == 1
    treatment = submit(tmp_path, benchmark, 'noisy', calls=3)
    observed = set()

    def assess(packet):
        quote, = packet.quotations
        observed.add(quote.text)
        if quote.text == ADDED:
            raise TimeoutError
        if quote.text == INHERITED:
            return observation({'decisions': [], 'exact_context_reviews': []})
        return judgment(packet, third_verdict)

    result = continue_evaluation(tmp_path, treatment, candidate(INHERITED, ADDED, THIRD), assess)
    assert observed == {INHERITED, ADDED, THIRD}
    assert result.evidence_state == 'complete_with_failures'
    assert {warning['status'] for warning in result.assessment['warnings']} == {'provider_failed', 'invalid_judgment'}
    assert result.operations['unpriced_attempts'] >= 1
    comparison = compare_runs(tmp_path, control, treatment)
    assert comparison['evidence']['comparable']
    bound = comparison['evidence']['paired_bounds']['proof_completion']
    if third_verdict == 'Equivalent':
        assert result.proof_completion == 1
        assert bound == {'lower': 0, 'upper': 0, 'determinate': True}
    else:
        assert result.proof_completion is None
        assert bound == {'lower': -1, 'upper': 0, 'determinate': False}
        assert comparison['evidence']['transitions'] == []


def test_native_recovery_is_provenance_bound_and_receipt_tampering_fails(tmp_path, benchmark):
    identity = submit(tmp_path, benchmark, 'recover', calls=1)
    difference = 'This states the appointment with a materially different effective date. ' * 6
    result = continue_evaluation(tmp_path, identity, candidate(INHERITED),
                                 lambda packet: judgment(packet, 'Partially Equivalent', differences=[difference]))
    warning, = result.assessment['warnings']
    assert warning['status'] == 'recovered_presentation_length'
    assert warning['recovery']['source_run'] == identity
    assert warning['recovery']['original_material_differences'] == [difference]
    assert result.proof_completion == 0
    assert verify_evaluation(tmp_path, identity) == result

    receipt, = (tmp_path / 'v5-evidence' / identity / 'receipts').glob('*.json')
    assert warning['recovery']['receipt_sha256']
    receipt.write_text(receipt.read_text() + '\n')
    with pytest.raises(ValueError, match='receipt|completion'):
        verify_evaluation(tmp_path, identity)


def test_native_continuation_reconciles_unsealed_attempt_without_redispatch(tmp_path, benchmark):
    identity = submit(tmp_path, benchmark, 'interruption', calls=1)
    pending = continue_evaluation(tmp_path, identity, candidate(INHERITED))
    assert pending.evidence_state == 'pending'
    assert not (tmp_path / identity / 'v5-report.json').exists()
    control = submit(tmp_path, benchmark, 'pending-control', calls=0)
    continue_evaluation(tmp_path, control, candidate(APPROVED))
    comparison = compare_runs(tmp_path, control, identity)
    assert comparison['deltas'] == {'graph_f1': 0}
    assert comparison['withheld'] == ['Semantic Evidence assessment is pending']

    def interrupted(_):
        raise KeyboardInterrupt

    def forbidden(_):
        pytest.fail('A reserved attempt or completed graph cannot dispatch again')

    with pytest.raises(KeyboardInterrupt):
        continue_evaluation(tmp_path, identity, forbidden, interrupted)
    result = continue_evaluation(tmp_path, identity, forbidden, forbidden)
    assert result.operations['attempts'] == 2
    assert result.evidence_state == 'complete_with_failures'
    assert result.assessment['warnings'][0]['status'] == 'interrupted'
    assert verify_evaluation(tmp_path, identity) == result


def test_native_systemic_fault_keeps_receipts_and_withholds_comparison(tmp_path, benchmark):
    exact = submit(tmp_path, benchmark, 'exact', calls=0)
    continue_evaluation(tmp_path, exact, candidate(APPROVED))
    treatment = submit(tmp_path, benchmark, 'authorization-fault', calls=3)

    class Denied(Exception):
        status_code = 403

    attempts = []

    def judge(packet):
        attempts.append(packet)
        raise Denied

    result = continue_evaluation(tmp_path, treatment, candidate(INHERITED, ADDED, THIRD), judge)
    assert len(attempts) == 1
    assert 'authorization' in result.execution_stop
    assert result.operations['evidence']['reserved_attempts'] == 1
    assert verify_evaluation(tmp_path, treatment) == result
    comparison = compare_runs(tmp_path, exact, treatment)
    assert comparison['deltas']['graph_f1'] == 0
    assert 'stopped' in comparison['withheld'][0]


def test_snapshot_preserves_independent_alternatives_and_unqualified_multi_source(tmp_path):
    class SplitAlternatives(DocumentaryProvider):
        def __call__(self, packet):
            response = super().__call__(packet)
            output = response.output
            if packet.stage == 'design':
                output['sources'].append({'id': 'register', 'participant': 'Clerk', 'date': '2025-02-01',
                    'purpose': 'Record the trust file', 'known_facts': ['The review date and appointment']})
            elif packet.stage == 'author':
                is_deed = packet.payload['participant'] == 'Trustees'
                output = {'title': 'Deed' if is_deed else 'Register',
                          'text': '\n\n'.join((APPROVED, INHERITED) if is_deed else (ADDED, THIRD))}
            elif packet.stage == 'adjudicate':
                ruling, = output['rulings']
                ruling['alternatives'] = [
                    {'members': [{'source_id': 'deed', 'quote': first}, {'source_id': 'register', 'quote': second}],
                     'contributions': ['operative role', 'corroboration']}
                    for first, second in ((APPROVED, THIRD), (INHERITED, ADDED))]
                ruling['single_source_check'] = 'incomplete'
                output['inspected_sources'].append('register')
            return response.model_copy(update={'output': output})

    tmp_path.chmod(0o700)
    case = submit_case(tmp_path, preflight_case(request()), request_key='alternatives')
    assert continue_case(tmp_path, case, SplitAlternatives()).disposition == 'admitted'
    snapshot = publish_snapshot(tmp_path, SnapshotSelection(case_ids=[case], rationale='Separate alternatives'))
    plan = preflight_evaluation(tmp_path, EvaluationRequest(snapshot=snapshot.digest))
    identity = submit_evaluation(tmp_path, plan, request_key='recorded')

    def partial_evidence(packet):
        response = candidate(APPROVED, ADDED)(packet)
        response.payload['relationships'][1]['source_id'] = 'register'
        return response

    result = continue_evaluation(tmp_path, identity, partial_evidence)
    target, = result.assessment['targets']
    assert target['multi_source_qualification'] == 'check_incomplete'
    assert result.multi_source_coverage is None
    assert target['coverage_bounds'] == {'lower': 0.5, 'upper': 1.0, 'determinate': False}
    assert all(not route['complete'] for route in target['routes'])


def test_weight_binds_variable_population_and_missing_graph(tmp_path):
    class NoFormalProof(DocumentaryProvider):
        def __call__(self, packet):
            response = super().__call__(packet)
            output = json.loads(json.dumps(response.output).replace('Marta Bell', 'Sophie Reid'))
            if packet.stage == 'adjudicate':
                output['rulings'][0]['alternatives'] = []
            return response.model_copy(update={'output': output})

    tmp_path.chmod(0o700)
    plan = preflight_case(request())
    cases = []
    for key, provider in (('one', DocumentaryVariants()), ('two', NoFormalProof())):
        case = submit_case(tmp_path, plan, request_key=key)
        assert continue_case(tmp_path, case, provider).disposition == 'admitted'
        cases.append(case)
    selection = SnapshotSelection(case_ids=cases, rationale='Different formal and graph populations')
    snapshot = publish_snapshot(tmp_path, selection)
    assert (snapshot.weight.numerator, snapshot.weight.denominator) == (1, 2)
    run = submit_evaluation(tmp_path, preflight_evaluation(tmp_path, EvaluationRequest(snapshot=snapshot.digest)),
                            request_key='population')

    def one_graph(packet):
        if 'Sophie Reid' in packet.sources[0].text:
            raise TimeoutError
        return candidate(INHERITED)(packet)

    result = continue_evaluation(tmp_path, run, one_graph)
    assert result.graph_state == 'complete'
    assert (result.true_positive, result.false_negative) == (1, 1)
    assert result.graph_f1 == pytest.approx(2 / 3)
    assert result.assessment['evidence_adjusted_f1']['weight_numerator'] == 1
    assert result.assessment['evidence_adjusted_f1']['weight_denominator'] == 2
    assert result.assessment['score_bounds']['evidence_adjusted_f1'] == {
        'lower': pytest.approx(2 / 3.5), 'upper': pytest.approx(2 / 3), 'determinate': False,
    }
    empty = publish_snapshot(tmp_path, SnapshotSelection(case_ids=cases[1:], rationale='Unannotated graph population'))
    empty_run = submit_evaluation(tmp_path, preflight_evaluation(tmp_path, EvaluationRequest(snapshot=empty.digest)),
                                  request_key='empty-formal')
    empty_result = continue_evaluation(tmp_path, empty_run, one_graph)
    assert empty_result.evidence_adjusted_f1 is None and empty_result.proof_completion is None
    assert empty_result.assessment['score_bounds']['evidence_adjusted_f1'] == {
        'lower': None, 'upper': None, 'determinate': False,
    }


def test_zero_pair_allowance_bounds_unassessed_credit_without_dispatch(tmp_path, benchmark):
    identity = submit(tmp_path, benchmark, 'no-judge', calls=0)
    result = continue_evaluation(tmp_path, identity, candidate(INHERITED),
                                 lambda _: pytest.fail('An unapproved pair cannot dispatch'))
    assert result.proof_completion is None
    assert result.assessment['score_bounds']['proof_completion'] == {
        'lower': 0, 'upper': 1, 'determinate': False,
    }
    assert result.assessment['warnings'][0]['status'] == 'request_over_limit'
    assert result.operations['evidence']['reserved_attempts'] == 0


def test_same_task_sealed_failure_can_be_carried_without_another_reservation(tmp_path, benchmark):
    donor = submit(tmp_path, benchmark, 'failed-donor', calls=1)
    continue_evaluation(tmp_path, donor, candidate(INHERITED), lambda _: observation({'decisions': []}))
    recipient = submit(tmp_path, benchmark, 'carry', calls=0, donors=(donor,))
    result = continue_evaluation(tmp_path, recipient, candidate(INHERITED))
    assert result.operations['evidence']['carried_failures'] == 1
    assert result.operations['evidence']['reserved_attempts'] == 0
    assert result.assessment['warnings'][0]['status'] == 'invalid_judgment'


def test_pending_assessment_cannot_replace_approved_execution_plan(tmp_path, benchmark):
    identity = submit(tmp_path, benchmark, 'binding', calls=1)
    path = tmp_path / identity / 'v5-binding.json'
    binding = json.loads(path.read_text())
    binding['request']['seconds'] *= 2
    path.write_text(json.dumps(binding))
    with pytest.raises(ValueError, match='retained authorization'):
        continue_evaluation(tmp_path, identity, lambda _: pytest.fail('Tampered plan dispatched'))
