import json
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest

from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case, verify_case
from private_client_graph.research.benchmark_v5.construction_continuation import prepare, run, verify
from private_client_graph.research.benchmark_v5.contracts import Limits, preferred_qualification
from private_client_graph.research.benchmark_v5.evidence_resources import CaseOpenRouter
from private_client_graph.research.benchmark_v5 import retained_qualification
from private_client_graph.research.benchmark_v5.storage import LiveAuthority, read_record
from private_client_graph.research.live_accounting import initialize_task, task_state

from test_benchmark_v5_case import DocumentaryProvider, request
from test_benchmark_v5_objective_case import answer, utility


AUDIT_AREAS = ('realism_and_purpose', 'chronology_and_coherence', 'participant_knowledge',
               'completeness', 'documentary_expression', 'benchmark_utility')


def _audit(sources, findings):
    return answer(inspected_sources=[source['id'] for source in sources], findings=findings,
                  checks=[{'area': area, 'verdict': 'concern' if area == 'completeness' else 'no_concern_observed',
                           'observation': 'Inspected the Source and its dated brief.'} for area in AUDIT_AREAS])


def _paired_reply(output):
    for ruling in output['rulings']:
        ruling['alternatives'] = [
            {'members': [{'citation': citation, 'contribution': contribution}
                         for citation, contribution in zip(route['members'], route['contributions'], strict=True)]}
            for route in ruling['alternatives']
        ]
    return output


def _original(root: Path, *, paired=False):
    root.mkdir(mode=0o700)
    profile = preferred_qualification().model_copy(update={
        'max_sources': 1, 'adjudication_contract': 'pcg-v5-passage-contributions-v1' if paired else None,
    })
    plan = preflight_case(request(qualification=profile, coordination={'decisions_per_revision': 6},
        criteria=[{'unit': 'formal_targets', 'minimum': 1}],
        limits={'attempts': 60, 'repairs': 0, 'max_usd': 20,
                'total_input_tokens': 2_000_000, 'total_output_tokens': 1_000_000}))
    identity = submit_case(root, plan, request_key='original')
    baseline = DocumentaryProvider()

    def provider(packet):
        if packet.stage == 'author':
            return answer(title='Appointment', text='Marta Bell is trustee of Alder Trust. Signed [name].')
        if packet.stage == 'search_plan':
            return answer(terms=[])
        if packet.stage == 'utility':
            return answer(**{**utility().output, 'documentary_realism': 'concern', 'rationale': 'PRIVATE_UTILITY_SECRET'})
        if packet.stage == 'coordinate':
            return answer(action='stop', rationale='No qualifying independent construction review.')
        response = baseline(packet)
        if paired and packet.stage == 'adjudicate':
            _paired_reply(response.output)
        return response

    result = continue_case(root, identity, provider)
    assert result.disposition == 'admitted' and result.objective_outcome.status == 'incomplete'
    assert verify_case(root, identity) == result
    return identity, result


