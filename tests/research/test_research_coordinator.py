from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json

from private_client_graph.research.benchmark_v5.providers import OpenRouter, ProviderResponse
from private_client_graph.research.coordinator.agent import run_study
from private_client_graph.research.coordinator.authority import StudySpec, authorize_study, preview_study
from private_client_graph.research.coordinator.study import study_status, verify_study
from test_benchmark_v5_case import DocumentaryProvider, request
from test_benchmark_v5_retained_upstream import adjudicate, discover


class RecordedCaseTransport(OpenRouter):
    def __init__(self):
        self.fixture = DocumentaryProvider()

    def __call__(self, packet):
        return self.fixture(packet)


def approval(root, **overrides):
    configuration = {
        'objective': 'Check the documentary effect of exact-edge review.',
        'desired_cases': 1,
        'attempts': 100,
        'max_usd': '40',
        'deadline': datetime.now(timezone.utc) + timedelta(minutes=15),
        'case_policy': request(),
    }
    spec = StudySpec(**(configuration | overrides))
    preview = preview_study(spec)
    authorize_study(root, spec, approved_digest=preview.digest, approval_reference='fixture-owner')
    return preview


def call(name, **arguments):
    return ProviderResponse(output={}, tool_calls=[
        {'type': 'function', 'function': {'name': name, 'arguments': json.dumps(arguments)}},
    ])


def round_plan():
    return {
        'round_id': 'first',
        'selection_reason': 'It isolates an implemented retained review stage.',
        'hypothesis': {
            'mechanism': 'Documentary review removes unsupported relationships.',
            'observations': ['Earlier retained review had false-positive removals.'],
            'prediction': 'Graph quality increases.',
            'rivals': ['Review removes supported relationships.'],
            'contrast': 'Add exact-edge review to the same parent.',
            'disconfirmation': 'Graph F1 decreases.',
        },
        'cohorts': [{'name': 'target', 'eligibility': 'Operative appointment shown', 'count': 1, 'minimum': 1}],
        'baseline': {'id': 'parallel-discovery', 'version': 1},
        'treatment': {'id': 'parallel-discovery-reflector', 'version': 2},
        'outcome': {'metric': 'graph_f1', 'support_at_least': 0.01, 'disconfirm_at_most': -0.01},
    }


def test_recorded_study_pairs_native_runs_and_replays_after_reopening(tmp_path):
    root = tmp_path / 'study'
    approved_designs = [
        {'id': 'parallel-discovery', 'version': 1},
        {'id': 'parallel-discovery-reflector', 'version': 2},
        {'id': 'extractor-v1-generative-resolver', 'version': 1},
    ]
    approval(root, require_preservation=True, permitted_designs=approved_designs)
    plan = round_plan() | {'judge_calls': 1, 'guardrails': {
        'maximum_true_positive_removals': 0, 'maximum_new_unavailable': 0,
        'evidence': {'metric': 'proof_completion', 'minimum_delta': 0},
    }}
    unavailable = plan | {'treatment': approved_designs[-1]}
    replies = iter([
        call('inspect_document', path='docs/agent_architectures/parallel-discovery-reflector.md', line=1),
        call('commit_round', **unavailable),
        call('record_research', topic='tool_limitation', decision='Use the native retained Reflector.',
             preferred_design='A comparison with the retained resolver.',
             achievable_design='Exact-edge reflection against its own Parallel Discovery parent.',
             claim_limit='The study can attribute changes to the Reflector and says nothing about the resolver.'),
        call('commit_round', **plan),
        call('commission', round_id='first', cohort='target', slot='one', brief='An operative appointment.'),
        call('await_case', round_id='first', slot='one'),
        call('assess_case', round_id='first', slot='one', eligible=True,
             rationale='The executed deed states the appointment.',
             evidence=[{'source_id': 'deed', 'quote': 'Marta Bell is trustee of Alder Trust.'}]),
        call('evaluate', round_id='first'),
        call('finish', reason='objective_achieved', interpretation='The planned comparison is inconclusive.'),
    ])

    def reason(packet):
        reply = next(replies)
        name = reply.tool_calls[0]['function']['name']
        assert name in {tool['function']['name'] for tool in packet.tools}
        if name == 'record_research':
            assert 'unavailable' in packet.payload['last_tool_result']['reason']
        return reply

    def evaluate(packet):
        return adjudicate(packet) if packet.stage == 'reflection' else discover(packet)

    run_study(root, reason=reason, case_provider=RecordedCaseTransport(), candidate=evaluate)
    status = study_status(root)
    assert status['terminal']['reason'] == 'objective_achieved'
    verified = verify_study(root)
    assert verified['research_notes'][0]['topic'] == 'tool_limitation'
    result = verified['rounds']['first']
    assert result['comparison']['classification'] == 'controlled_intervention'
    assert result['comparison']['right']['operations']['upstream_run_id'] == result['baseline']
    assert result['verdict'] == 'inconclusive'
    assert result['guardrails'] == {'true_positive_removals': 'pass', 'new_unavailable': 'pass', 'evidence': 'pass'}
    assert result['cases'][0]['true_positive_removals'] == []
    assert result['cases'][0]['false_positive_removals'] == []
    assert status['budget']['attempts_used'] > 6
    assert Decimal(status['budget']['usd_used']) < Decimal('40')


