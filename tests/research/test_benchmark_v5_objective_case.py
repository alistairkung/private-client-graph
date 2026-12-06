from pathlib import Path

import pytest
import yaml

from private_client_graph.research.benchmark_v5.__main__ import RequestLoader
from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case, verify_case
from private_client_graph.research.benchmark_v5.contracts import CaseRequest, preferred_qualification
from private_client_graph.research.benchmark_v5.providers import ProviderResponse
from private_client_graph.research.fixtures import ROOT

from test_benchmark_v5_case import DocumentaryProvider, request


def commission(tmp_path: Path, *, repairs=1, purpose='relationship_coverage', targets=1):
    profile = preferred_qualification().model_copy(update={'max_sources': 2})
    plan = preflight_case(request(
        objective=purpose, qualification=profile, coordination={},
        criteria=[{'unit': 'sources', 'minimum': 1}, {'unit': 'formal_targets', 'minimum': targets}],
        limits={'repairs': repairs, 'attempts': 60, 'max_usd': 20,
                'total_input_tokens': 2_000_000, 'total_output_tokens': 1_000_000},
    ))
    return submit_case(tmp_path, plan, request_key='objective')


def answer(**output):
    return ProviderResponse(output=output)


def utility():
    return answer(documentary_realism='adequate', natural_evidence='adequate', ontology_fit='adequate',
                  history_independence='not_assessed', portfolio_contribution='adequate',
                  rationale='The dated appointment tests the source relationship directly.')


def test_reflection_repairs_authored_documents_before_the_first_blind_packet(tmp_path):
    profile = preferred_qualification().model_copy(update={'max_sources': 2})
    plan = preflight_case(request(qualification=profile, coordination={'reflection': {}},
        limits={'repairs': 0, 'attempts': 60, 'max_usd': 20, 'total_input_tokens': 2_000_000,
                'total_output_tokens': 1_000_000}))
    identity = submit_case(tmp_path, plan, request_key='proactive-reflection')
    baseline = DocumentaryProvider()
    turns = []
    authored = []

    def provider(packet):
        if packet.stage == 'design':
            original = baseline(packet).output
            followup = {'id': 'letter', 'participant': 'File clerk', 'date': '2025-01-02',
                        'purpose': 'Confirm receipt', 'known_facts': ['The trustees filed the deed.'],
                        'received': ['deed']}
            return answer(**{**original, 'sources': [*original['sources'], followup]})
        if packet.stage == 'author':
            authored.append(packet.payload)
            if packet.payload['participant'] == 'Trustees' and 'documentary_defect' not in packet.payload:
                return answer(title='Appointment', text='Marta Bell is trustee of Alder Trust. Signed [name].')
            if packet.payload['participant'] == 'File clerk':
                return answer(title='Receipt', text='Received one copy of the signed deed.')
        if packet.stage == 'reflect':
            turns.append(packet.payload)
            assert packet.payload['matter']['sources'][1]['received'] == ['deed']
            assert not ({'reference', 'utility', 'reviews'} & set(packet.payload))
            if len(turns) == 1:
                assert '[name]' in packet.payload['sources'][0]['text']
                return answer(action='inspect', rationale='Examine the signature.',
                              read={'tool': 'read_source', 'source_id': 'deed', 'offset': 0})
            if len(turns) == 2:
                assert '[name]' in packet.payload['feedback']['text']
                return answer(action='repair', rationale='Resolve unfinished material.',
                              findings=[{'source_id': 'missing', 'reason': 'Unfinished signature.'}])
            if len(turns) == 3:
                assert packet.payload['feedback']['status'] == 'rejected'
                return answer(action='repair', rationale='Resolve unfinished material.',
                              findings=[{'source_id': 'deed', 'reason': 'Unfinished signature.'}])
            assert '[name]' not in packet.payload['sources'][0]['text']
            return answer(action='accept', rationale='The completed record has no unfinished signature.')
        if packet.stage == 'review':
            assert set(packet.payload) == {'sources', 'cutoff', 'ontology'}
            assert '[name]' not in str(packet.payload)
        if packet.stage == 'search_plan':
            return answer(terms=[])
        if packet.stage == 'utility':
            return utility()
        if packet.stage == 'coordinate':
            return answer(action='accept', rationale='The revised record is coherent and purposeful.')
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert result.objective_outcome.status == 'completed'
    assert result.admission.revision == 0
    assert len(authored) == 4
    assert authored[2]['prior_version']['text'].endswith('Signed [name].')
    assert '[name]' not in str(authored[3]['received'])
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize(('restricted', 'message'), [
    ({'attempts': 195}, 'Insufficient authorization'),
    ({'max_usd': '19.525631'}, 'Insufficient authorization'),
    ({'total_output_tokens': 1318911}, 'Insufficient token authorization'),
])
def test_exploratory_completion_envelope_protects_both_rounds(tmp_path, restricted, message):
    tmp_path.chmod(0o700)
    path = ROOT / 'research/protocols/benchmark-v5-feasibility/exploratory-completion-cost.yml'
    data = yaml.load(path.read_text(), Loader=RequestLoader)
    data['limits'].update(restricted)
    identity = submit_case(tmp_path, preflight_case(CaseRequest.model_validate(data)), request_key='short-reserve')

    def provider(packet):
        pytest.fail(f'No dispatch is permitted for an underfunded full path: {packet.stage}')

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'limits_reached' and message in result.reason
    assert result.attempts == 0
    assert verify_case(tmp_path, identity) == result