def test_continuation_discovers_then_verifies_defect_and_requalifies_the_changed_history(tmp_path):
    history, destination = tmp_path / 'donor', tmp_path / 'continuation'
    identity, original = _original(history)
    plan = prepare(history, identity, original, Limits(attempts=60, max_usd=20, repairs=1,
                   total_input_tokens=2_000_000, total_output_tokens=1_000_000))
    baseline = DocumentaryProvider()
    calls = []
    coordinator = []
    holder = {
        'source_id': 'deed', 'reason': 'Unfinished signature in the filing.',
        'basis': [{'source_id': 'deed', 'quote': 'Signed [name].'}],
    }

    def provider(packet):
        calls.append(packet.stage)
        payload = packet.payload
        if packet.stage == 'audit_construction':
            assert set(payload) == {'sources', 'cutoff', 'ontology', 'matter'}
            assert 'coverage_reflection' not in payload['matter']
            assert 'PRIVATE_UTILITY_SECRET' not in str(payload)
            assert '[name]' in payload['sources'][0]['text']
            return _audit(payload['sources'], [holder])
        if packet.stage == 'coordinate':
            coordinator.append(payload)
            if len(coordinator) == 1:
                assert payload['construction_audit']['findings'] == [holder]
                return answer(action='investigate', rationale='Locate the unfinished signature.', terms=['[name]'])
            if len(coordinator) == 2:
                assert payload['feedback']['status'] == 'investigated'
                assert payload['utility']['rationale'] == 'PRIVATE_UTILITY_SECRET'
                return answer(action='repair', rationale='Propose a repair before independent verification.')
            if len(coordinator) == 3:
                assert payload['feedback']['status'] == 'rejected'
                return answer(action='verify', rationale='Ask whether this is an unfinished filing.', findings=[holder])
            if len(coordinator) == 4:
                assert payload['feedback']['status'] == 'verified'
                return answer(action='repair', rationale='Rewrite only the independently verified filing.')
            assert '[name]' not in payload['sources'][0]['text']
            return answer(action='accept', rationale='The corrected document is complete and fit to qualify.')
        if packet.stage == 'verify_construction':
            assert packet.route.family == 'google'
            assert set(payload) == {'sources', 'cutoff', 'ontology', 'findings'}
            assert 'PRIVATE_UTILITY_SECRET' not in str(payload)
            return answer(findings=[{**holder, 'decision': 'confirmed', 'author_instruction':
                                     'Complete the signature using the local brief.'}])
        if packet.stage == 'author':
            assert payload['prior_version']['text'].endswith('Signed [name].')
            assert payload['documentary_defect'] == 'Complete the signature using the local brief.'
        if packet.stage == 'review':
            assert set(payload) == {'sources', 'cutoff', 'ontology'}
            assert '[name]' not in str(payload)
        if packet.stage == 'utility':
            assert '[name]' not in str(payload)
            return utility()
        if packet.stage == 'search_plan':
            return answer(terms=[])
        assert packet.stage != 'design'
        return baseline(packet)

    result = run(destination, history, plan, 'recover-quality', provider)
    assert result['completed'] and result['disposition'] == 'qualified_revision'
    assert calls.count('review') == 5 and calls.count('verify_construction') == 1
    assert calls.count('utility') == 1
    assert len(result['reference']['proofs']) == 1
    assert not (destination / 'v5-admissions').exists()
    assert read_record(history / 'v5-cases' / identity / 'result.json') == original.model_dump(mode='json')
    assert verify(destination, history, result['id']) == result
    assert run(destination, history, plan, 'recover-quality', lambda _: pytest.fail('Paid slot reissued')) == result


def test_continuation_refuses_mismatched_provider_free_donor_verification(tmp_path):
    history = tmp_path / 'donor'
    identity, original = _original(history)
    with pytest.raises(ValueError, match='Historical provider-free verification'):
        prepare(history, identity, original.model_copy(update={'reason': 'incompatible'}), Limits())


def test_unconfirmed_finding_cannot_modify_a_frozen_matter(tmp_path):
    history, destination = tmp_path / 'donor', tmp_path / 'continuation'
    identity, original = _original(history)
    plan = prepare(history, identity, original, Limits(attempts=60, max_usd=20, repairs=1,
                   total_input_tokens=2_000_000, total_output_tokens=1_000_000))
    finding = {'source_id': 'deed', 'reason': 'The counterparty remains unnamed.', 'basis': [
        {'source_id': 'deed', 'quote': 'Marta Bell is trustee of Alder Trust.'}]}
    decisions = []

    def provider(packet):
        if packet.stage == 'audit_construction':
            return _audit(packet.payload['sources'], [finding])
        if packet.stage == 'verify_construction':
            return answer(findings=[{**finding, 'decision': 'not_confirmed'}])
        assert packet.stage == 'coordinate'
        decisions.append(packet.payload)
        if len(decisions) == 1:
            return answer(action='verify', findings=[finding], rationale='Check whether the uncertainty is a defect.')
        if len(decisions) == 2:
            assert not packet.payload['verified_repair_sources']
            return answer(action='repair', targets=['deed'], rationale='Try a rewrite anyway.')
        assert packet.payload['feedback']['status'] == 'rejected'
        return answer(action='stop', rationale='The verifier did not establish a construction defect.')

    result = run(destination, history, plan, 'no-manufactured-defect', provider)
    assert result['disposition'] == 'stopped_without_revision'
    assert result['panels'] == []
    assert not result['completed'] and result['reference'] is None
    assert verify(destination, history, result['id']) == result


