"""The live boundary is exercised with local HTTP responses only."""
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from benchmark_v3.evaluation_protocol import GraphCounts
from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.evidence_quality import EvidenceQuality, ProofMatch, ProofRouteMatch
from private_client_graph.research.evidence_stage import LEGACY_EVIDENCE_CONTRACT, PAIR_EVIDENCE_CONTRACT
from private_client_graph.research.evidence_stage import RELIABILITY_POLICY
from private_client_graph.research.provider import ModelResponse
from private_client_graph.research.semantic_evidence.assessment import execute, freeze as freeze_plan, open_plan
from private_client_graph.research.live_accounting import initialize_task
from private_client_graph.research.semantic_evidence.inputs import (
    AssessmentInputs, Baseline, ExactOutcome, Item, build_assessment_item, _verify_quotations,
)
from private_client_graph.research.semantic_evidence.judging import Quotation, make_packet, parse_judgment
from private_client_graph.research.semantic_evidence.reporting import exact_report, report
from private_client_graph.research.semantic_evidence.source_context import quotation_occurrences
from private_client_graph.research.semantic_evidence.comparison import compare, compare_reports

RATES = (Decimal('1.32'), Decimal('3.96'))


@pytest.fixture
def inputs():
    quality = EvidenceQuality.model_validate({
        'state': 'complete', 'scope_sha256': 'fixture', 'qualified_reference_sha256': 'fixture',
        'scoring_sha256': 'fixture', 'combined_graph': None,
        'qualified_graph': {'inputs': 34, 'valid_graphs': 32, 'without_graph': 2, 'exact_graphs': 20,
                            'counts': {'tp': 105, 'fp': 10, 'fn': 8}, 'f1': 210 / 228,
                            'precision': 105 / 115, 'recall': 105 / 113, 'outcomes': {} },
        'observation_origin': 'live', 'planned_inputs': 35, 'observed_inputs': 35,
        'qualified_inputs': 34, 'observed_qualified_inputs': 34, 'expected_relationships': 113,
        'observed_proof_targets': 71, 'observed_joint_targets': 30,
        'complete_proof': {'complete': 11, 'targets': 71, 'rate': 11 / 71},
        'joint_only_complete_proof': {'complete': 0, 'targets': 30, 'rate': 0.0},
        'joint_only_coverage': {'targets': 30, 'mean': 1 / 60},
    })
    targets = [item for start, count, outcome in (
        (0, 11, 'complete'), (11, 56, 'incomplete'), (67, 2, 'missing_relationship'), (69, 2, 'unavailable_graph')
    ) for item in (_target(i, outcome) for i in range(start, start + count))]
    return AssessmentInputs(extractor_run='b' * 32, extractor_manifest_sha256='retained fixture',
                            evidence_quality=quality, targets=tuple(targets))


def freeze(directory, inputs, *, donors=(), task_root=None, task_call_ceiling=69,
           version=LEGACY_EVIDENCE_CONTRACT, **options):
    if task_root is None:
        task_root = directory.parent / f'{directory.name}-task'
        task_root.mkdir(exist_ok=True)
        if not (task_root / 'live-task.json').exists():
            initialize_task(task_root, 'Test semantic accounting')
    return freeze_plan(directory, inputs, donors=donors, task_root=task_root, task_call_ceiling=task_call_ceiling,
                       version=version, **options)


def _target(index: int, outcome: ExactOutcome) -> Item:
    edge = (f'Parent {index}', 'parent_of', f'Child {index}')
    members = (Quotation(id='M1', source='S1', text=f'Parent {index} is a parent of Child {index}.'),)
    multi_source = 11 <= index < 40 or index == 67
    if multi_source:
        members += (Quotation(id='M2', source='S2', text=f'The register identifies Child {index}.'),)
    routes = (tuple(member.id for member in members),)
    if index == 13:
        members += (Quotation(id='M3', source='S1', text='Names in original register.'),
                    Quotation(id='M4', source='S3', text='Original entry records the relationship.'),
                    Quotation(id='M5', source='S3', text='Entry takes effect after approval.'))
        routes += (('M3', 'M4', 'M5'),)
    exact = outcome == 'complete' or (outcome == 'incomplete' and index == 11)
    actual = ()
    if outcome in ('complete', 'incomplete'):
        actual = (Quotation(id='Q1', source='S1', text=members[0].text if exact else f'Child {index} has Parent {index} as a parent.'),)
        if index == 11:
            actual += (Quotation(id='Q2', source='S2', text=f'Child {index} is identified in the register.'),)
        if index == 13:
            actual += (Quotation(id='Q2', source='S3', text='The relationship appears in the original entry.'),)
    return Item(id=f'{index:064x}', edge=edge, family='fixture', condition='fixture',
        source_ids={q.source: f'private source ID {q.source}' for q in members},
        source_commitments={q.source: checksum(f'fixture:{index}:{q.source}'.encode()) for q in members},
        members=members, quotations=actual, alternatives=routes,
        occurrences={quote.id: quotation_occurrences(quote.text, quote.id, quote.text) for quote in actual},
        baseline=Baseline(exact_outcome=outcome, best_exact_pair_coverage=0.5 if exact and multi_source else float(exact),
                          joint_only=multi_source))


def _expanded_mock_packet(packet: dict) -> dict:
    if 'context' not in packet:
        return packet
    occurrences = {}
    for quote_id, rows in packet['occurrences'].items():
        occurrences[quote_id] = []
        for occurrence_id, start, spans in rows:
            expanded = []
            for span_id, block, offset, length, *clause in spans:
                _, block_start, text = packet['context'][block]
                expanded.append({'id': span_id, 'start': block_start + offset,
                                 'text': text[offset:offset + length], 'clause': clause[0] if clause else None})
            occurrences[quote_id].append({'id': occurrence_id, 'start': start, 'spans': expanded})
    return {**packet, 'occurrences': occurrences, **{
        key: [dict(zip(('id', 'source', 'text'), row)) for row in packet[key]]
        for key in ('members', 'quotations')
    }, **{
        key: [dict(zip(('member_id', 'quotation_id'), row)) for row in packet[key]]
        for key in ('pairs', 'exact_context_pairs')
    }}


def _judgment(packet: dict, verdict: str = 'Equivalent') -> dict:
    packet = _expanded_mock_packet(packet)
    return {
        'decisions': [
            {**pair, 'verdict': verdict, 'reason': 'Fixture review of the attached words.',
             'material_differences': ['A material detail is missing.'] if verdict == 'Partially Equivalent' else [],
             'occurrences': [
                 {'id': occurrence['id'], 'basis': 'standalone' if verdict == 'Equivalent' else 'insufficient',
                  'citations': []}
                 for occurrence in packet.get('occurrences', {}).get(pair['quotation_id'], [])
             ]}
            for pair in packet['pairs']
        ],
        'exact_context_reviews': [{**pair, 'flags': []} for pair in packet.get('exact_context_pairs', [])],
    }


def _response(packet: dict, *, tokens: int = 100, verdict: str = 'Equivalent') -> httpx.Response:
    return httpx.Response(200, json={
        'id': 'mock', 'object': 'chat.completion', 'created': 1, 'model': 'deepseek-v4-pro',
        'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {
            'role': 'assistant', 'content': json.dumps(_judgment(packet, verdict))}}],
        'usage': {'prompt_tokens': tokens, 'completion_tokens': 20, 'total_tokens': tokens + 20},
    })


def _run(directory, digest, client, rates=RATES, reference='offline test'):
    execute(directory, approved_digest=digest, approval_reference=reference, verified_rates=rates,
            api_key='fixture-key', http_client=client)


def test_reliability_bounds_pair_scores_despite_an_invalid_comparison(tmp_path, inputs):
    before, after = tmp_path / 'before', tmp_path / 'after'
    source = inputs.targets[11].quotations[1].text
    def respond(request: httpx.Request, *, invalid: bool):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        expanded = _expanded_mock_packet(packet)
        if invalid and expanded['pairs'] and expanded['quotations'][0]['text'] == source:
            return httpx.Response(400, json={'error': {'message': 'Request-specific fixture rejection'}})
        return _response(packet, verdict='Partially Equivalent')

    for directory, name, invalid in ((before, 'a', False), (after, 'b', True)):
        digest = freeze(directory, inputs.model_copy(update={'extractor_run': name * 32}),
                        version=PAIR_EVIDENCE_CONTRACT, reliability_policy=RELIABILITY_POLICY)
        with httpx.Client(transport=httpx.MockTransport(lambda request: respond(request, invalid=invalid))) as client:
            _run(directory, digest, client)

    paired = compare(before, after)
    assert report(after)['state'] == 'complete_with_failures'
    assert paired['comparable']
    assert paired['transitions'] == []
    assert paired['paired_bounds']['evidence_support'] == {'lower': 0, 'upper': 0, 'determinate': True}
    assert paired['paired_bounds']['proof_completion'] == {
        'lower': 0, 'upper': pytest.approx(1 / 71), 'determinate': False}
    assert paired['paired_bounds']['multi_source_coverage']['upper'] == pytest.approx(1 / 60)
    assert paired['paired_bounds']['evidence_adjusted_f1']['upper'] > 0
    assert paired['right']['warnings'][0]['status'] == 'provider_failed'


def test_reliability_campaign_stops_after_three_consecutive_transport_failures(tmp_path, inputs):
    directory = tmp_path / 'assessment'
    digest = freeze(directory, inputs, version=PAIR_EVIDENCE_CONTRACT, reliability_policy=RELIABILITY_POLICY)
    calls = 0
    def respond(request: httpx.Request):
        nonlocal calls
        calls += 1
        # A syntactically received but invalid judgment still verifies connectivity.
        if calls in (1, 2, 4, 5, 6):
            raise httpx.ConnectError('Fixture transport failed', request=request)
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        return _response(packet, verdict='Unknown fixture verdict')

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        # Call three verifies connectivity. Calls four through six trigger the hard stop.
        with pytest.raises(ValueError, match='consecutive transport'):
            _run(directory, digest, client)
        with pytest.raises(ValueError, match='consecutive transport'):
            _run(directory, digest, client)

    assert calls == 6
    evaluation = report(directory)
    assert evaluation['campaign_stop']
    assert evaluation['operations']['reserved_attempts'] == 6
    assert evaluation['operations']['reserved_attempts_without_usage'] == 5