def test_v5_completes_only_after_qualification_criteria_and_independent_utility(tmp_path):
    identity = commission(tmp_path)
    calls = []
    baseline = DocumentaryProvider()

    def provider(packet):
        calls.append(packet.stage)
        if packet.stage == 'search_plan':
            return answer(terms=['Marta Bell'])
        if packet.stage == 'utility':
            assert set(packet.payload) == {'sources', 'cutoff', 'ontology', 'objective', 'inventory'}
            return utility()
        if packet.stage == 'adjudicate':
            assert packet.route.output_limit == 32768
            assert packet.response_mode == 'json_schema'
        assert packet.stage != 'coordinate'
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert result.objective_outcome.status == 'completed'
    assert result.objective_outcome.utility.documentary_realism == 'adequate'
    assert calls.count('review') == 5
    assert verify_case(tmp_path, identity) == result


def test_unresolved_documentary_ambiguity_allows_investigation_but_not_a_rewrite(tmp_path):
    identity = commission(tmp_path)
    baseline = DocumentaryProvider()
    decisions = []

    def provider(packet):
        if packet.stage == 'search_plan':
            return answer(terms=[])
        if packet.stage == 'review':
            base = baseline(packet).output
            return answer(**{**base, 'unresolved': ['An unnamed relative is described as brother-in-law.',
                                                    'The deed permits grandchildren and identifies none.']})
        if packet.stage == 'triage':
            return answer(reason='The frozen record leaves both questions open.', dispositions=[
                {'issue_id': issue['id'], 'decision': 'unresolved', 'reason': 'No documentary confirmation.'}
                for issue in packet.payload['issues']])
        if packet.stage == 'utility':
            return utility()
        if packet.stage == 'coordinate':
            decisions.append(packet.payload)
            if len(decisions) == 1:
                return answer(action='repair', rationale='Resolve the missing identities.')
            if len(decisions) == 2:
                assert packet.payload['feedback']['status'] == 'rejected'
                return answer(action='investigate', terms=['Alder Trust'], rationale='Check frozen Sources.')
            assert packet.payload['feedback']['status'] == 'investigated'
            return answer(action='stop', rationale='Further construction would manufacture certainty.')
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert len(decisions) == 3
    assert result.disposition == 'diagnostic_only'
    assert result.objective_outcome.status == 'incomplete'
    assert len(result.panels) == 1 and result.admission is None
    assert verify_case(tmp_path, identity) == result