@pytest.mark.parametrize(('handoff', 'retained_failure', 'paired'), [
    (False, False, False), (True, False, False), (True, True, False), (True, True, True),
])
def test_full_continuation_uses_wire_validation_and_live_reservations(tmp_path, monkeypatch, handoff, retained_failure, paired):
    history, destination = tmp_path / 'donor', tmp_path / 'continuation'
    identity, original = _original(history, paired=paired)
    destination.mkdir(mode=0o700)
    task = initialize_task(destination, 'HTTP-only continuation fixture')
    limits = Limits.model_validate({
        'attempts': 103 if handoff else 95, 'repairs': 1, 'max_usd': '45' if handoff else '20',
        'total_input_tokens': (103 if handoff else 95) * 65_536,
        'total_output_tokens': 1_200_000 if handoff else 1_000_000,
        'input_context': {}, 'native_construction': handoff,
        'construction_handoff': 'pcg-v5-construction-handoff-v1' if handoff else None,
        'tool_execution': {'stages': ['author', 'review'], 'model_turns': 2, 'tool_actions': 2,
                           'input_tokens': 131072, 'output_tokens': 16384},
    })
    plan = prepare(history, identity, original, limits)
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=limits.attempts, approval_reference='HTTP fixture')
    provider = CaseOpenRouter('offline-only')
    affected = {'source_id': 'deed', 'reason': 'Unfinished attestation.',
                'basis': [{'source_id': 'deed', 'quote': 'Signed [name].'}]}
    revised_text = 'Marta Bell is trustee of Alder Trust.'
    calls = []
    decisions = 0
    reviews = 0
    quote_recovered = False

    def response_for(title, payload, body):
        nonlocal decisions, reviews, quote_recovered
        if title == 'DocumentaryAudit':
            assert not {'commissioning', 'reference', 'utility'} & set(payload)
            assert '[name]' in payload['sources'][0]['text']
            return _audit(payload['sources'], [affected]).output
        if title == 'ConstructionDecision':
            decisions += 1
            if decisions == 1:
                assert payload['utility']['rationale'] == 'PRIVATE_UTILITY_SECRET'
                assert payload['construction_audit']['findings'] == [affected]
                assert 'evidence_alternatives' not in payload and 'disputes' not in payload
                assert payload['assessment_artifacts']['proofs']['entry_count'] == 1
                return {'action': 'inspect_assessment', 'rationale': 'Inspect the approved proof route.',
                        'assessment_read': {'artifact': 'proofs', 'index': 0}}
            if decisions == 2:
                assert payload['feedback']['entry']['alternatives'][0]['members'][0]['quote'] == revised_text
                return {'action': 'repair', 'rationale': 'Request repair ahead of independent verification.'}
            if decisions == 3:
                assert payload['feedback']['status'] == 'rejected'
                return {'action': 'verify', 'rationale': 'Verify construction independently.', 'findings': [affected]}
            if decisions == 4:
                assert payload['verified_repair_sources'] == ['deed']
                return {'action': 'repair', 'rationale': 'Repair only the independently confirmed Source.'}
            assert payload['utility']['documentary_realism'] == 'adequate'
            return {'action': 'accept', 'rationale': 'The corrected document has a complete, natural filing.'}
        if title == 'ConstructionVerification':
            assert set(payload) == {'sources', 'cutoff', 'ontology', 'findings'}
            assert body['provider']['only'] == ['google-ai-studio']
            return {'findings': [{**affected, 'decision': 'confirmed', 'author_instruction': 'Complete the attestation.'}]}
        if title == 'DocumentaryText':
            assert payload['prior_version']['text'].endswith('Signed [name].')
            assert set(payload) == {'participant', 'date', 'purpose', 'known_facts', 'received',
                                    'prior_version', 'documentary_defect'}
            if handoff:
                assert body['model'] == 'openai/gpt-5.5' and body['max_tokens'] == 8192
                assert 'paraphrase that preserves the defect' in body['messages'][0]['content']
            return {'title': 'Appointment'}  # Force an authorized author correction.
        if title == 'AgentTurn' and 'participant' in payload['original_input']:
            return {'reflection': 'Supply the missing document body.', 'action': {
                'tool': 'restore_structure', 'artifact_json': json.dumps({'title': 'Appointment', 'text': revised_text})}}
        if title == 'AgentTurn':
            assert set(payload['original_input']) == {'sources', 'cutoff', 'ontology'}
            quote_recovered = True
            return {'reflection': 'Use the exact Source body.', 'action': {'tool': 'correct_quotations', 'edits': [{
                'path': ['relationships', 0, 'routes', 0, 'members', 0],
                'selection': {'source_id': 'deed', 'start': 0, 'end': len(revised_text)},
            }]}}
        if title == 'SearchTerms':
            return {'terms': ['trustee']}
        if title == 'BenchmarkUtility':
            assert set(payload) == {'sources', 'cutoff', 'ontology', 'objective', 'inventory'}
            return utility().output
        if title == 'Triage':
            assert body['response_format']['type'] == 'json_schema'
            return {'reason': 'No impact on the reference.', 'dispositions': [
                {'issue_id': row['id'], 'decision': 'immaterial', 'reason': 'The appointment resolves the operative role.'}
                for row in payload['issues']]}
        stage = {'ReviewerResponse': 'review', 'Adjudication': 'adjudicate'}[title]
        output = DocumentaryProvider()(SimpleNamespace(stage=stage, payload=payload)).output
        if stage == 'review':
            assert set(payload) == {'sources', 'cutoff', 'ontology'} and payload['sources'][0]['text'] == revised_text
            reviews += 1
            if reviews == 1:
                output['relationships'][0]['routes'][0]['members'][0]['quote'] = 'Marta Bell is the trustee.'
                output['unresolved'] = ['The filing does not say who received the copy.']
        else:
            assert body['reasoning']['effort'] == 'low'
            if retained_failure:
                output['rulings'][0]['single_source_check'] = 'complete_no_alternative'
            if paired:
                assert 'PassageContribution' in body['response_format']['json_schema']['schema']['$defs']
                return _paired_reply(output)
        return output

    def send(url, **options):
        body = options['json']
        wire = json.loads(body['messages'][1]['content'])
        if 'tools' in body:
            title = 'ConstructionDecision'
        elif 'required_json_schema' in wire:
            title = wire['required_json_schema']['title']
        else:
            native = body['response_format']['json_schema']
            if 'reflection' in native['schema']['properties']:
                title = 'AgentTurn'
            else:
                title = {'pcg_case_author': 'DocumentaryText', 'pcg_case_review': 'ReviewerResponse',
                         'pcg_case_adjudicate': 'Adjudication', 'pcg_case_triage': 'Triage',
                         'pcg_case_audit_construction': 'DocumentaryAudit',
                         'pcg_case_verify_construction': 'ConstructionVerification'}[native['name']]
        calls.append(title)
        assert task_state(Path(task['ledger']))['used'] == len(calls)
        reply = response_for(title, wire['documentary_input'], body)
        message = {'content': json.dumps(reply)}
        finish = 'stop'
        if 'tools' in body:
            action = reply.pop('action')
            name = {'repair': 'repair_sources', 'verify': 'verify_construction'}.get(action, action)
            args = reply.pop('assessment_read', {})
            if action == 'repair':
                args['targets'] = ['deed']
            message = {'tool_calls': [{'id': f'fixture-{len(calls)}', 'type': 'function', 'function': {
                'name': name, 'arguments': json.dumps({**args, **reply})}}]}
            finish = 'tool_calls'
        return httpx2.Response(200, json={'model': body['model'], 'provider': body['provider']['only'][0],
            'choices': [{'finish_reason': finish, 'message': message}],
            'usage': {'prompt_tokens': 1500, 'completion_tokens': 500, 'cost': '0.005'}},
            request=httpx2.Request('POST', url))

    monkeypatch.setattr(httpx2, 'post', send)
    result = run(destination, history, plan, 'full-wire-path', provider, authority=authority)
    if retained_failure:
        assert result['disposition'] == 'failed'
        assert 'A found single-Source proof must appear as an approved alternative' == result['reason']
        assert quote_recovered and reviews == 5
        assert 'Triage' not in calls and 'BenchmarkUtility' not in calls
        assert verify(destination, history, result['id']) == result
        _complete_retained_failure(tmp_path, monkeypatch, history, destination, result, response_for)
        return
    assert result['disposition'] == 'qualified_revision' and result['completed'], result.get('reason')
    assert quote_recovered and calls.count('AgentTurn') == 2 and reviews == 5
    assert {'Adjudication', 'Triage', 'BenchmarkUtility'} <= set(calls)
    assert result['attempts'] == len(calls)
    assert sum(name.endswith('.context.json') for name in result['receipt_digests']) == len(calls)
    assert verify(destination, history, result['id']) == result