def _select_semantic_targets(inputs, *indices, run_id):
    targets = tuple(item if i in indices else _unmatched_source(item) for i, item in enumerate(inputs.targets))
    return inputs.model_copy(update={'targets': targets, 'extractor_run': run_id * 32})


def _unmatched_source(item):
    exact_quotes = set(item.exact.values())
    if len(exact_quotes) == len(item.quotations):
        return item
    source = 'OTHER'
    return item.model_copy(update={
        'quotations': tuple(quote if quote.id in exact_quotes else quote.model_copy(update={'source': source})
                            for quote in item.quotations),
        'occurrences': {key: value for key, value in item.occurrences.items() if key in exact_quotes},
        'source_ids': {**item.source_ids, source: 'unmatched Source fixture'},
        'source_commitments': {**item.source_commitments, source: checksum(source.encode())},
    })


def test_systemic_transport_threshold_spans_retained_phases(tmp_path, inputs):
    task = tmp_path / 'task'
    first, second = tmp_path / 'first', tmp_path / 'second'
    task.mkdir()
    initialize_task(task, 'Provider-free multi-phase reliability')
    calls = []

    def fail(request: httpx.Request):
        calls.append(request)
        raise httpx.ConnectError('Fixture transport failure', request=request)

    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        first_digest = freeze(first, _select_semantic_targets(inputs, 12, 14, run_id='a'), task_root=task,
                              version=PAIR_EVIDENCE_CONTRACT, reliability_policy=RELIABILITY_POLICY)
        _run(first, first_digest, client)
        assert len(calls) == 2 and report(first)['campaign_stop'] is None
        second_digest = freeze(second, _select_semantic_targets(inputs, 15, 16, run_id='b'), task_root=task,
                               version=PAIR_EVIDENCE_CONTRACT, reliability_policy=RELIABILITY_POLICY)
        with pytest.raises(ValueError, match='three consecutive transport'):
            _run(second, second_digest, client)
    assert len(calls) == 3
    assert report(second)['operations']['reserved_attempts'] == 1
    assert report(second)['campaign_stop']
    assert not compare(first, second)['comparable']


def test_compatible_sealed_failure_carries_to_the_next_phase_without_a_second_call(tmp_path, inputs):
    task = tmp_path / 'task'
    first, second, unbound = (tmp_path / name for name in ('first', 'second', 'unbound'))
    task.mkdir()
    initialize_task(task, 'Provider-free retained failure')
    calls = []

    def rejection(request: httpx.Request):
        calls.append(request)
        return httpx.Response(422, json={'error': {'message': 'Fixture request rejected'}})

    first_inputs = _select_semantic_targets(inputs, 12, run_id='a')
    second_inputs = _select_semantic_targets(inputs, 12, run_id='b')
    options = dict(task_root=task, version=PAIR_EVIDENCE_CONTRACT, reliability_policy=RELIABILITY_POLICY)
    with httpx.Client(transport=httpx.MockTransport(rejection)) as client:
        first_digest = freeze(first, first_inputs, **options)
        _run(first, first_digest, client)
        frozen = freeze(second, second_inputs, donors=(first,), **options)
        _run(second, frozen, client)
        with pytest.raises(ValueError, match='previously reserved'):
            _run(unbound, freeze(unbound, second_inputs, **options), client)
    assert len(calls) == 1
    assert report(second)['operations']['reserved_attempts'] == 0
    assert report(second)['warnings'] == report(first)['warnings']


@pytest.mark.parametrize(('failure', 'message'), (
    ('auth', 'authorization'),
    ('model', 'frozen judge model'),
    ('missing_usage', 'lacks reported token usage'),
))
def test_reliability_hard_stops_after_preserving_the_faulting_receipt(tmp_path, inputs, failure, message):
    directory = tmp_path / 'assessment'
    digest = freeze(directory, _select_semantic_targets(inputs, 12, 14, run_id='a'),
                    version=PAIR_EVIDENCE_CONTRACT, reliability_policy=RELIABILITY_POLICY)
    calls = []

    def fault(request: httpx.Request):
        calls.append(request)
        if failure == 'auth':
            return httpx.Response(401, json={'error': {'message': 'Fixture access denial'}})
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        payload = _response(packet).json()
        if failure == 'model':
            payload['model'] = 'wrong-model'
        else:
            payload.pop('usage')
        return httpx.Response(200, json=payload)

    with httpx.Client(transport=httpx.MockTransport(fault)) as client:
        with pytest.raises(ValueError, match=message):
            _run(directory, digest, client)
    assert len(calls) == 1
    evaluation = report(directory)
    assert message in evaluation['campaign_stop']
    assert evaluation['operations']['reserved_attempts'] == 1
    assert len(list((directory / 'receipts').glob('*.json'))) == 1


def test_exact_evidence_adjusted_f1_uses_only_recovered_formal_targets(inputs):
    evaluation = exact_report(inputs)
    assert evaluation['graph_f1']['f1'] == pytest.approx(0.9210526)
    assert evaluation['evidence_adjusted_f1'] == {
        'f1': pytest.approx(0.7979152656355077),
        'incomplete_recovered_proofs': 56,
        'penalty_units': pytest.approx(35.1858407079646),
        'weight_numerator': 71,
        'weight_denominator': 113,
        'proofs_completed_by_equivalence': 0,
    }
    assert evaluation['proof_population'] == {
        'true_positives_without_formal_targets': 38, 'unrecovered_formal_targets': 4,
    }
    assert evaluation['target_summary']['proof_completion'] == {
        'count': 11, 'targets': 71, 'rate': pytest.approx(11 / 71),
    }


def _with_graph_counts(inputs, tp, fp, fn):
    counts = GraphCounts(tp=tp, fp=fp, fn=fn)
    graph = inputs.evidence_quality.qualified_graph.model_copy(update={'counts': counts, 'f1': counts.f1})
    return inputs.model_copy(update={'evidence_quality': inputs.evidence_quality.model_copy(
        update={'qualified_graph': graph})})


def test_evidence_adjusted_f1_rewards_correct_predictions_and_counts_graph_errors_once(inputs):
    baseline = exact_report(inputs)['evidence_adjusted_f1']
    recovered = (*inputs.targets[:68], _target(68, 'incomplete'), *inputs.targets[69:])
    added = _with_graph_counts(inputs.model_copy(update={'targets': recovered}), 106, 10, 7)
    adjusted = exact_report(added)['evidence_adjusted_f1']
    assert adjusted['incomplete_recovered_proofs'] == 57
    assert adjusted['f1'] > baseline['f1']

    for counts in [(104, 10, 9), (105, 11, 8)]:
        evaluation = exact_report(_with_graph_counts(inputs, *counts))
        adjusted = evaluation['evidence_adjusted_f1']
        assert adjusted['incomplete_recovered_proofs'] == 56
        assert adjusted['penalty_units'] == baseline['penalty_units']
        assert adjusted['f1'] < baseline['f1']
        assert adjusted['f1'] <= evaluation['graph_f1']['f1']


@pytest.mark.parametrize('tp,fn', [(42, 71), (0, 113), (0, 0)])
def test_evidence_adjusted_f1_equals_graph_f1_without_recovered_incomplete_proofs(inputs, tp, fn):
    targets = tuple(_target(index, 'missing_relationship') for index in range(71)) if fn else ()
    evaluation = exact_report(_with_graph_counts(inputs.model_copy(update={'targets': targets}), tp, 0, fn))
    adjusted = evaluation['evidence_adjusted_f1']
    assert adjusted['incomplete_recovered_proofs'] == 0
    assert adjusted['penalty_units'] == 0
    assert evaluation['proof_population']['true_positives_without_formal_targets'] == tp
    assert evaluation['proof_population']['unrecovered_formal_targets'] == len(targets)
    assert adjusted['f1'] == evaluation['graph_f1']['f1']


def test_frozen_judge_reason_limit_matches_request_and_preserves_scoring(tmp_path, inputs):
    latest = tmp_path / 'assessment'
    digest = freeze(latest, inputs)

    def transport(request):
        messages = json.loads(request.content)['messages']
        assert '1,000 characters' in messages[0]['content']
        packet = json.loads(messages[1]['content'])
        response = _response(packet).json()
        judgment = _judgment(packet)
        expected_length = 1_001 if packet['relationship'][0] == 'Parent 12' else 1_000
        for decision in judgment['decisions']:
            decision['reason'] = 'Explanation'.ljust(expected_length, '.')
        response['choices'][0]['message']['content'] = json.dumps(judgment)
        return httpx.Response(200, json=response)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        _run(latest, digest, client)
    result = report(latest)
    accepted, rejected = result['targets'][11:13]
    assert accepted['status'] == 'judged'
    assert len(accepted['decisions'][0]['reason']) == 1_000
    assert accepted['semantic_members'] == ['M2']
    assert rejected['status'] == 'invalid_judgment'
    assert rejected['semantic_members'] == []
    assert len(json.loads(rejected['invalid_response'])['decisions'][0]['reason']) == 1_001