def test_independent_documentary_defect_can_trigger_a_fresh_blind_revision(tmp_path):
    identity = commission(tmp_path)
    baseline = DocumentaryProvider()
    panels = []
    revisions = []

    def provider(packet):
        if packet.stage == 'search_plan':
            return answer(terms=[])
        if packet.stage == 'author':
            if 'documentary_defect' in packet.payload:
                assert set(packet.payload) == {'participant', 'date', 'purpose', 'known_facts', 'received',
                                               'documentary_defect', 'prior_version'}
                assert packet.payload['documentary_defect'] == 'The filed copy needs its signing date.'
                assert packet.payload['prior_version']['text'] == 'Marta Bell is trustee of Alder Trust.'
                revisions.append(1)
                old = baseline(packet).output
                return answer(**{**old, 'text': old['text'] + ' Signed 1 January 2025.'})
            return baseline(packet)
        if packet.stage == 'review':
            assert set(packet.payload) == {'sources', 'cutoff', 'ontology'}
            panels.append(packet.payload['sources'])
            old = baseline(packet).output
            return answer(**{**old, 'contradictions': [] if revisions else ['The signing date is missing.']})
        if packet.stage == 'triage':
            return answer(reason='Independently observed filing defect.',
                          defective_source='deed', defect='The filed copy needs its signing date.',
                          documentary_basis=[{'source_id': 'deed', 'quote': 'Marta Bell is trustee of Alder Trust.'}],
                          dispositions=[{'issue_id': issue['id'], 'decision': 'construction_defect',
                                         'reason': 'Missing signing date in this copy.'}
                                        for issue in packet.payload['issues']])
        if packet.stage == 'utility':
            return utility()
        if packet.stage == 'coordinate':
            return answer(action='repair', rationale='Restore the documented signing date.')
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert len(panels) == 10 and panels[:5] == [panels[0]] * 5 and panels[5:] == [panels[5]] * 5
    assert panels[0] != panels[5]
    assert len(revisions) == 1
    assert result.admission.revision == 1 and result.objective_outcome.status == 'completed'
    assert result.objective_outcome.qualification_rounds == 2
    receipt_dir = tmp_path / 'v5-cases' / identity / 'attempts'
    assert (receipt_dir / 'r0-coordinate-1.revision-capacity.json').exists()
    assert (receipt_dir / 'r0.qualification.json').exists()
    assert (receipt_dir / 'r1.qualification.json').exists()
    assert verify_case(tmp_path, identity) == result


def test_scientific_admission_does_not_satisfy_a_missing_criterion(tmp_path):
    identity = commission(tmp_path, targets=2)
    baseline = DocumentaryProvider()

    def provider(packet):
        if packet.stage == 'search_plan':
            return answer(terms=[])
        if packet.stage == 'utility':
            return utility()
        if packet.stage == 'coordinate':
            assert packet.payload['criteria'][1]['met'] is False
            return answer(action='stop', rationale='Adding proof merely to reach the count would be artificial.')
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert result.objective_outcome.status == 'incomplete'
    assert result.objective_outcome.scientific_admission and not result.objective_outcome.criteria_met
    assert verify_case(tmp_path, identity) == result


def test_deliberately_commissioned_negative_control_can_complete_with_an_empty_graph(tmp_path):
    identity = commission(tmp_path, repairs=0, purpose='negative_control', targets=0)
    baseline = DocumentaryProvider()

    def provider(packet):
        if packet.stage == 'search_plan':
            return answer(terms=[])
        if packet.stage == 'review':
            return answer(relationships=[], unresolved=[], contradictions=[])
        if packet.stage == 'adjudicate':
            return answer(rulings=[], inspected_sources=['deed'])
        if packet.stage == 'utility':
            assert packet.payload['objective'] == 'negative_control'
            return utility()
        assert packet.stage != 'coordinate'
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.objective_outcome.status == 'completed'
    assert not result.admission.reference.graph_edges
    assert verify_case(tmp_path, identity) == result


def test_aggregate_token_authority_protects_requalification_before_dispatch(tmp_path):
    plan = preflight_case(request(
        qualification=preferred_qualification(), coordination={},
        limits={'repairs': 1, 'attempts': 100, 'max_usd': 20,
                'total_input_tokens': 1, 'total_output_tokens': 1_000_000}))
    identity = submit_case(tmp_path, plan, request_key='bounded')
    result = continue_case(tmp_path, identity, lambda _: pytest.fail('Dispatched without aggregate authority'))
    assert result.disposition == 'limits_reached' and result.attempts == 0
    assert result.objective_outcome.status == 'incomplete'
    assert verify_case(tmp_path, identity) == result