def _complete_retained_failure(tmp_path, monkeypatch, history, donor, result, response_for):
    root = tmp_path / 'retained-qualification'
    root.mkdir(mode=0o700)
    task = initialize_task(root, 'Two-call retained qualification fixture')
    plan = retained_qualification.prepare(history, donor, result['id'], result)
    assert plan.limits.attempts == 2
    assert str(plan.limits.max_usd) == '0.282624'
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=2, approval_reference='HTTP fixture')
    calls = []

    def send(url, **options):
        body = options['json']
        wire = json.loads(body['messages'][1]['content'])
        label = ('BenchmarkUtility' if 'required_json_schema' in wire
                 else body['response_format']['json_schema']['name'])
        title, maximum = {'BenchmarkUtility': ('BenchmarkUtility', 8192),
                          'pcg_case_triage': ('Triage', 16384)}[label]
        assert body['max_tokens'] == maximum and body['provider']['only'] == ['google-ai-studio']
        calls.append(title)
        assert task_state(Path(task['ledger']))['used'] == len(calls)
        reply = response_for(title, wire['documentary_input'], body)
        return httpx2.Response(200, json={'model': body['model'], 'provider': 'Google AI Studio',
            'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(reply)}}],
            'usage': {'prompt_tokens': 1500, 'completion_tokens': 500, 'cost': '0.005'}},
            request=httpx2.Request('POST', url))

    monkeypatch.setattr(httpx2, 'post', send)
    recovered = retained_qualification.run(root, history, donor, plan, 'retained', CaseOpenRouter('offline'),
                                           authority=authority)
    assert recovered['completed'] and recovered['triage'] == 'qualified'
    assert calls == ['Triage', 'BenchmarkUtility']
    assert recovered['reference']['proofs'][0]['multi_source'] == 'single_source_alternative'
    assert recovered['projection_commitment'] == plan.projection_commitment
    assert str(recovered['reported_usd']) == '0.010'
    assert retained_qualification.verify(root, history, donor, recovered['id']) == recovered
    original = donor / 'v5-construction-continuation' / result['id']
    assert read_record(original / 'result.json') == result
    receipt = original / 'attempts' / 'r1-adjudicate-tier-1.result.json'
    assert read_record(receipt)['response']['output']['rulings'][0]['single_source_check'] == 'complete_no_alternative'
    receipt.write_bytes(receipt.read_bytes() + b' ')
    with pytest.raises(ValueError, match='committed inventory'):
        retained_qualification.run(root, history, donor, plan, 'altered', CaseOpenRouter('offline'), authority=authority)
    assert calls == ['Triage', 'BenchmarkUtility']