def test_fixed_targets_and_source_matched_request_boundary(tmp_path, inputs):
    directory = tmp_path / 'assessment'
    digest = freeze(directory, inputs)
    offline = report(directory)
    assert offline['state'] == 'pending'
    assert offline['graph_f1']['counts'] == {'tp': 105, 'fp': 10, 'fn': 8}
    assert offline['graph_f1']['f1'] == pytest.approx(0.9210526)
    assert offline['target_summary']['semantic_outcomes'] == {
        'unattempted': 56, 'no_eligible_comparison': 11, 'deterministic_delivery_failure': 4,
    }
    assert offline['target_summary']['multi_source_evidence_coverage'] == {
        'targets': 30, 'matched_target_equivalents': 0.5, 'mean': pytest.approx(1 / 60),
    }
    assert offline['target_summary']['evidence_support'] == {'count': 12, 'targets': 71, 'rate': pytest.approx(12 / 71)}
    assert offline['target_summary']['proof_completion']['count'] == 11
    assert offline['operations']['reserved_attempts'] == 0
    requests = []

    def transport(http_request):
        request = json.loads(http_request.content)
        requests.append(request)
        assert str(http_request.url) == 'https://api.deepseek.com/chat/completions'
        assert request['model'] == 'deepseek-v4-pro'
        assert request['max_tokens'] == 4000
        assert request['thinking'] == {'type': 'disabled'}
        assert request['response_format'] == {'type': 'json_object'}
        assert [message['role'] for message in request['messages']] == ['system', 'user']
        assertion = json.loads(request['messages'][1]['content'])
        assert set(assertion) == {'relationship', 'members', 'quotations', 'pairs',
                                  'occurrences', 'exact_context_pairs', 'context'}
        assert all(len(row) == 3 for row in assertion['quotations'])
        assert 'private source ID' not in request['messages'][1]['content']
        if len(requests) == 1:
            return httpx.Response(429, json={'error': {'message': 'mock rate limit'}})
        if len(requests) == 2:
            return _response(assertion, verdict='Uncertain')
        return _response(assertion)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        with ThreadPoolExecutor(max_workers=2) as workers:
            executions = [workers.submit(_run, directory, digest, client) for _ in range(2)]
            for execution in executions:
                execution.result(timeout=20)

    result = report(directory)
    assert len(requests) == 56
    assert result['state'] == 'complete_with_failures'
    assert result['graph_f1'] == offline['graph_f1']
    summary = result['target_summary']
    assert summary['semantic_outcomes'] == {
        'no_eligible_comparison': 11, 'provider_failed': 1, 'judged': 55, 'deterministic_delivery_failure': 4,
    }
    assert summary['pair_verdicts']['Uncertain'] == 1
    assert result['operations']['reserved_attempts'] == 56
    assert result['operations']['reserved_attempts_without_usage'] == 1
    assert Decimal(result['operations']['maximum_estimated_peak_usd']) == Decimal('1.77408')
    assert result['deterministic_baseline'] == offline['deterministic_baseline']


