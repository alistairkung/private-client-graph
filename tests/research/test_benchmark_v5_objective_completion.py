import json
from pathlib import Path

import pytest

from private_client_graph.research.benchmark_v5.case import (
    cancel_case, continue_case, preflight_case, submit_case, verify_case,
)
from private_client_graph.research.benchmark_v5.contracts import preferred_qualification
from private_client_graph.research.benchmark_v5.providers import ProviderResponse, construction_route
from private_client_graph.research.benchmark_v5.storage import case_dir, read_record
from tools.freeze_reflection_comparison import PROFILE, comparable_plans
from test_benchmark_v5_case import DocumentaryProvider, request
from test_benchmark_v5_objective_case import answer, utility
from test_benchmark_v5_reflection_execution import calls, function


FIXTURES = Path(__file__).with_name('fixtures') / 'benchmark_v5'


def submit_reflective_case(root, version, *, targets=1, extra_case=False):
    qualification = preferred_qualification().model_copy(update={
        'designer': construction_route('deepseek-v4-pro'), 'max_sources': 1,
    })
    plan = preflight_case(request(
        qualification=qualification,
        coordination={'version': version, 'decisions_per_revision': 2, 'reflection': {
            'draft_turns': 2, 'draft_repairs': 0, 'execution': {}, 'findings': 'pcg-v5-reflection-findings-v1',
        }},
        criteria=[{'unit': 'formal_targets', 'minimum': targets}],
        limits={'repairs': 0, 'attempts': 60, 'max_usd': 20, 'total_input_tokens': 2_000_000,
                'total_output_tokens': 1_000_000, 'native_construction': True},
    ))
    if extra_case:
        seed = submit_case(root, preflight_case(request()), request_key='existing-history')

        def other_history(packet):
            reply = DocumentaryProvider()(packet)
            return ProviderResponse.model_validate_json(reply.model_dump_json().replace('Marta Bell', 'Grace Shaw'))

        assert continue_case(root, seed, other_history).disposition == 'admitted'
    return submit_case(root, plan, request_key='objective')


def qualified_case_reply(packet):
    if packet.stage == 'reflect':
        return calls(function('accept', rationale='The document is ready for independent review.'))
    if packet.stage == 'search_plan':
        return answer(terms=[])
    if packet.stage == 'utility':
        return utility()
    return DocumentaryProvider()(packet)


@pytest.mark.parametrize('arm', ['control', 'progress'])
@pytest.mark.parametrize('version', ['pcg-v5-objective-v1', 'pcg-v5-objective-v2'])
def test_signed_appointment_coordination_contract_is_versioned(tmp_path, arm, version):
    recorded = iter(json.loads((FIXTURES / 'signed-appointment-post-freeze.json').read_text())[arm])
    identity = submit_reflective_case(tmp_path, version)
    coordination = []

    def provider(packet):
        if packet.stage != 'coordinate':
            return qualified_case_reply(packet)
        coordination.append(packet.payload)
        return ProviderResponse(output={}, finish_reason='tool_calls', tool_calls=next(recorded))

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert result.objective_outcome.criteria_met
    assert result.objective_outcome.utility.history_independence == 'not_assessed'
    if version.endswith('v1'):
        assert len(coordination) == 2
        assert coordination[1]['feedback']['errors'][0]['code'] == 'tool_call_count'
        assert result.objective_outcome.status == 'incomplete'
    else:
        assert coordination == []
        assert result.objective_outcome.status == 'completed'
        assert result.objective_outcome.reason.startswith('Independent qualification')
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize('blocker', ['criterion', 'utility', 'history_independence', 'deferred_finding'])
def test_material_open_work_preserves_single_action_correction_and_final_disposition(tmp_path, blocker):
    identity = submit_reflective_case(tmp_path, 'pcg-v5-objective-v2',
                                      targets=2 if blocker == 'criterion' else 1,
                                      extra_case=blocker == 'history_independence')
    coordination = []

    def provider(packet):
        if packet.stage == 'reflect' and blocker == 'deferred_finding':
            citation = {'source_id': 'deed', 'quote': 'Marta Bell is trustee of Alder Trust.'}
            if not packet.payload['outstanding_findings']:
                return calls(function('record_finding', rationale='Check a possible date omission.', findings=[{
                    'source_id': 'deed', 'reason': 'No effective date appears in the body.', 'basis': [citation],
                }]))
            finding, = packet.payload['outstanding_findings']
            return calls(function('disposition_findings', rationale='Defer to review.', accept=True, dispositions=[{
                'finding_id': finding['id'], 'status': 'deferred', 'reason': 'Check after qualification.', 'basis': [],
            }]))
        if packet.stage == 'utility' and blocker == 'utility':
            return answer(**(utility().output | {'portfolio_contribution': 'concern'}))
        if packet.stage != 'coordinate':
            return qualified_case_reply(packet)
        coordination.append(packet.payload)
        names = {tool['function']['name'] for tool in packet.tools}
        if len(coordination) == 1:
            assert 'inspect_assessment' in names and packet.payload['coordination_turns_remaining'] == 1
            return calls(function('inspect_assessment', rationale='Read proof.', artifact='proofs', index=0),
                         function('stop', rationale='Premature multi-action disposition.'))
        assert names == ({'stop', 'accept'} if blocker == 'deferred_finding' else {'stop'})
        assert packet.payload['coordination_turns_remaining'] == 0
        feedback = packet.payload['feedback']
        assert feedback['errors'][0]['code'] == 'tool_call_count'
        assert len(feedback['latest_rejected_submission']['tool_calls']) == 2
        if blocker == 'deferred_finding':
            assert packet.payload['outstanding_draft_findings'][0]['disposition']['status'] == 'deferred'
        return calls(function('stop', rationale='This concern remains open after independent review.'))

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert result.objective_outcome.status == 'incomplete'
    assert result.objective_outcome.reason == 'This concern remains open after independent review.'
    assert len(coordination) == 2
    assert verify_case(tmp_path, identity) == result