def test_failed_eligibility_does_not_reach_the_evaluator(tmp_path):
    root = tmp_path / 'study'
    approval(root)
    replies = iter([
        call('commit_round', **round_plan()),
        call('commission', round_id='first', cohort='target', slot='one', brief='An operative appointment.'),
        call('await_case', round_id='first', slot='one'),
        call('assess_case', round_id='first', slot='one', eligible=True,
             rationale='The deed uses this claimed text.', evidence=[{'source_id': 'deed', 'quote': 'Invented text'}]),
        call('evaluate', round_id='first'),
        call('close_round', round_id='first', rationale='The target cohort falls short.'),
        call('finish', reason='no_useful_action', interpretation='Commissioning shortfall.'),
    ])

    def no_candidate(_):
        raise AssertionError('An ineligible Case must never reach Evaluation')

    run_study(root, reason=lambda _: next(replies), case_provider=RecordedCaseTransport(), candidate=no_candidate)
    retained = verify_study(root)
    assert retained['status']['terminal']['reason'] == 'no_useful_action'
    assert retained['rounds']['first']['verdict'] == 'inconclusive'
    assert retained['rounds']['first']['commissioning']['cases'][0]['disposition'] == 'admitted'
    assert retained['rounds']['first']['commissioning']['eligibility'] == []


def test_protected_capacity_rejects_commissioning_before_native_dispatch(tmp_path):
    root = tmp_path / 'study'
    approval(root, attempts=12)
    replies = iter([
        call('commit_round', **round_plan()),
        call('commission', round_id='first', cohort='target', slot='one', brief='An operative appointment.'),
        call('close_round', round_id='first', rationale='The remaining budget cannot support a Case.'),
        call('finish', reason='no_useful_action', interpretation='Insufficient capacity for a qualified contrast.'),
    ])

    def no_dispatch(_):
        raise AssertionError('Insufficient capacity must prevent native dispatch')

    state = run_study(root, reason=lambda _: next(replies), case_provider=no_dispatch, candidate=no_dispatch)
    assert state['terminal']['reason'] == 'no_useful_action'
    assert state['budget']['attempts_used'] == 4


def test_uncertain_reason_turn_is_not_reissued_on_restart(tmp_path):
    import pytest

    root = tmp_path / 'study'
    approval(root)

    def crash(_):
        raise KeyboardInterrupt

    def no_dispatch(_):
        raise AssertionError('This study only uses Coordinator reasoning')

    with pytest.raises(KeyboardInterrupt):
        run_study(root, reason=crash, case_provider=no_dispatch, candidate=no_dispatch)

    def finish(packet):
        assert packet.payload['last_tool_result']['status'] == 'provider_attempt_unavailable'
        return call('finish', reason='no_useful_action', interpretation='No informative test was undertaken.')

    state = run_study(root, reason=finish, case_provider=no_dispatch, candidate=no_dispatch)
    assert state['terminal']['reason'] == 'no_useful_action'
    assert state['budget']['attempts_used'] == 2


