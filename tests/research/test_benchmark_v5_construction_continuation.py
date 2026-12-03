from pathlib import Path

import pytest

from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case, verify_case
from private_client_graph.research.benchmark_v5.construction_continuation import prepare, run, verify
from private_client_graph.research.benchmark_v5.contracts import Limits, preferred_qualification
from private_client_graph.research.benchmark_v5.storage import read_record

from test_benchmark_v5_case import DocumentaryProvider, request
from test_benchmark_v5_objective_case import answer, utility


def _original(root: Path):
    root.mkdir(mode=0o700)
    profile = preferred_qualification().model_copy(update={'max_sources': 1})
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
        return baseline(packet)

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
        if packet.stage == 'coordinate':
            coordinator.append(payload)
            if len(coordinator) == 1:
                assert set(payload) == {'sources', 'cutoff', 'ontology', 'matter', 'commissioning', 'feedback'}
                assert 'PRIVATE_UTILITY_SECRET' not in str(payload)
                assert '[name]' in payload['sources'][0]['text']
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