def test_qualified_extension_adds_one_local_source_without_rewriting_original_sources(tmp_path):
    profile = preferred_qualification().model_copy(update={'max_sources': 2})
    plan = preflight_case(request(
        qualification=profile, coordination={'allow_source_extension': True},
        criteria=[{'unit': 'sources', 'minimum': 2}],
        limits={'repairs': 1, 'attempts': 60, 'max_usd': 20,
                'total_input_tokens': 2_000_000, 'total_output_tokens': 1_000_000},
    ))
    identity = submit_case(tmp_path, plan, request_key='extension')
    baseline = DocumentaryProvider()
    receipts = []

    def provider(packet):
        if packet.stage == 'search_plan':
            return answer(terms=[])
        if packet.stage == 'utility':
            if len(packet.payload['sources']) == 1:
                return utility().model_copy(update={'output': {
                    **utility().output, 'documentary_realism': 'concern',
                    'extension_reason': 'The recorded appointment lacks the ordinary delivery record.',
                    'extension_basis': [{'source_id': 'deed', 'quote': 'Marta Bell is trustee of Alder Trust.'}],
                }})
            return utility()
        if packet.stage == 'coordinate':
            return answer(action='extend', rationale='Add the ordinary independently identified delivery record.')
        if packet.stage == 'extension':
            assert set(packet.payload) == {'matter', 'documentary_need', 'basis'}
            return answer(id='dispatch', participant='File clerk', date='2025-01-02', purpose='Record delivery',
                          known_facts=['The trustees sent the signed copy.'], received=['deed'])
        if packet.stage == 'author' and packet.payload['participant'] == 'File clerk':
            assert set(packet.payload) == {'participant', 'date', 'purpose', 'known_facts', 'received'}
            return answer(title='Delivery confirmation', text='Received the signed copy on 2 January.')
        if packet.stage == 'review':
            assert set(packet.payload) == {'sources', 'cutoff', 'ontology'}
            receipts.append(packet.payload['sources'])
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.objective_outcome.status == 'completed'
    assert result.admission.revision == 1 and len(receipts) == 10
    assert receipts[0][0] == receipts[5][0]
    assert [doc['id'] for doc in receipts[5]] == ['deed', 'dispatch']
    assert verify_case(tmp_path, identity) == result


def test_resume_reuses_a_retained_coordination_decision(tmp_path, monkeypatch):
    from private_client_graph.research.benchmark_v5.storage import Journal

    class Interrupted(BaseException):
        pass

    identity = commission(tmp_path, targets=2)
    baseline = DocumentaryProvider()
    retain = Journal.retain

    def interrupt_after_decision(journal, name, value):
        retain(journal, name, value)
        if name == 'r0-coordinate-1.decision.json':
            raise Interrupted()

    def provider(packet):
        if packet.stage == 'search_plan':
            return answer(terms=[])
        if packet.stage == 'utility':
            return utility()
        if packet.stage == 'coordinate':
            return answer(action='stop', rationale='The coherent record contains one proof target.')
        return baseline(packet)

    with monkeypatch.context() as patch:
        patch.setattr(Journal, 'retain', interrupt_after_decision)
        with pytest.raises(Interrupted):
            continue_case(tmp_path, identity, provider)

    result = continue_case(tmp_path, identity, lambda _: pytest.fail('A sealed slot was reissued'))
    assert result.disposition == 'admitted'
    assert result.objective_outcome.status == 'incomplete'
    assert verify_case(tmp_path, identity) == result


def test_unchanged_repair_never_resamples_the_blind_panel(tmp_path):
    identity = commission(tmp_path)
    baseline = DocumentaryProvider()
    reviews = 0

    def provider(packet):
        nonlocal reviews
        if packet.stage == 'search_plan':
            return answer(terms=[])
        if packet.stage == 'review':
            reviews += 1
            prior = baseline(packet).output
            return answer(**{**prior, 'contradictions': ['The same filed copy lacks its signing date.']})
        if packet.stage == 'triage':
            return answer(reason='Independently observed defect.', defective_source='deed',
                          defect='The filed copy needs its signing date.',
                          documentary_basis=[{'source_id': 'deed', 'quote': 'Marta Bell is trustee of Alder Trust.'}],
                          dispositions=[{'issue_id': row['id'], 'decision': 'construction_defect',
                                         'reason': 'The copy has no signing date.'} for row in packet.payload['issues']])
        if packet.stage == 'utility':
            return utility()
        if packet.stage == 'coordinate':
            return answer(action='repair', rationale='Ask the author to restore the date.')
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert reviews == 5
    assert result.disposition == 'diagnostic_only'
    assert result.objective_outcome.qualification_rounds == 1
    assert 'unchanged' in result.objective_outcome.reason
    assert verify_case(tmp_path, identity) == result