def test_owner_cancellation_reconciles_a_commission_and_stops_dispatch(tmp_path):
    from private_client_graph.research.coordinator.study import cancel_study

    root = tmp_path / 'study'
    approval(root)
    replies = iter([
        call('commit_round', **round_plan()),
        call('commission', round_id='first', cohort='target', slot='one', brief='An operative appointment.'),
    ])

    def reason(_):
        reply = next(replies, None)
        if reply is not None:
            return reply
        cancel_study(root)
        return call('await_case', round_id='first', slot='one')

    def no_evaluation(_):
        raise AssertionError('Cancellation must prevent Evaluation')

    status = run_study(root, reason=reason, case_provider=RecordedCaseTransport(), candidate=no_evaluation)
    assert status['terminal']['reason'] == 'owner_cancelled'
    assert status['active_children'] == []
    assert status['round_progress']['first']['commissioning'][0]['disposition'] in ('admitted', 'cancelled', 'failed')
    assert verify_study(root)['status']['terminal'] == status['terminal']


def test_precommitted_checkpoint_keeps_the_same_run_and_projects_partial_status(tmp_path):
    root = tmp_path / 'study'
    approval(root, desired_cases=2)
    plan = round_plan()
    plan['cohorts'][0].update(count=2, minimum=2)
    plan['graph_checkpoint_attempts'] = 2
    steps = [call('commit_round', **plan)]
    for slot in ('one', 'two'):
        steps.extend([
            call('commission', round_id='first', cohort='target', slot=slot, brief=f'An appointment in file {slot}.'),
            call('await_case', round_id='first', slot=slot),
            call('assess_case', round_id='first', slot=slot, eligible=True, rationale='The deed appoints the trustee.',
                 evidence=[{'source_id': 'deed', 'quote': 'Marta Bell is trustee of Alder Trust.'}]),
        ])
    steps.append(call('evaluate', round_id='first'))

    class TwoDocumentaryHistories(RecordedCaseTransport):
        volume = 0

        def __call__(self, packet):
            result = super().__call__(packet)
            if packet.stage == 'design':
                self.volume += 1
            if packet.stage == 'author':
                result = result.model_copy(update={'output': {**result.output,
                                          'title': f'Operative appointment record {self.volume}'}})
            return result

    actions = iter(steps)
    parent_ids = []

    def reason(packet):
        if (next_action := next(actions, None)) is not None:
            return next_action
        result = packet.payload['last_tool_result']['result']
        if result['state'] == 'partial':
            assert set(result) == {'run_id', 'state', 'arm', 'graph_state'}
            parent_ids.append(result['run_id'])
            return call('evaluate', round_id='first')
        return call('finish', reason='objective_achieved', interpretation='The paired contrast is inconclusive.')

    # The final evaluate response is a canonical result projection, rather than a status.
    def with_finish(packet):
        feedback = packet.payload['last_tool_result'].get('result', {})
        if 'verdict' in feedback:
            return call('finish', reason='objective_achieved', interpretation='The paired contrast is inconclusive.')
        return reason(packet)

    def evaluate(packet):
        return adjudicate(packet) if packet.stage == 'reflection' else discover(packet)

    run_study(root, reason=with_finish, case_provider=TwoDocumentaryHistories(), candidate=evaluate)
    result = verify_study(root)['rounds']['first']
    assert parent_ids == [result['baseline']]
    assert len(result['cohorts']['target']) == 2
    assert result['comparison']['left']['operations']['graph_attempts'] == 4
    assert result['comparison']['right']['operations']['graph_attempts'] == 2


def test_preservation_grant_requires_graph_delivery_and_evidence_guards(tmp_path):
    root = tmp_path / 'study'
    approval(root, require_preservation=True)
    replies = iter([
        call('commit_round', **round_plan()),
        call('finish', reason='no_useful_action', interpretation='The proposed test omitted preservation guards.'),
    ])

    def reason(packet):
        reply = next(replies)
        if reply.tool_calls[0]['function']['name'] == 'finish':
            assert 'requires preservation' in packet.payload['last_tool_result']['reason']
        return reply

    def no_dispatch(_):
        raise AssertionError('An uncommitted round cannot reach native dispatch')

    state = run_study(root, reason=reason, case_provider=no_dispatch, candidate=no_dispatch)
    assert state['rounds'] == []
    assert state['budget']['attempts_used'] == 2