def test_semantic_metrics_keep_exact_credit_and_score_each_alternative(tmp_path, inputs):
    directory = tmp_path / 'assessment'
    digest = freeze(directory, inputs)

    def transport(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        subject = packet['relationship'][0]
        if subject == 'Parent 11':
            return _response(packet, verdict='old independent verdict')
        if subject == 'Parent 12':
            return _response(packet, verdict='Partially Equivalent')
        if subject == 'Parent 14':
            return _response(packet, verdict='Uncertain')
        if subject != 'Parent 13':
            return _response(packet)
        body = _response(packet).json()
        judgment = _judgment(packet)
        for decision in judgment['decisions']:
            if decision['member_id'] in {'M3', 'M5'}:
                decision.update(verdict='Not Equivalent', material_differences=['Different entry.'])
                for occurrence in decision['occurrences']:
                    occurrence['basis'] = 'insufficient'
        body['choices'][0]['message']['content'] = json.dumps(judgment)
        return httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        _run(directory, digest, client)

    result = report(directory)
    summary = result['target_summary']
    assert summary['evidence_support'] == {'count': 65, 'targets': 71, 'rate': pytest.approx(65 / 71)}
    assert summary['proof_completion'] == {'count': 38, 'targets': 71, 'rate': pytest.approx(38 / 71)}
    adjusted = result['evidence_adjusted_f1']
    assert adjusted['incomplete_recovered_proofs'] == 29
    assert adjusted['proofs_completed_by_equivalence'] == 27
    assert adjusted['penalty_units'] == pytest.approx(18.221238938053098)
    assert adjusted['f1'] == pytest.approx(0.8528914926499659)
    baseline = exact_report(inputs)
    assert result['graph_f1'] == baseline['graph_f1']
    assert result['proof_population'] == baseline['proof_population']
    recovered = summary['proof_completion']['count'] + adjusted['incomplete_recovered_proofs']
    assert recovered + result['proof_population']['unrecovered_formal_targets'] == summary['formal_targets'] == 71
    assert recovered + result['proof_population']['true_positives_without_formal_targets'] == result['graph_f1']['counts']['tp']
    assert baseline['evidence_adjusted_f1']['f1'] < adjusted['f1'] <= result['graph_f1']['f1']
    assert summary['multi_source_evidence_coverage'] == {
        'targets': 30, 'matched_target_equivalents': 13.5, 'mean': pytest.approx(13.5 / 30),
    }
    assert summary['pair_verdicts']['Partially Equivalent'] == 1
    exact_row, partial_row, alternative_row = result['targets'][11:14]
    assert exact_row['status'] == 'invalid_judgment'
    assert exact_row['routes'][0]['matched_members'] == ['M1']
    assert partial_row['routes'][0]['matched_members'] == []
    assert [route['matched_members'] for route in alternative_row['routes']] == [['M1'], ['M4']]
    assert [len(route['members']) for route in alternative_row['routes']] == [2, 3]
    assert not any(route['complete'] for route in alternative_row['routes'])


def test_interruption_spends_its_single_slot_on_continuation(tmp_path, inputs):
    directory = tmp_path / 'assessment'
    digest = freeze(directory, inputs)
    seen = []
    active_states = []

    def transport(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        seen.append(packet)
        if len(seen) == 1:
            raise KeyboardInterrupt
        if len(seen) == 2:
            active_states.append(report(directory)['target_summary']['semantic_outcomes'])
        return _response(packet)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        with pytest.raises(KeyboardInterrupt):
            _run(directory, digest, client)
        assert report(directory)['target_summary']['semantic_outcomes']['interrupted'] == 1
        with pytest.raises(ValueError, match='recorded approval reference'):
            _run(directory, digest, client, reference='different')
        _run(directory, digest, client)
    active, = active_states
    assert active['interrupted'] == active['awaiting_receipt'] == 1
    assert len(seen) == 56
    assert seen.count(seen[0]) == 1
    assert report(directory)['operations']['reserved_attempts'] == 56
    assert report(directory)['target_summary']['semantic_outcomes']['interrupted'] == 1


def test_price_digest_and_token_limits_block_dispatch(tmp_path, inputs):
    directory = tmp_path / 'assessment'
    digest = freeze(directory, inputs)
    calls = []

    def transport(request):
        calls.append(request)
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        return _response(packet, tokens=12_001)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        with pytest.raises(ValueError, match='exact approved digest'):
            _run(directory, 'wrong', client)
        with pytest.raises(ValueError, match='Provider pricing'):
            _run(directory, digest, client, rates=(Decimal('99'), RATES[1]))
        assert not calls
        for _ in range(2):
            with pytest.raises(ValueError, match='token usage exceeded'):
                _run(directory, digest, client)
    assert len(calls) == 1


def test_oversized_request_cannot_be_frozen(tmp_path, inputs):
    item = inputs.targets[12]
    large = Quotation(id='Q1', source='S1', text='é' * 6_500)
    targets = (*inputs.targets[:12], item.model_copy(update={'quotations': (large,)}), *inputs.targets[13:])
    with pytest.raises(ValueError, match='input-token envelope'):
        freeze(tmp_path / 'oversized', inputs.model_copy(update={'targets': targets}))


def test_compact_packet_can_fit_without_removing_approved_context(inputs):
    from private_client_graph.research.semantic_evidence.assessment import _input_envelope, _user_prompt
    from private_client_graph.research.semantic_evidence.judging import SYSTEM_PROMPT, judge_prompt_for_commitment

    item = inputs.targets[12]
    quotes = tuple(Quotation(id=f'Q{index}', source='S1', text=f'entry {index}') for index in range(1, 10))
    source = 'α' * 320 + ' '.join(quote.text for quote in quotes) + 'β' * 320
    item = item.model_copy(update={'quotations': quotes, 'occurrences': {
        quote.id: quotation_occurrences(source, quote.id, quote.text) for quote in quotes
    }})
    historic = judge_prompt_for_commitment('cc36c5937a6a77dfe17d7b28e4f05771998e25f69bd4733e407e72959c1a5f1b')
    assert _input_envelope(SYSTEM_PROMPT, item) <= 12_000 < _input_envelope(historic, item)
    assert _user_prompt(historic, item) == item.packet.model_dump_json()
    reconstructed = _expanded_mock_packet(json.loads(_user_prompt(SYSTEM_PROMPT, item)))
    reconstructed.pop('context')
    assert reconstructed == item.packet.model_dump(mode='json')


def _standalone_packet(edge, members, quotations):
    approved_sources = {member.source for member in members}
    return make_packet(edge, members, quotations, {
        quote.id: quotation_occurrences(quote.text, quote.id, quote.text)
        for quote in quotations if quote.source in approved_sources
    })


def test_mismatched_source_and_unsubmitted_pair_are_rejected():
    sources = [Source(id='original', title='hidden', text='Exact words'),
               Source(id='wrong', title='hidden', text='Another passage')]
    with pytest.raises(ValueError, match='attributed Source'):
        _verify_quotations({('wrong', 'Exact words')}, sources)

    packet = _standalone_packet(('Person', 'trustee_of', 'Trust'),
                         (Quotation(id='M1', source='S1', text='Effective on 1 June.'),),
                         (Quotation(id='Q1', source='S1', text='Effective in June.'),))
    judgment = _judgment(packet.model_dump(mode='json'))
    judgment['decisions'][0]['quotation_id'] = 'unsubmitted'
    with pytest.raises(ValueError, match='exactly once'):
        parse_judgment(packet, _model_response(judgment))


def _model_response(judgment: dict) -> ModelResponse:
    return ModelResponse(raw_response={'content': json.dumps(judgment),
                                       'response_metadata': {'finish_reason': 'stop'}})


@pytest.mark.parametrize('invalid', ['omitted', 'duplicate', 'equivalent with difference', 'partial without difference', 'old verdict'])
def test_pair_responses_are_bound_and_consistent(invalid):
    packet = _standalone_packet(('Person', 'trustee_of', 'Trust'),
                         (Quotation(id='M1', source='S1', text='Effective on 1 June.'),),
                         (Quotation(id='Q1', source='S1', text='Effective in June.'),))
    judgment = _judgment(packet.model_dump(mode='json'))
    decision, = judgment['decisions']
    if invalid == 'omitted':
        judgment['decisions'] = []
    elif invalid == 'duplicate':
        judgment['decisions'].append(decision)
    elif invalid == 'equivalent with difference':
        decision['material_differences'] = ['Missing appointment date.']
    elif invalid == 'partial without difference':
        decision['verdict'] = 'Partially Equivalent'
    else:
        decision['verdict'] = 'Supported'
    with pytest.raises(ValueError):
        parse_judgment(packet, _model_response(judgment))


@pytest.mark.parametrize('reference, actual, verdict, difference', [
    ('Nora is appointed effective 1 June 2040.', 'Nora is appointed effective 1 July 2040.',
     'Not Equivalent', 'The effective date is a month later.'),
    ('Nora serves only up to the 30 June 2040 cutoff.', 'Nora serves through July 2040.',
     'Not Equivalent', 'The actual quotation extends service past the stated cutoff.'),
    ('The signed deed appoints Nora.', 'The unsigned draft proposes appointing Nora.',
     'Not Equivalent', 'The attached text describes draft rather than operative authority.'),
    ('Jo is the parent of Lee.', 'Lee is the parent of Jo.',
     'Not Equivalent', 'The direction of the relationship is reversed.'),
    ('Nora is appointed effective 1 June 2040.', 'Nora is appointed.',
     'Partially Equivalent', 'The actual quotation omits the effective date.'),
    ('The signed deed appoints Nora.', 'It names Nora.',
     'Uncertain', 'The role and authority are unclear.'),
])
def test_material_differences_are_preserved_for_inspection(reference, actual, verdict, difference):
    edge = ('Jo', 'parent_of', 'Lee') if reference.startswith('Jo') else ('Nora', 'trustee_of', 'Trust')
    packet = _standalone_packet(edge,
                         (Quotation(id='M1', source='S1', text=reference),),
                         (Quotation(id='Q1', source='S1', text=actual),))
    judgment = _judgment(packet.model_dump(mode='json'), verdict)
    judgment['decisions'][0]['material_differences'] = [difference]
    decision, = parse_judgment(packet, _model_response(judgment)).decisions
    assert decision.verdict == verdict
    assert decision.material_differences == (difference,)


def test_plan_tampering_cannot_use_original_digest(tmp_path, inputs):
    directory = tmp_path / 'assessment'
    freeze(directory, inputs)
    path = directory / 'plan.json'
    path.write_bytes(path.read_bytes().replace(b'0.0', b'1.0', 1))
    with pytest.raises(ValueError, match='checksum mismatch'):
        open_plan(directory)


def test_old_independent_assessment_cannot_be_used_as_a_reuse_donor(tmp_path, inputs):
    donor = tmp_path / 'old'
    freeze(donor, inputs)
    path = donor / 'plan.json'
    payload = json.loads(path.read_text())
    payload['version'] = 'pcg-semantic-evidence-v1'
    raw = json.dumps(payload).encode()
    path.write_bytes(raw)
    (donor / 'plan-sha256.json').write_text(json.dumps(checksum(raw)))
    recipient = tmp_path / 'recipient'
    with pytest.raises(ValueError, match='pcg-semantic-evidence-equivalence'):
        freeze(recipient, inputs.model_copy(update={'extractor_run': 'a' * 32}), donors=(donor,))
    assert not recipient.exists()


def test_provider_access_failure_preserves_remaining_slots(tmp_path, inputs):
    directory = tmp_path / 'assessment'
    digest = freeze(directory, inputs)
    seen = []

    def transport(request):
        seen.append(request)
        return httpx.Response(401, json={'error': {'message': 'fixture access denied'}})

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        with pytest.raises(ValueError, match='access failed'):
            _run(directory, digest, client)
    assert len(seen) == 1
    assert report(directory)['target_summary']['semantic_outcomes']['provider_failed'] == 1
    assert report(directory)['operations']['reserved_attempts'] == 1


def test_reuse_binds_packet_source_target_and_keeps_invalid_in_comparison(tmp_path, inputs):
    donor, recipient = tmp_path / 'donor', tmp_path / 'recipient'
    donor_digest = freeze(donor, inputs)

    def original(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        if packet['relationship'][0] == 'Parent 15':
            return _response(packet, verdict='unsupported')
        return _response(packet)

    with httpx.Client(transport=httpx.MockTransport(original)) as client:
        _run(donor, donor_digest, client)
    original_summary = report(donor)['deterministic_baseline']

    source_item = inputs.targets[12]
    same_words_new_source = source_item.model_copy(update={'quotations': (
        source_item.quotations[0].model_copy(update={'source': 'S2'}),
    )})
    new_source_item = inputs.targets[17]
    changed_item = new_source_item.model_copy(update={'quotations': (
        Quotation(id='Q1', source='S1', text='A different attached excerpt.'),
    )})
    right_targets = list(inputs.targets)
    right_targets[12], right_targets[17] = same_words_new_source, changed_item
    right_targets[13] = _target(13, 'missing_relationship')
    right_targets[69] = _target(69, 'incomplete')
    other = inputs.model_copy(update={'extractor_run': 'a' * 32, 'targets': tuple(right_targets)})
    digest = freeze(recipient, other, donors=(donor,))
    plan, _, _ = open_plan(recipient)
    assert plan.max_calls == 4
    assert len(plan.reused) == 52
    assert not {inputs.targets[index].id for index in (12, 13, 15, 17, 69)} & plan.reused.keys()
    assert all(reuse.origin_run == inputs.extractor_run and reuse.origin_plan_sha256 == donor_digest
               for reuse in plan.reused.values())

    pending = compare(donor, recipient)
    assert pending['formal_targets'] == 71
    assert pending['paired_valid_targets'] == 52
    assert not pending['comparable'] and pending['transitions'] == []
    assert pending['right']['target_summary']['newly_completed_proofs'] > 0
    assert pending['right']['evidence_adjusted_f1'] == exact_report(other)['evidence_adjusted_f1']
    assert pending['right']['target_summary']['proof_completion']['count'] == 11

    packets = []

    def changed(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        packets.append(packet)
        if packet['relationship'][0] == 'Parent 12':
            return _response(packet, verdict='Partially Equivalent')
        return _response(packet)

    with httpx.Client(transport=httpx.MockTransport(changed)) as client:
        _run(recipient, digest, client)
    assert len(packets) == 4
    after = compare(donor, recipient)
    assert after['scope_note'] == report(donor)['scope_note']
    assert after['formal_targets'] == 71
    assert after['paired_valid_targets'] == 54
    for side in ('left', 'right'):
        summary = after[side]['target_summary']
        assert summary['evidence_support']['targets'] == summary['proof_completion']['targets'] == 71
        assert summary['multi_source_evidence_coverage']['targets'] == 30
    assert after['right']['operations']['reused_judgments'] == 52
    assert after['right']['operations']['reserved_attempts'] == 4
    assert after['left']['state'] == 'complete_with_failures'
    assert after['right']['state'] == 'complete'
    assert not after['comparable'] and after['transitions'] == []
    right_rows = {row['id']: row for row in report(recipient)['targets']}
    assert right_rows[inputs.targets[12].id]['decisions'][0]['verdict'] == 'Partially Equivalent'
    assert right_rows[inputs.targets[13].id]['status'] == 'deterministic_delivery_failure'
    assert report(recipient)['deterministic_baseline'] == original_summary


def test_only_compatible_completed_evaluations_expose_transitions(tmp_path, inputs):
    donor, recipient = tmp_path / 'donor', tmp_path / 'recipient'
    digest = freeze(donor, inputs)

    def equivalent(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        return _response(packet)

    with httpx.Client(transport=httpx.MockTransport(equivalent)) as client:
        _run(donor, digest, client)
    changed = inputs.targets[12]
    reworded = changed.quotations[0].model_copy(update={'text': 'The attachment gives no relationship.'})
    targets = (*inputs.targets[:12], changed.model_copy(update={'quotations': (reworded,)}), *inputs.targets[13:])
    other = inputs.model_copy(update={'extractor_run': 'a' * 32, 'targets': targets})
    baseline = exact_report(other)
    assert baseline['state'] == 'exact_only' and baseline['plan_sha256'] is None
    assert baseline['operations'] is None
    assert baseline['target_summary']['proof_completion']['count'] == 11
    mixed = compare_reports(report(donor), baseline)
    assert not mixed['comparable'] and mixed['transitions'] == []
    assert mixed['right']['evidence_adjusted_f1'] == baseline['evidence_adjusted_f1']
    assert mixed['left']['evidence_adjusted_f1']['f1'] >= baseline['evidence_adjusted_f1']['f1']

    retry_digest = freeze(recipient, other, donors=(donor,))
    assert not compare(donor, recipient)['comparable']

    def partial(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        return _response(packet, verdict='Partially Equivalent')

    with httpx.Client(transport=httpx.MockTransport(partial)) as client:
        _run(recipient, retry_digest, client)
    comparison = compare(donor, recipient)
    assert comparison['left']['state'] == comparison['right']['state'] == 'complete'
    assert comparison['comparable'] and len(comparison['transitions']) == 71
    assert comparison['left']['graph_f1'] == comparison['right']['graph_f1'] == baseline['graph_f1']
    assert comparison['transitions'][12]['changed_members'] == [{
        'member_id': 'M1', 'source_id': 'private source ID S1',
        'quotation': 'Parent 12 is a parent of Child 12.', 'left': 'semantic', 'right': 'unmatched',
    }]


def test_fully_reused_plan_can_report_without_paid_authority(tmp_path, inputs):
    donor, recipient = tmp_path / 'donor', tmp_path / 'recipient'
    digest = freeze(donor, inputs)

    def transport(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        return _response(packet)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        _run(donor, digest, client)
    freeze(recipient, inputs.model_copy(update={'extractor_run': 'a' * 32}), donors=(donor,))
    view = report(recipient)
    assert view['operations']['planned_attempts'] == view['operations']['reserved_attempts'] == 0
    assert view['operations']['reused_judgments'] == 56
    assert view['target_summary']['semantic_outcomes']['judged'] == 56


def test_private_workbench_semantic_evidence_is_read_only_on_loopback(tmp_path, inputs, monkeypatch):
    from fastapi.testclient import TestClient

    from private_client_graph.research.semantic_evidence import reporting
    from private_client_graph.workbench.api import create_app

    assessment = tmp_path / 'assessment'
    freeze(assessment, inputs)
    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.setenv('PCG_RESEARCH_ARTIFACTS', str(tmp_path))
    monkeypatch.setattr(reporting, 'find',
        lambda root, identity, *, supplementary=False, legacy_pair=False:
            assessment if identity == inputs.extractor_run else None)
    app = create_app()
    path = f'/api/research/v2/semantic-evidence/runs/{inputs.extractor_run}'
    with TestClient(app, client=('127.0.0.1', 1234)) as client:
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        assert len(response.json()['targets']) == 71
        assert response.json()['methodology'] == 'Ground-Truth-Aligned Evidence Evaluation'
        assert client.post(path).status_code == 405
        summary = client.get(f'{path}/summary').raise_for_status()
        assert summary.headers['cache-control'] == 'no-store'
        assert summary.json() == {key: response.json()[key] for key in (
            'run_id', 'plan_sha256', 'state', 'graph_f1', 'evidence_adjusted_f1', 'target_summary', 'operations',
            'proof_population',
        )}
    with TestClient(app, client=('192.0.2.1', 1234)) as client:
        assert client.get(path).status_code == 403


def test_workbench_returns_reliability_bounds_warnings_and_campaign_status(tmp_path, inputs, monkeypatch):
    from fastapi.testclient import TestClient

    from private_client_graph.workbench import semantic_evidence_api
    from private_client_graph.workbench.api import create_app

    report = exact_report(inputs)
    report.update({
        'reliability_policy': 'semantic-evidence-reliability-v1',
        'score_bounds': {
            'evidence_support': {'lower': 0.5, 'upper': 0.6, 'determinate': False},
            'proof_completion': {'lower': 0.4, 'upper': 0.4, 'determinate': True},
            'multi_source_coverage': {'lower': 0.2, 'upper': 0.3, 'determinate': False},
            'evidence_adjusted_f1': {'lower': 0.7, 'upper': 0.8, 'determinate': False},
        },
        'warnings': [{
            'comparison_id': 'pair-id', 'condition': 'fixture', 'status': 'recovered_exact_context_non_scoring',
            'message': 'A requested exact-context review was recovered.',
            'recovery': {'rule': 'exact-context-review-v1', 'receipt_sha256': 'receipt'},
        }],
        'campaign_stop': 'Provider endpoint is unavailable.',
    })
    comparison = {
        'methodology': report['methodology'], 'scope_note': report['scope_note'], 'evaluator': None,
        'formal_targets': 71, 'comparable': True, 'paired_valid_targets': 70,
        'left': report, 'right': report, 'transitions': [],
        'reliability_policy': 'semantic-evidence-reliability-v1',
        'paired_bounds': report['score_bounds'], 'campaign_stop': 'Provider endpoint is unavailable.',
    }
    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.setenv('PCG_RESEARCH_ARTIFACTS', str(tmp_path))
    monkeypatch.setattr(semantic_evidence_api, 'report_run',
        lambda root, run_id, *, supplementary=False, legacy_pair=False: report)
    monkeypatch.setattr(semantic_evidence_api, 'compare_reports', lambda left, right: comparison)
    app = create_app()
    base = '/api/research/v2/semantic-evidence'
    with TestClient(app, client=('127.0.0.1', 1234)) as client:
        full = client.get(f'{base}/runs/{inputs.extractor_run}').raise_for_status().json()
        summary = client.get(f'{base}/runs/{inputs.extractor_run}/summary').raise_for_status().json()
        paired = client.get(f'{base}/comparison?left=left&right=right').raise_for_status().json()

    assert full['score_bounds']['evidence_support']['upper'] == 0.6
    assert summary['reliability_policy'] == 'semantic-evidence-reliability-v1'
    assert summary['warnings'][0]['recovery']['receipt_sha256'] == 'receipt'
    assert paired['comparable'] and paired['campaign_stop'] == 'Provider endpoint is unavailable.'
    assert paired['reliability_policy'] == 'semantic-evidence-reliability-v1'
    assert paired['paired_bounds']['multi_source_coverage']['lower'] == 0.2


def test_two_assessments_share_the_task_ceiling(tmp_path, inputs):
    from private_client_graph.research.artifacts import BudgetExceeded
    from private_client_graph.research.live_accounting import task_state

    task_root = tmp_path / 'semantic-task'
    task_root.mkdir()
    task = initialize_task(task_root, 'Shared semantic budget')
    first, second = tmp_path / 'first', tmp_path / 'second'
    cap = 57
    first_digest = freeze(first, inputs, task_root=task_root, task_call_ceiling=cap)
    other = inputs.model_copy(update={'extractor_run': 'a' * 32})
    second_digest = freeze(second, other, task_root=task_root, task_call_ceiling=cap)
    requests = []

    def transport(request):
        requests.append(request)
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        return _response(packet)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        _run(first, first_digest, client)
        for _ in range(2):
            with pytest.raises(BudgetExceeded, match='Shared task allowance'):
                _run(second, second_digest, client)
    assert task_state(Path(task['ledger']))['used'] == len(requests) == cap
    assert report(first)['operations']['reserved_attempts'] == 56
    assert report(second)['operations']['reserved_attempts'] == 1


def test_in_flight_and_wrong_model_are_distinct(tmp_path, inputs):
    directory = tmp_path / 'assessment'
    digest = freeze(directory, inputs)
    calls = []

    def transport(request):
        if not calls:
            assert report(directory)['target_summary']['semantic_outcomes']['awaiting_receipt'] == 1
        calls.append(request)
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        result = _response(packet).json()
        return httpx.Response(200, json={**result, 'model': 'different-model'})

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        _run(directory, digest, client)

    result = report(directory)
    assert result['target_summary']['semantic_outcomes'] == {
        'invalid_judgment': 56, 'no_eligible_comparison': 11, 'deterministic_delivery_failure': 4,
    }
    assert result['operations']['known_estimated_peak_usd'] > 0
    first = result['targets'][11]
    assert first['error'] == 'Provider did not return the frozen judge model'
    assert first['invalid_response']


def test_judge_revision_difference_keeps_graph_and_individual_scores_without_evidence_deltas(inputs):
    completed = exact_report(inputs)
    completed['state'] = 'complete'
    archive = {**completed, 'run_id': 'a' * 32, 'evaluator': {
        **completed['evaluator'], 'prompt_sha256': 'cc36c5937a6a77dfe17d7b28e4f05771998e25f69bd4733e407e72959c1a5f1b',
    }}
    comparison = compare_reports(archive, completed)
    assert comparison['evaluator'] is None
    assert not comparison['comparable']
    assert comparison['transitions'] == []
    assert comparison['left']['graph_f1'] == archive['graph_f1']
    assert comparison['right']['evidence_adjusted_f1'] == completed['evidence_adjusted_f1']

    other_origin = {**archive, 'evaluator': {**archive['evaluator'], 'observation_origin': 'recorded'}}
    with pytest.raises(ValueError, match='same frozen target scope'):
        compare_reports(other_origin, completed)


def test_mismatched_scorer_and_frozen_reference_are_rejected(tmp_path, inputs):
    left, right = tmp_path / 'left', tmp_path / 'right'
    freeze(left, inputs)
    quality = inputs.evidence_quality.model_copy(update={'scoring_sha256': 'alternative'})
    other = inputs.model_copy(update={'extractor_run': 'a' * 32, 'evidence_quality': quality})
    freeze(right, other)
    with pytest.raises(ValueError, match='same frozen target scope'):
        compare(left, right)

    item = inputs.targets[12]
    altered = item.members[0].model_copy(update={'text': 'A different required quotation.'})
    targets = (*inputs.targets[:12], item.model_copy(update={'members': (altered, *item.members[1:])}), *inputs.targets[13:])
    other = inputs.model_copy(update={'extractor_run': 'c' * 32, 'targets': targets})
    freeze(tmp_path / 'other-reference', other)
    with pytest.raises(ValueError, match='same frozen target scope'):
        compare(left, tmp_path / 'other-reference')


def test_plan_is_retryable_on_interrupted_publication(tmp_path, inputs, monkeypatch):
    from private_client_graph.research.semantic_evidence import assessment

    directory = tmp_path / 'assessment'
    write = assessment.write_json_once

    def interrupt(path, value):
        if path.name == 'plan-sha256.json':
            raise KeyboardInterrupt
        write(path, value)

    with monkeypatch.context() as changes:
        changes.setattr(assessment, 'write_json_once', interrupt)
        with pytest.raises(KeyboardInterrupt):
            freeze(directory, inputs)
    assert not directory.exists()
    freeze(directory, inputs)


def test_sealed_receipts_detect_substitution(tmp_path, inputs):
    directory = tmp_path / 'assessment'
    digest = freeze(directory, inputs)

    def interrupt_after_one(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        if packet['relationship'][0] != 'Parent 11':
            raise KeyboardInterrupt
        return _response(packet)

    with httpx.Client(transport=httpx.MockTransport(interrupt_after_one)) as client:
        with pytest.raises(KeyboardInterrupt):
            _run(directory, digest, client)
    original = directory / 'receipts' / f'{inputs.targets[11].id}.json'
    original.write_bytes(original.read_bytes().replace(b'deepseek-v4-pro', b'changed-model'))
    with pytest.raises(ValueError, match='sealed completion'):
        report(directory)


def test_unsealed_response_and_missing_authority_block_resumption(tmp_path, inputs, monkeypatch):
    from private_client_graph.research.semantic_evidence import assessment

    directory = tmp_path / 'assessment'
    digest = freeze(directory, inputs)
    calls = []

    def transport(request):
        calls.append(request)
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        return _response(packet, tokens=12_001)

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        with monkeypatch.context() as changes:
            changes.setattr(assessment, 'finish_external_attempt', interrupt)
            with pytest.raises(KeyboardInterrupt):
                _run(directory, digest, client)
        with pytest.raises(ValueError, match='lacks its completion seal'):
            _run(directory, digest, client)
    assert len(calls) == 1
    assert report(directory)['target_summary']['semantic_outcomes']['interrupted'] == 1
    _, _, task = open_plan(directory)
    authorization, = (Path(task['ledger']) / 'authorizations').glob('*.json')
    authorization.unlink()
    with pytest.raises(ValueError, match='missing their retained authorization'):
        report(directory)
    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        with pytest.raises(ValueError, match='missing their retained authorization'):
            _run(directory, digest, client)
    assert len(calls) == 1


def test_task_registry_recovers_single_unpublished_identity(tmp_path, monkeypatch):
    from private_client_graph.research import live_accounting
    from private_client_graph.research.semantic_evidence import store

    write = live_accounting.write_json_once

    def interrupt(path, value):
        if path.name == 'live-task.json':
            raise KeyboardInterrupt
        write(path, value)

    with monkeypatch.context() as changes:
        changes.setattr(live_accounting, 'write_json_once', interrupt)
        with pytest.raises(KeyboardInterrupt):
            store.initialize(tmp_path)
    saved, = store.task_root(tmp_path).glob('task-ledgers/*/task.json')
    assert store.initialize(tmp_path) == json.loads(saved.read_text())
    assert store.initialize(tmp_path) == json.loads(saved.read_text())


def test_equivalence_packet_reserves_exact_matches_for_diagnostics_and_excludes_wrong_sources():
    actual = (
        Quotation(id='Q1', source='S1', text='Approved appointment.'),
        Quotation(id='Q2', source='S2', text='The appointment took effect on 1 June.'),
        Quotation(id='Q3', source='S3', text='The appointment took effect on 1 June.'),
    )
    required = (
        Quotation(id='M1', source='S1', text='Approved appointment.'),
        Quotation(id='M2', source='S2', text='Effective from the first of June.'),
    )
    packet = _standalone_packet(('Nora Vale', 'trustee_of', 'Hearth Trust'), required, actual)
    assert [(pair.member_id, pair.quotation_id) for pair in packet.pairs] == [('M2', 'Q2')]
    assert [quote.id for quote in packet.quotations] == ['Q1', 'Q2']
    assert [(pair.member_id, pair.quotation_id) for pair in packet.exact_context_pairs] == [('M1', 'Q1')]
    assert [member.id for member in packet.members] == ['M2']


def test_context_stays_inside_adjacent_blocks_and_character_limits():
    quote = 'Orla Vennick is the parent of the person named above.'
    source = (
        'Older unrelated block.\n\nPerson identified in this note: Leona Sedgewick\n\n'
        + quote
        + '\n\n' + 'R' * 500 + '\n\nSigned, Orla Vennick'
    )
    occurrence, = quotation_occurrences(source, 'Q1', quote)
    before, after = occurrence.spans
    assert before.text == 'Person identified in this note: Leona Sedgewick\n\n'
    assert after.text == '\n\n' + 'R' * 398
    for span in occurrence.spans:
        assert source[span.start:span.start + len(span.text)] == span.text

    split = 'Opening.\n\nFirst extract.\n\nLast extract.\n\nClosing.\n\nBeyond.'
    match, = quotation_occurrences(split, 'Q1', 'First extract.\n\nLast extract.')
    assert [span.text for span in match.spans] == ['Opening.\n\n', '\n\nClosing.']
    whitespace, = quotation_occurrences(split, 'Q1', '\nFirst extract.\n')
    assert [span.text for span in whitespace.spans] == ['Opening.\n', '\nLast extract.']


@pytest.mark.parametrize('reference', ['clause 2', 'clause “Escrow and delivery”', 'clause Escrow and delivery'])
def test_direct_clause_lookup_is_bounded_and_nonrecursive(reference):
    quote = f'The appointment only takes effect upon delivery under {reference}.'
    source = (quote + '\n\n### 2. Escrow and delivery\nOnly RELEASED constitutes delivery. See clause 3.'
              '\n\n### 3. Evidence\nThe release has occurred.')
    occurrence, = quotation_occurrences(source, 'Q1', quote)
    span, = [span for span in occurrence.spans if span.clause]
    assert span.clause == '2. Escrow and delivery'
    assert span.text == '### 2. Escrow and delivery\nOnly RELEASED constitutes delivery. See clause 3.\n\n'
    ambiguous, = quotation_occurrences(source + '\n\n### 2. Escrow and delivery\nConflicting rule.', 'Q1', quote)
    assert not any(span.clause for span in ambiguous.spans)
    vague, = quotation_occurrences(source + '\n\nDelivery is subject to the applicable conditions.', 'Q1',
                                   'Delivery is subject to the applicable conditions.')
    assert not any(span.clause for span in vague.spans)


def test_prose_reference_does_not_create_a_clause_heading():
    quote = 'Effective on delivery under clause 2.'
    source = quote + '\n\nClause 2 applies to this instrument: read it separately.'
    occurrence, = quotation_occurrences(source, 'Q1', quote)
    assert not any(span.clause for span in occurrence.spans)


def test_direct_clause_lookup_caps_at_400_characters_from_heading():
    quote = 'The appointment takes effect only on delivery under clause 2.'
    source = quote + '\n\n### 2. Delivery\n' + 'x' * 450 + 'Operative trigger.'
    occurrence, = quotation_occurrences(source, 'Q1', quote)
    span, = [span for span in occurrence.spans if span.clause]
    assert len(span.text) == 400
    assert 'Operative trigger' not in span.text


def test_repeated_occurrences_cannot_borrow_or_omit_another_occurrences_context():
    text = 'Orla Vennick is the parent of the person named above.'
    quote = Quotation(id='Q1', source='S1', text=text)
    reference = Quotation(id='M1', source='S1', text='Orla Vennick is the parent of Leona Sedgewick.')
    content = f'Leona Sedgewick\n\n{text}\n\nMara Trent\n\n{text}'
    occurrences = quotation_occurrences(content, quote.id, quote.text)
    packet = make_packet(('Orla Vennick', 'parent_of', 'Leona Sedgewick'), (reference,), (quote,),
                         {quote.id: occurrences})
    judgment = _judgment(packet.model_dump(mode='json'), 'Not Equivalent')
    first = {'id': 'Q1.1', 'basis': 'context_assisted',
             'citations': [{'span_id': 'Q1.1.before', 'text': 'Leona Sedgewick'}]}
    second = {'id': 'Q1.2', 'basis': 'qualified',
              'citations': [{'span_id': 'Q1.2.before', 'text': 'Mara Trent'}]}
    decision, = judgment['decisions']
    decision['occurrences'] = [first, second]
    assert parse_judgment(packet, _model_response(judgment)).decisions[0].verdict == 'Not Equivalent'
    decision['verdict'] = 'Equivalent'
    with pytest.raises(ValueError, match='all occurrences'):
        parse_judgment(packet, _model_response(judgment))
    decision['occurrences'] = [first]
    with pytest.raises(ValueError, match='exactly once'):
        parse_judgment(packet, _model_response(judgment))
    decision['occurrences'] = [first, {**first, 'id': 'Q1.2'}]
    with pytest.raises(ValueError, match='permitted Source span'):
        parse_judgment(packet, _model_response(judgment))

    agreeing_content = content.replace('Mara Trent', 'Leona Sedgewick')
    agreeing = quotation_occurrences(agreeing_content, quote.id, quote.text)
    agreeing_packet = make_packet(packet.relationship, (reference,), (quote,), {quote.id: agreeing})
    decision['occurrences'][1]['citations'] = [{'span_id': 'Q1.2.before', 'text': 'Leona Sedgewick'}]
    assert parse_judgment(agreeing_packet, _model_response(judgment)).decisions[0].verdict == 'Equivalent'
    decision['occurrences'][1]['citations'][0]['text'] = 'From the answer key'
    with pytest.raises(ValueError, match='unambiguous verbatim span'):
        parse_judgment(agreeing_packet, _model_response(judgment))


def test_existing_judge_request_records_exact_context_flag_without_changing_credit(tmp_path, inputs):
    item = inputs.targets[11]
    exact, = [quote for quote in item.quotations if quote.id == 'Q1']
    qualified = 'This appointment was superseded on 1 June.'
    source = f'{exact.text}\n\n{qualified}'
    item = item.model_copy(update={'occurrences': {
        **item.occurrences, exact.id: quotation_occurrences(source, exact.id, exact.text),
    }})
    targets = (*inputs.targets[:11], item, *inputs.targets[12:])
    altered = inputs.model_copy(update={'targets': targets})
    directory = tmp_path / 'assessment'
    digest = freeze(directory, altered)
    assert inputs.targets[0].packet is None

    def transport(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        if packet['relationship'][0] != 'Parent 11':
            return _response(packet, verdict='Uncertain')
        body = _response(packet, verdict='Uncertain').json()
        judgment = _judgment(packet, 'Uncertain')
        exact_review, = judgment['exact_context_reviews']
        exact_review['flags'] = [{
            'occurrence_id': 'Q1.1', 'reason': 'The attached appointment was superseded.',
            'citation': {'span_id': 'Q1.1.after', 'text': qualified},
        }]
        body['choices'][0]['message']['content'] = json.dumps(judgment)
        return httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        _run(directory, digest, client)
    result = report(directory)
    exact_only, mixed = result['targets'][0], result['targets'][11]
    assert result['operations']['planned_attempts'] == result['operations']['reserved_attempts'] == 56
    assert exact_only['exact_matches'] and 'exact_context_reviews' not in exact_only
    assert mixed['routes'][0]['matched_members'] == ['M1']
    assert mixed['exact_context_reviews'][0]['flags'][0]['span']['text'] == qualified
    assert mixed['exact_context_reviews'][0]['flags'][0]['span']['start'] == source.index(qualified)
    assert mixed['context_occurrences']['Q1'][0]['start'] == 0
    assert result['target_summary']['proof_completion']['count'] == 11


def test_invalid_exact_diagnostic_leaves_equivalence_outcome_intact(inputs):
    item = inputs.targets[11]
    packet = item.packet
    judgment = _judgment(packet.model_dump(mode='json'))
    judgment['exact_context_reviews'][0]['flags'] = [{
        'occurrence_id': 'Q1.1', 'reason': 'A qualification was reported.',
        'citation': {'span_id': 'Q1.1.after', 'text': 'Unsubmitted qualification'},
    }]
    result = parse_judgment(packet, _model_response(judgment))
    assert result.decisions[0].verdict == 'Equivalent'
    assert result.exact_context_reviews == ()


def test_contextual_matches_update_only_approved_members_and_complete_routes(tmp_path, inputs):
    parent = 'Orla Vennick is the parent of the person named above.'
    named = 'Person identified in this note: Leona Sedgewick'
    identification = f'{named}\n\n{parent}'
    child = 'Leona Sedgewick is my child.'
    signed = f'{child}\n\n' + 'A separate paragraph. ' * 8 + '\n\nSigned, Orla Vennick'
    case_a = _context_case('DB000', ('Orla Vennick', 'parent_of', 'Leona Sedgewick'),
                           [(('f7j4s', identification),), (('y3c6v', signed),)],
                           {('f7j4s', parent), ('y3c6v', child)}, {'f7j4s': identification, 'y3c6v': signed})

    appointment = ('Maren Voss exercises the appointment power and appoints Tamsin Kell in place of '
                   'Darren Brell in the Second Seat of the Wrenhollow Settlement, '
                   'effective only upon delivery under clause 2.')
    trigger = 'That entry, when permitted by the escrow controls, is the sole act of delivery.'
    instrument = f'{appointment}\n\n### 2. Escrow and delivery\nOnly Perrin Saye may enter RELEASED for OC-517. {trigger}'
    release = 'OC-517 · RELEASED by Perrin Saye at 12:20 BST.'
    hold = 'OC-517 · HOLD through the evaluation cutoff.'
    edge = ('Tamsin Kell', 'trustee_of', 'Wrenhollow Settlement')
    route = (('LX6R', instrument), ('MP2Z', release))
    case_b = _context_case('A0', edge, [route], {('LX6R', appointment)}, dict(route))
    delivery_only = _context_case('A1', edge, [route], {('LX6R', trigger)}, dict(route))
    held_route = (('LX6R', instrument), ('MP2Z', hold))
    held = _context_case('A2', ('Darren Brell', 'trustee_of', 'Wrenhollow Settlement'),
                         [held_route], {('LX6R', appointment)}, dict(held_route))

    targets = list(inputs.targets)
    for index, context_case in ((12, case_b), (14, delivery_only), (15, held), (40, case_a)):
        targets[index] = context_case
    cases = inputs.model_copy(update={'targets': tuple(targets)})
    baseline = exact_report(cases)
    directory = tmp_path / 'contextual'
    digest = freeze(directory, cases)

    def transport(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        body = _response(packet, verdict='Uncertain').json()
        judgment = _judgment(packet, 'Uncertain')
        packet = _expanded_mock_packet(packet)
        for decision in judgment['decisions']:
            if packet['relationship'][0] == 'Orla Vennick' and decision['quotation_id'] == 'Q1':
                _context_match(decision, 'Q1.1.before', named)
                second_quote, = [q for q in packet['quotations'] if q['id'] == 'Q2']
                assert second_quote['text'] == child
                assert 'Signed, Orla Vennick' not in str(packet['occurrences']['Q2'])
            elif packet['relationship'][0] == 'Tamsin Kell':
                assert len(packet['pairs']) == 1
                occurrence, = packet['occurrences']['Q1']
                if any(span['clause'] for span in occurrence['spans']):
                    _context_match(decision, 'Q1.1.clause', trigger)
                else:
                    decision.update(verdict='Partially Equivalent', material_differences=['The appointment is omitted.'])
            elif packet['relationship'][0] == 'Darren Brell':
                assert len(packet['pairs']) == 1
                assert all(quote['source'] == 'S1' for quote in packet['quotations'])
        body['choices'][0]['message']['content'] = json.dumps(judgment)
        return httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        _run(directory, digest, client)
    result = report(directory)
    assert result['state'] == 'complete'
    rows = {row['condition']: row for row in result['targets']}
    assert [route['complete'] for route in rows['DB000']['routes']] == [True, False]
    assert rows['DB000']['context_findings'][0]['span']['text'] == named
    assert rows['A0']['routes'] == [{'members': ['M1', 'M2'], 'matched_members': ['M1'], 'complete': False}]
    assert rows['A0']['context_findings'][0]['span']['text'] == trigger
    assert rows['A1']['decisions'][0]['verdict'] == 'Partially Equivalent'
    assert rows['A1']['semantic_members'] == rows['A2']['semantic_members'] == []
    assert result['target_summary']['evidence_support']['count'] == baseline['target_summary']['evidence_support']['count'] + 2
    assert result['target_summary']['proof_completion']['count'] == baseline['target_summary']['proof_completion']['count'] + 1
    assert result['target_summary']['multi_source_evidence_coverage']['matched_target_equivalents'] == 1
    assert result['evidence_adjusted_f1']['incomplete_recovered_proofs'] == 55
    assert result['graph_f1'] == baseline['graph_f1']


def _context_case(condition, edge, routes, attachments, sources):
    proof = ProofMatch(edge, all(len({source for source, _ in route}) > 1 for route in routes), True,
                       tuple(ProofRouteMatch(route, frozenset()) for route in routes))
    return build_assessment_item('scorer fixture', condition, attachments,
                          [Source(id=source_id, title='Fixture Source', text=text)
                           for source_id, text in sources.items()], proof, has_graph=True, include_commitments=True)


def _context_match(decision, span_id, cited):
    occurrence, = decision['occurrences']
    occurrence.update(basis='context_assisted', citations=[{'span_id': span_id, 'text': cited}])
    decision['verdict'] = 'Equivalent'


def test_additive_evidence_reuses_inherited_pair_despite_earlier_sort_order(tmp_path, inputs):
    target = inputs.targets[12]
    approved = target.members[0].text
    inherited = target.quotations[0].text
    added = 'A newly attached quotation.'
    original_source = f'{approved}\n\n{inherited}\n\n{added}'
    source_id = 'original Source'
    control = _context_case(target.condition, target.edge, (((source_id, approved), ('second', 'Second.')),),
                            {(source_id, inherited)}, {source_id: original_source, 'second': 'Second.'})
    treatment = _context_case(target.condition, target.edge, (((source_id, approved), ('second', 'Second.')),),
                              {(source_id, inherited), (source_id, added)},
                              {source_id: original_source, 'second': 'Second.'})
    control = control.model_copy(update={'id': target.id})
    treatment = treatment.model_copy(update={'id': target.id})

    def isolated(item, run_id):
        targets = tuple(item if row.id == target.id else row for row in inputs.targets)
        return inputs.model_copy(update={'extractor_run': run_id, 'targets': targets})

    first, second = tmp_path / 'control', tmp_path / 'treatment'
    seen = []

    def provider(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        if packet['relationship'][0] == target.edge[0]:
            seen.append([quote['text'] for quote in _expanded_mock_packet(packet)['quotations']])
        return _response(packet)

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        _run(first, freeze(first, isolated(control, 'b' * 32), version=PAIR_EVIDENCE_CONTRACT), client)
        assert seen == [[inherited]]
        seen.clear()
        digest = freeze(second, isolated(treatment, 'a' * 32), donors=(first,), version=PAIR_EVIDENCE_CONTRACT)
        pending = report(second)
        row = next(row for row in pending['targets'] if row['id'] == target.id)
        assert pending['state'] == 'pending'
        assert row['semantic_members'] == [treatment.members[0].id]
        assert [entry['status'] for entry in row['assessments']].count('unattempted') == 1
        assert pending['target_summary']['proof_completion'] == report(first)['target_summary']['proof_completion']
        _run(second, digest, client)
    assert seen == [[added]]
    row = next(row for row in report(second)['targets'] if row['id'] == target.id)
    assert row['semantic_members'] == [treatment.members[0].id]
    assert len(row['decisions']) == 2
    paired = compare(first, second)
    transition = next(row for row in paired['transitions'] if row['id'] == target.id)
    assert paired['comparable'] and transition['changed_members'] == []


@pytest.mark.parametrize('changed', ['source_identity', 'source_commitment', 'context', 'prompt', 'contract', 'reference'])
def test_pair_reuse_requires_compatible_material_inputs(tmp_path, inputs, monkeypatch, changed):
    from private_client_graph.research.semantic_evidence import assessment
    from private_client_graph.research.semantic_evidence.judging import judge_prompt_for_commitment

    first, second = tmp_path / 'first', tmp_path / 'second'
    version = LEGACY_EVIDENCE_CONTRACT if changed == 'contract' else PAIR_EVIDENCE_CONTRACT
    digest = freeze(first, inputs, version=version)
    with httpx.Client(transport=httpx.MockTransport(lambda request: _response(
            json.loads(json.loads(request.content)['messages'][1]['content'])))) as client:
        _run(first, digest, client)

    target = inputs.targets[12]
    updates = {}
    if changed == 'source_identity':
        updates = {'source_ids': {**target.source_ids, 'S1': 'Different Source'}}
    elif changed == 'source_commitment':
        updates = {'source_commitments': {**target.source_commitments, 'S1': 'f' * 64}}
    elif changed == 'context':
        quotation = target.quotations[0]
        updates = {'occurrences': {quotation.id: quotation_occurrences(
            'Additional context.\n\n' + quotation.text, quotation.id, quotation.text)}}
    elif changed == 'prompt':
        previous = judge_prompt_for_commitment('cc36c5937a6a77dfe17d7b28e4f05771998e25f69bd4733e407e72959c1a5f1b')
        monkeypatch.setattr(assessment, 'SYSTEM_PROMPT', previous)
    quality = inputs.evidence_quality
    if changed == 'reference':
        quality = quality.model_copy(update={'qualified_reference_sha256': 'f' * 64})
    revised = inputs.model_copy(update={
        'extractor_run': 'c' * 32, 'evidence_quality': quality,
        'targets': (*inputs.targets[:12], target.model_copy(update=updates), *inputs.targets[13:]),
    })
    freeze(second, revised, donors=(first,), version=PAIR_EVIDENCE_CONTRACT)
    evaluation = report(second)
    row = next(row for row in evaluation['targets'] if row['id'] == target.id)
    assert row['status'] == 'unattempted' and row['semantic_members'] == []
    assert 'reuse' not in row['assessments'][0]
    if changed in ('source_identity', 'source_commitment', 'context'):
        assert evaluation['operations']['planned_attempts'] == 1
    else:
        assert not evaluation['operations']['reused_judgments']


def test_pair_key_commits_judge_model_and_settings(tmp_path, inputs):
    directory = tmp_path / 'plan'
    freeze(directory, inputs, version=PAIR_EVIDENCE_CONTRACT)
    plan, _, _ = open_plan(directory)
    for changes in ({'model': 'different-judge'}, {'temperature': 1}, {'timeout_seconds': 120}):
        alternative = type(plan).model_validate({
            **plan.model_dump(mode='python'), 'settings': plan.settings.model_copy(update=changes),
        })
        assert {item.id for item in alternative.eligible}.isdisjoint(item.id for item in plan.eligible)


def test_singleton_partition_preserves_exact_credit_and_valid_siblings(tmp_path, inputs):
    target = inputs.targets[11]
    approved = target.members[1].text
    exact = target.members[0].text
    warning = 'This entry was subsequently disputed.'
    valid = 'This register identifies Child 11.'
    invalid = 'This line does not identify any child.'
    oversized = 'é' * 6_000
    source = f'{approved}\n\n{valid}\n\n{invalid}\n\n{valid}\n\n{oversized}'
    partial_proof = ProofMatch(target.edge, True, True, (ProofRouteMatch(
        (('note', exact), ('register', approved)), frozenset({('note', exact)})),))
    item = build_assessment_item(target.family, target.condition, {
        ('note', exact), ('register', valid), ('register', invalid), ('register', oversized),
    }, [Source(id='note', title='Note', text=f'{exact}\n\n{warning}'),
        Source(id='register', title='Register', text=source)],
        partial_proof, has_graph=True, include_commitments=True).model_copy(update={'id': target.id})
    revised = inputs.model_copy(update={'targets': (*inputs.targets[:11], item, *inputs.targets[12:])})
    directory, reversed_directory = tmp_path / 'pairs', tmp_path / 'permuted'
    digest = freeze(directory, revised, version=PAIR_EVIDENCE_CONTRACT)
    freeze(reversed_directory, revised.model_copy(update={
        'extractor_run': 'c' * 32, 'targets': tuple(reversed(revised.targets)),
    }), version=PAIR_EVIDENCE_CONTRACT)
    assert list(open_plan(directory)[0].request_sha256.items()) == list(
        open_plan(reversed_directory)[0].request_sha256.items())
    cases_dispatched = []

    def provider(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        body = _response(packet).json()
        if packet['relationship'][0] != target.edge[0]:
            return httpx.Response(200, json=body)
        expanded = _expanded_mock_packet(packet)
        quote, = expanded['quotations']
        cases_dispatched.append(quote['text'])
        assert len(expanded['pairs']) + len(expanded['exact_context_pairs']) == 1
        judgment = _judgment(packet)
        if quote['text'] == valid:
            occurrences = expanded['occurrences']['Q1']
            assert occurrences == [occurrence.model_dump(mode='json')
                                   for occurrence in quotation_occurrences(source, 'Q1', valid)]
        elif quote['text'] == invalid:
            judgment['decisions'][0]['occurrences'][0].update(
                basis='context_assisted', citations=[{'span_id': 'Q1.1.before', 'text': 'fabricated citation'}])
        elif quote['text'] == exact:
            judgment['exact_context_reviews'][0]['flags'] = [{
                'occurrence_id': 'Q1.1', 'reason': 'The Source records a subsequent dispute.',
                'citation': {'span_id': 'Q1.1.after', 'text': warning},
            }]
        body['choices'][0]['message']['content'] = json.dumps(judgment)
        return httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        _run(directory, digest, client)

    evaluation = report(directory)
    assert evaluation['state'] == 'complete_with_failures'
    assert set(cases_dispatched) == {exact, valid, invalid}
    row = next(row for row in evaluation['targets'] if row['id'] == target.id)
    assert row['routes'] == [{'members': ['M1', 'M2'], 'matched_members': ['M1', 'M2'], 'complete': True}]
    flag, = row['exact_context_reviews'][0]['flags']
    assert flag['span']['text'] == warning
    assert {outcome['status'] for outcome in row['assessments']} == {
        'judged', 'invalid_judgment', 'request_over_limit',
    }
    assert evaluation['operations']['completed_attempts'] == evaluation['operations']['reserved_attempts']
    assert not compare(directory, reversed_directory)['comparable']

    slot = next(outcome for outcome in row['assessments'] if outcome['status'] == 'judged'
                and not outcome['exact_context'])
    retained = directory / 'receipts' / f"{slot['id']}.json"
    retained.write_text(retained.read_text() + '\n')
    with pytest.raises(ValueError, match='sealed completion'):
        report(directory)


def test_pair_scoring_never_combines_partial_alternatives(tmp_path, inputs):
    directory = tmp_path / 'alternatives'
    digest = freeze(directory, inputs, version=PAIR_EVIDENCE_CONTRACT)

    def provider(request):
        packet = json.loads(json.loads(request.content)['messages'][1]['content'])
        member = _expanded_mock_packet(packet)['members'][0]['text']
        return _response(packet, verdict='Equivalent' if member in (
            inputs.targets[13].members[0].text, inputs.targets[13].members[3].text,
        ) else 'Uncertain')

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        _run(directory, digest, client)
    row = next(row for row in report(directory)['targets'] if row['id'] == inputs.targets[13].id)
    assert row['semantic_members'] == ['M1', 'M4']
    assert [(route['matched_members'], route['complete']) for route in row['routes']] == [
        (['M1'], False), (['M4'], False),
    ]


def test_v4_and_snapshot_reporting_agree_with_the_same_sealed_pairs_and_weight(tmp_path, inputs):
    from private_client_graph.research.semantic_evidence.assessment import (
        Plan, ReusedJudgment, read_receipt, reservation_snapshot,
    )
    from private_client_graph.research.semantic_evidence.inputs import SnapshotPopulation
    from private_client_graph.research.semantic_evidence.reporting import project_sealed_pairs, snapshot_exact_report

    snapshot = inputs.model_copy(update={
        'population': SnapshotPopulation(scoring_contract='pcg-v5-scoring-v1', formal_targets=71,
                                         multi_source_targets=30, expected_relationships=113),
        'targets': tuple(item.model_copy(update={
            'multi_source_qualification': 'qualified' if item.baseline.joint_only else 'single_source_alternative',
        }) for item in inputs.targets),
    })
    for key in ('target_summary', 'graph_f1', 'evidence_adjusted_f1'):
        assert exact_report(inputs)[key] == snapshot_exact_report(snapshot)[key]

    directory = tmp_path / 'v4'
    digest = freeze(directory, inputs, version=PAIR_EVIDENCE_CONTRACT, reliability_policy=RELIABILITY_POLICY,
                    task_call_ceiling=100)
    with httpx.Client(transport=httpx.MockTransport(lambda request: _response(
            json.loads(json.loads(request.content)['messages'][1]['content'])))) as client:
        _run(directory, digest, client)
    plan, _, task = open_plan(directory)
    reservations = reservation_snapshot(plan, digest, task)
    sealed = {}
    for item in plan.comparisons:
        receipt = read_receipt(directory, plan, item, reservations)
        assert receipt is not None
        sealed[item.id] = ReusedJudgment(origin_run=inputs.extractor_run, origin_plan_sha256=digest,
            origin_receipt_sha256=checksum((directory / 'receipts' / f'{item.id}.json').read_bytes()),
            receipt=receipt)
    projected = Plan.model_validate({**plan.model_dump(), 'inputs': snapshot})
    v4 = report(directory)
    v5 = project_sealed_pairs(projected, sealed)
    for key in ('target_summary', 'graph_f1', 'evidence_adjusted_f1', 'score_bounds'):
        assert v4[key] == v5[key]
    assert v4['targets'][13]['routes'] == v5['targets'][13]['routes']