def test_standalone_native_case_projects_single_source_classification_and_completes(tmp_path):
    from private_client_graph.research.benchmark_v5.providers import construction_route

    profile = preferred_qualification().model_copy(update={'designer': construction_route(), 'max_sources': 1})
    plan = preflight_case(request(qualification=profile, coordination={'reflection': {'draft_repairs': 0}},
        criteria=[{'unit': 'formal_targets', 'minimum': 1}],
        limits={'repairs': 0, 'attempts': 60, 'max_usd': 20, 'total_input_tokens': 2_000_000,
                'total_output_tokens': 1_000_000, 'native_construction': True,
                'construction_handoff': 'pcg-v5-construction-handoff-v1'}))
    identity = submit_case(tmp_path, plan, request_key='standalone-native-projection')
    baseline = DocumentaryProvider()
    stages = []

    def provider(packet):
        stages.append(packet.stage)
        if packet.stage in {'reflect', 'coordinate'}:
            names = {tool['function']['name'] for tool in packet.tools}
            assert 'accept' in names and 'repair_sources' not in names
            return ProviderResponse(output={}, finish_reason='tool_calls', tool_calls=[{
                'type': 'function', 'function': {'name': 'accept', 'arguments': '{"rationale":"Fit to proceed."}'}}])
        if packet.stage == 'search_plan':
            return answer(terms=['Marta Bell'])
        if packet.stage == 'utility':
            assert set(packet.payload) == {'sources', 'cutoff', 'ontology', 'objective', 'inventory'}
            return utility()
        if packet.stage == 'adjudicate':
            original = baseline(packet).output
            original['rulings'][0]['single_source_check'] = 'complete_no_alternative'
            return answer(**original)
        if packet.stage == 'review':
            assert set(packet.payload) == {'sources', 'cutoff', 'ontology'}
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert result.objective_outcome and result.objective_outcome.status == 'completed'
    assert result.admission and result.admission.reference.proofs[0].multi_source == 'single_source_alternative'
    assert 'r0-adjudication.projection.json' in result.receipt_digests
    assert stages.count('adjudicate') == 1 and stages.count('review') == 5
    assert verify_case(tmp_path, identity) == result


def test_deepseek_frontier_route_preflights_with_independent_adjudication():
    designer = {'model': 'deepseek/deepseek-v4-pro', 'provider': 'deepinfra/fp8', 'family': 'deepseek',
                'output_limit': 24576, 'timeout_seconds': 240}
    profile = preferred_qualification().model_dump(mode='json') | {'designer': designer}
    plan = preflight_case(request(
        qualification=profile, coordination={'reflection': {}},
        limits={'native_construction': True, 'construction_handoff': 'pcg-v5-construction-handoff-v1',
                'total_input_tokens': 2_000_000, 'total_output_tokens': 1_000_000},
    ))
    retained = plan.request.qualification
    assert retained.designer.provider == 'deepinfra/fp8'
    assert retained.adjudicator.family == 'google'
    assert {seat.route.family for seat in retained.seats} == {'deepseek', 'openai', 'anthropic'}
    with pytest.raises(ValueError, match='committed frontier route'):
        preflight_case(plan.request.model_copy(update={'qualification': retained.model_copy(update={
            'designer': retained.designer.model_copy(update={'provider': 'deepinfra'})})}))
    same_family_panel = tuple(seat.model_copy(update={'route': retained.author}) for seat in retained.seats)
    with pytest.raises(ValueError, match='cross-family reviewer majority'):
        preflight_case(plan.request.model_copy(update={'qualification': retained.model_copy(
            update={'seats': same_family_panel})}))