def test_record_completion_replays_cancellation_after_utility(tmp_path):
    identity = submit_reflective_case(tmp_path, 'pcg-v5-objective-v2')

    def provider(packet):
        if packet.stage == 'utility':
            cancel_case(tmp_path, identity)
        assert packet.stage != 'coordinate'
        return qualified_case_reply(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'cancelled' and result.admission is None
    receipt = case_dir(tmp_path, identity) / 'attempts/r0.objective-record-completion.json'
    assert read_record(receipt) == {'status': 'cancelled'}
    assert verify_case(tmp_path, identity) == result


def test_unresolved_cutoff_succession_still_blocks_reference_publication(tmp_path):
    jobs, _ = comparable_plans(PROFILE)
    original = next(plan for scenario, arm, plan in jobs if scenario == 'conditional-retirement' and arm == 'control')
    policy = original.request.coordination.model_copy(update={'version': 'pcg-v5-objective-v2'})
    plan = preflight_case(original.request.model_copy(update={'coordination': policy}))
    identity = submit_case(tmp_path, plan, request_key='cutoff-succession')
    initial_sources = plan.request.reflection_draft.sources
    deed = initial_sources[0]
    citation = {'source_id': deed.id, 'quote': deed.text}
    question = 'The July mandate hold leaves the retirement and proposed appointment at the cutoff uncertain.'
    edge = {'source': 'North Moss Trust Company Ltd', 'predicate': 'trustee_of',
            'target': 'Linden Orchard Trust'}

    def provider(packet):
        if packet.stage == 'review':
            return answer(relationships=[{**edge, 'position': 'support', 'confidence': 'high',
                          'timing': 'original appointment', 'reason': 'Operative original deed.',
                          'routes': [{'complete': True, 'members': [citation]}]}],
                          unresolved=[question], contradictions=[])
        if packet.stage == 'adjudicate':
            return answer(rulings=[{**edge, 'decision': 'supported', 'reason': 'Original appointment only.',
                                   'support': [citation], 'alternatives': [{'members': [citation],
                                    'contributions': ['Original appointment.']}],
                                   'single_source_check': 'complete_no_alternative'}],
                          inspected_sources=[row.id for row in initial_sources], limitations=[])
        if packet.stage == 'triage':
            issue, = packet.payload['issues']
            assert issue['reason'] == question
            return answer(dispositions=[{'issue_id': issue['id'], 'decision': 'unresolved', 'reason': question}],
                          reason='The records establish an original appointment and leave later status open.')
        if packet.stage == 'coordinate':
            assert 'accept' not in {row['function']['name'] for row in packet.tools}
            assert 'triage_repair_source' not in packet.payload
            return calls(function('stop', rationale=question))
        return qualified_case_reply(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'diagnostic_only' and result.admission is None
    assert result.objective_outcome.status == 'incomplete'
    assert result.objective_outcome.reason == question
    assert any(row.category == 'scientific_disagreement' for row in result.diagnostics)
    assert verify_case(tmp_path, identity) == result


def test_invalid_reviewer_self_relationship_cannot_supply_a_vote(tmp_path):
    identity = submit_reflective_case(tmp_path, 'pcg-v5-objective-v2')

    def provider(packet):
        if packet.stage == 'review':
            opinion, = DocumentaryProvider()(packet).output['relationships']
            return answer(relationships=[{**opinion, 'predicate': 'beneficiary_of', 'target': opinion['source']}],
                          unresolved=[], contradictions=[])
        if packet.stage == 'coordinate':
            assert 'accept' not in {row['function']['name'] for row in packet.tools}
            return calls(function('stop', rationale='The blind panel could not deliver its required judgments.'))
        assert packet.stage != 'adjudicate'
        return qualified_case_reply(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'failed' and result.admission is None
    assert 'Use distinct nonempty exact endpoint names' in result.reason
    assert set(result.panels[0].seats.values()) == {'malformed'}
    assert result.panels[0].votes == ()
    assert verify_case(tmp_path, identity) == result


def test_retained_enclosure_rewrite_still_has_the_wrong_date_and_stale_quote(tmp_path):
    archive = json.loads((FIXTURES / 'premature-enclosure-rewrite.json').read_text())
    jobs, _ = comparable_plans(PROFILE)
    plan = next(plan for scenario, arm, plan in jobs if scenario == 'premature-enclosure' and arm == 'progress')
    identity = submit_case(tmp_path, plan, request_key='ineffective-rewrite')
    responses = iter(archive['reflection'])

    def provider(packet):
        if packet.stage == 'author':
            assert packet.payload['date'] == '2025-05-07'
            original = packet.payload['prior_version']['text']
            rewritten = archive['rewritten_source']['text']
            assert original != rewritten
            assert '7 March 2025' in original and '7 March 2025' in rewritten
            return answer(**archive['rewritten_source'])
        assert packet.stage == 'reflect'
        return ProviderResponse(output={}, finish_reason='tool_calls', tool_calls=next(responses))

    result = continue_case(tmp_path, identity, provider)
    directory = case_dir(tmp_path, identity) / 'attempts'
    repeated = read_record(directory / 'r0-reflect-4.decision.json')
    final = read_record(directory / 'r0-reflect-5.decision.json')
    assert repeated['feedback']['errors'][0]['code'] == 'already_observed'
    assert 'exact current Source basis' in final['feedback']['errors'][0]['message']
    assert final['findings'][0]['disposition'] is None
    assert result.disposition == 'failed' and not result.panels
    assert verify_case(tmp_path, identity) == result