@pytest.mark.parametrize(('outcome', 'proportionate'), [
    ('admit', False), ('cancel', False), ('routing_failure', False), ('admit', True),
])
def test_deepseek_verified_repair_through_openrouter(tmp_path, monkeypatch, outcome, proportionate):
    import json
    from decimal import Decimal
    from types import SimpleNamespace

    import httpx2

    from private_client_graph.research.benchmark_v5.case import cancel_case
    from private_client_graph.research.benchmark_v5.providers import OpenRouter, construction_route
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task, task_state

    task = initialize_task(tmp_path, 'Substituted DeepSeek repair')
    profile = preferred_qualification().model_copy(update={
        'designer': construction_route('deepseek-v4-pro'), 'max_sources': 1})
    reflection = {'draft_repairs': 0}
    if proportionate:
        reflection.update(version='pcg-v5-construction-reflection-v4', essential_documents={
            'appointment': 'The signed trustee appointment.'},
            findings='pcg-v5-reflection-findings-v1', execution={'max_inspections': 3},
            progress={'discretionary_turns': 3, 'stagnation_turns': 2, 'completion_turns': 3})
    plan = preflight_case(request(
        qualification=profile, coordination={'decisions_per_revision': 3, 'reflection': reflection,
                                            'version': 'pcg-v5-objective-v2' if proportionate else 'pcg-v5-objective-v1'},
        limits={'repairs': 1, 'attempts': 60, 'max_usd': 20, 'total_input_tokens': 4_000_000,
                'total_output_tokens': 1_000_000, 'native_construction': True, 'seconds': 9000,
                'construction_handoff': 'pcg-v5-construction-handoff-v1'},
    ))
    transport = OpenRouter('fixture-router')
    unauthorized = submit_case(tmp_path, plan, request_key='unsigned-repair')
    with pytest.raises(ValueError, match='Authorized live execution'):
        continue_case(tmp_path, unauthorized, transport)
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=60, approval_reference='fixture-owner')
    identity = submit_case(tmp_path, plan, request_key='authorized-repair', authority=authority)
    finding = {'source_id': 'deed', 'reason': 'The attestation is unfinished.',
               'basis': [{'source_id': 'deed', 'quote': 'Signed [name].'}]}
    proof = 'Marta Bell is trustee of Alder Trust.'
    calls = []
    documentary = DocumentaryProvider()

    def artifact(stage, payload, route, schema):
        if stage == 'author':
            if 'prior_version' not in payload:
                assert route['model'] == 'deepseek/deepseek-v4-flash'
                return {'title': 'Appointment', 'text': f'{proof} Signed [name].'}
            assert route['model'] == profile.designer.model and route['max_tokens'] == 8192
            assert route['provider']['only'] == ['deepinfra/fp8'] and schema['strict']
            assert payload['prior_version']['text'].endswith('Signed [name].')
            calls.append('direct_repair')
            if outcome == 'cancel':
                cancel_case(tmp_path, identity)
            return {'title': 'Appointment', 'text': proof}
        if stage == 'verify_construction':
            assert route['provider']['only'] == ['google-ai-studio'] and schema['strict']
            assert set(payload) == {'sources', 'cutoff', 'ontology', 'findings'}
            return {'findings': [{**finding, 'decision': 'confirmed',
                                  'author_instruction': 'Complete the unfinished attestation.'}]}
        if stage == 'SearchTerms':
            return {'terms': ['Marta Bell']}
        if stage == 'BenchmarkUtility':
            if proportionate:
                assert payload['essential_documents'] == {'appointment': 'The signed trustee appointment.'}
            return utility().output | {'documentary_realism': 'concern' if '[name]' in str(payload) else 'adequate'}
        result = documentary(SimpleNamespace(stage=stage, payload=payload)).output
        if proportionate and stage == 'design':
            result['essential_sources'] = [{'requirement': 'appointment', 'source_id': 'deed'}]
        if stage == 'adjudicate':
            assert route['provider']['only'] == ['google-ai-studio']
            result['rulings'][0]['single_source_check'] = 'complete_no_alternative'
        if stage == 'review':
            assert set(payload) == {'sources', 'cutoff', 'ontology'}
        return result

    def decision(body, data):
        names = {tool['function']['name'] for tool in body['tools']}
        assert body['provider']['only'] == ['deepinfra/fp8']
        if 'accept' in names:
            arguments = {'rationale': 'The documentary record is ready.'}
            if 'reflection_execution' in data:
                arguments['essential_evidence'] = [{'requirement': 'appointment',
                                                   'citation': {'source_id': 'deed', 'quote': proof}}]
            return 'accept', arguments
        if data['verified_repair_sources']:
            assert 'repair_sources' in names
            return 'repair_sources', {'targets': ['deed'], 'rationale': 'Repair the confirmed attestation.'}
        assert 'verify_construction' in names
        return 'verify_construction', {'findings': [finding], 'rationale': 'Confirm the exact defect independently.'}

    def send(url, **options):
        body = options['json']
        wire = json.loads(body['messages'][1]['content'])
        payload = wire['documentary_input']
        routing = body['provider']
        assert routing['require_parameters'] and not routing['allow_fallbacks']
        if body['model'] == profile.designer.model:
            assert routing['only'] == ['deepinfra/fp8']
            assert body['reasoning'] == {'effort': 'high', 'exclude': True}
        if 'tools' in body:
            assert 'response_format' not in body and body['tool_choice'] == 'auto'
            assert all(tool['function']['strict'] for tool in body['tools'])
            assert options['headers']['X-OpenRouter-Metadata'] == 'enabled'
            if outcome == 'routing_failure':
                calls.append('reflection_failure')
                return httpx2.Response(404, request=httpx2.Request('POST', url, headers=options['headers']),
                    headers={'x-request-id': 'req-fixture123', 'authorization': 'Bearer response-secret'},
                    json={'error': {'code': 404, 'message': 'No endpoints found that support tool use. fixture-router',
                                    'metadata': {'raw': 'PRIVATE DOCUMENTARY TEXT', 'error_type': 'not_found'}},
                          'openrouter_metadata': {'endpoints': {'total': 0, 'available': []},
                                                  'pipeline': [{'data': 'PRIVATE DOCUMENTARY TEXT'}]}})
            name, arguments = decision(body, payload)
            calls.append(f'tool:{name}')
            message = {'tool_calls': [{'id': 'fixture-tool', 'type': 'function',
                                       'function': {'name': name, 'arguments': json.dumps(arguments)}}]}
            finish = 'tool_calls'
        else:
            schema = body['response_format'].get('json_schema', {})
            stage = schema['name'].removeprefix('pcg_case_') if schema else wire['required_json_schema']['title']
            calls.append(stage)
            message = {'content': json.dumps(artifact(stage, payload, body, schema))}
            finish = 'stop'
        provider_label = routing['only'][0].removesuffix('/fp8')
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'id': f'fixture-{len(calls)}', 'model': body['model'], 'provider': provider_label,
            'choices': [{'finish_reason': finish, 'message': message}],
            'usage': {'prompt_tokens': 300, 'completion_tokens': 60, 'cost': '0.001',
                      'completion_tokens_details': {'reasoning_tokens': 12}},
        })

    monkeypatch.setattr(httpx2, 'post', send)
    result = continue_case(tmp_path, identity, transport)
    if outcome == 'routing_failure':
        assert result.disposition == 'failed' and result.reason == 'Provider HTTP 404'
        assert result.reported_usd is None and result.attempts == len(calls) == 3
        assert result.reserved_usd > 0 and task_state(Path(task['ledger']))['used'] == result.attempts
        failure = (tmp_path / 'v5-cases' / identity / 'attempts' / 'r0-reflect-1.result.json').read_text()
        assert json.loads(failure)['provider_error'] == {
            'http_status': 404, 'request_ids': {'x-request-id': 'req-fixture123'}, 'body': 'json',
            'code': 404, 'error_type': 'not_found', 'category': 'no_eligible_endpoint',
            'routing': {'total': 0, 'available': 0},
        }
        assert all(secret not in failure for secret in ('fixture-router', 'response-secret', 'PRIVATE DOCUMENTARY TEXT'))
        monkeypatch.setattr(httpx2, 'post', lambda *args, **kwargs: pytest.fail('Replay must stay offline'))
        assert verify_case(tmp_path, identity) == result
        return
    assert calls.count('tool:verify_construction') == calls.count('verify_construction') == 1, result.reason
    assert calls.count('direct_repair') == 1
    assert result.attempts == len(calls) - 1  # The direct repair annotation is not an HTTP dispatch.
    assert result.reported_usd == Decimal('0.001') * result.attempts < result.reserved_usd
    assert task_state(Path(task['ledger']))['used'] == result.attempts
    receipt = json.loads((tmp_path / 'v5-cases' / identity / 'attempts' / 'r1-author-deed.result.json').read_bytes())
    retained = receipt['response']
    assert retained['generation_id'].startswith('fixture-')
    assert retained['model'] == profile.designer.model and retained['provider'] == 'deepinfra'
    assert retained['reasoning_tokens'] == 12 and retained['usd'] == '0.001'
    if outcome == 'cancel':
        assert result.disposition == 'cancelled' and calls[-1] == 'direct_repair'
        assert calls.count('review') == 5
    else:
        assert result.disposition == 'admitted' and result.admission.revision == 1
        assert calls.count('review') == 10
    monkeypatch.setattr(httpx2, 'post', lambda *args, **kwargs: pytest.fail('Replay must stay offline'))
    assert verify_case(tmp_path, identity) == result
    assert continue_case(tmp_path, identity, transport) == result
