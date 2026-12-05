from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json

import pytest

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


@pytest.mark.parametrize('standalone_tools', [None, 'state-aware-v1'])
def test_recorded_study_pairs_native_runs_and_replays_after_reopening(tmp_path, standalone_tools):
    root = tmp_path / 'study'
    approved_designs = [
        {'id': 'parallel-discovery', 'version': 1},
        {'id': 'parallel-discovery-reflector', 'version': 2},
        {'id': 'extractor-v1-generative-resolver', 'version': 1},
    ]
    approval(root, require_preservation=True, permitted_designs=approved_designs, standalone_tools=standalone_tools)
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

    from private_client_graph.research.coordinator.study import study_directory

    directory = study_directory(root)
    operation = json.loads((directory / 'rounds' / 'first' / 'baseline-run.json').read_text())['operation']
    settlement = directory / 'settled' / f'{operation}.json'
    charge = json.loads(settlement.read_text())
    settlement.write_text(json.dumps({**charge, 'usd': '0'}))
    with pytest.raises(ValueError, match='Native operation settlement differs from its reservations'):
        verify_study(root)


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


@pytest.mark.parametrize('study_attempts, admitted_attempt_limit', [(100, 52), (50, 40)])
def test_owner_window_and_extended_case_allowance_are_bound_once(tmp_path, study_attempts, admitted_attempt_limit):
    from datetime import datetime
    from private_client_graph.research.benchmark_v5.storage import read_record
    from private_client_graph.research.coordinator.authority import study_ledger

    root = tmp_path / 'study'
    policy = request()
    plan = approval(root, attempts=study_attempts, deadline=None, dispatch_window_seconds=28_800,
                    extended_case_limits=policy.limits.model_copy(update={'attempts': 52, 'max_usd': Decimal('7')}))
    actions = [
        call('commit_round', **round_plan()),
        call('commission', round_id='first', cohort='target', slot='one', brief='An operative appointment.',
             extended_resources=True, resource_rationale='Allow the independently verified repair path enough headroom.'),
    ]
    if study_attempts == 50:
        actions.append(call('commission', round_id='first', cohort='target', slot='one',
                            brief='An operative appointment.'))
    actions.extend([
        call('await_case', round_id='first', slot='one'),
        call('close_round', round_id='first', rationale='Resource-envelope rehearsal.'),
        call('finish', reason='no_useful_action', interpretation='The qualified Case used approved headroom.'),
    ])

    def unexpected(_):
        raise AssertionError('This rehearsal does not evaluate a design.')

    replies = iter(actions)

    def reason(packet):
        if study_attempts == 50 and packet.payload['last_tool_result'].get('status') == 'rejected':
            assert packet.payload['last_tool_result']['reason'] == (
                'Insufficient grant capacity for this operation and protected work')
        return next(replies)

    state = run_study(root, reason=reason, case_provider=RecordedCaseTransport(), candidate=unexpected)
    grant_path = study_ledger(root) / 'coordinator' / 'grant.json'
    original = read_record(grant_path)
    authorize_study(root, plan.spec, approved_digest=plan.digest, approval_reference='fixture-owner')
    assert read_record(grant_path) == original
    assert (datetime.fromisoformat(original['dispatch_deadline']) -
            datetime.fromisoformat(original['authorized_at'])).total_seconds() == 28_800
    assert state['terminal']['reason'] == 'no_useful_action'
    case_id = state['round_progress']['first']['commissioning'][0]['case_id']
    submission = read_record(root / 'v5-cases' / case_id / 'submission.json')
    assert submission['plan']['request']['limits']['attempts'] == admitted_attempt_limit
    assert submission['authority']['task_cap'] == study_attempts
    assert verify_study(root)['rounds']['first']['commissioning']['cases'][0]['disposition'] == 'admitted'


@pytest.mark.parametrize('owner_stop', [False, True])
@pytest.mark.parametrize('frontier', [None, 'deepseek-v4-pro'])
def test_first_study_profile_through_live_cli_with_substituted_http(tmp_path, monkeypatch, frontier, owner_stop):
    from argparse import Namespace
    from types import SimpleNamespace

    import httpx2
    import yaml

    from private_client_graph.research.benchmark_v5.providers import construction_route
    from private_client_graph.research.coordinator.__main__ import _dispatch
    from private_client_graph.research.coordinator.authority import REPOSITORY
    from test_benchmark_v5_objective_case import utility
    from test_semantic_evidence import _judgment

    root = tmp_path / 'study'
    data = yaml.safe_load((REPOSITORY / 'research/protocols/benchmark-v5-first-coordinator-study.yml').read_text())
    route = construction_route(frontier or 'gpt-5.5')
    if frontier:
        data['reasoning_profile'] = frontier
        data['case_policy']['qualification']['designer'] = route.model_dump(mode='json')
    spec = StudySpec.model_validate(data)
    preview = preview_study(spec)
    assert preview.route.model == route.model
    assert preview.route.provider == route.provider
    assert preview.case_path.attempts == 202
    assert preview.extended_case_path.attempts == 242
    authorize_study(root, spec, approved_digest=preview.digest, approval_reference='fixture-owner')

    plan = round_plan() | {'judge_calls': 1, 'guardrails': {
        'maximum_true_positive_removals': 0, 'maximum_new_unavailable': 0,
        'evidence': {'metric': 'proof_completion', 'minimum_delta': 0},
    }}
    plan['hypothesis']['mechanism'] = 'PRIVATE RESEARCH MECHANISM: operative appointments.'
    actions = iter([
        call('commit_round', **plan),
        call('commission', round_id='first', cohort='target', slot='one', brief='PRIVATE STUDY BRIEF',
             extended_resources=True, resource_rationale='Protect an independently confirmed rewrite.'),
        call('await_case', round_id='first', slot='one'),
        call('assess_case', round_id='first', slot='one', eligible=True, rationale='The deed states the role.',
             evidence=[{'source_id': 'deed', 'quote': 'Marta Bell is trustee of Alder Trust.'}]),
        call('evaluate', round_id='first'),
        call('finish', reason='no_useful_action', interpretation='The fixture reached only one development history.'),
    ])
    stages = []
    graph_stages = []
    decisions = []
    baseline = DocumentaryProvider()
    alternate_quote = 'Marta Bell was appointed to serve as trustee of Alder Trust.'

    def case_reply(body, wire):
        data = wire['documentary_input']
        if 'tools' in body:
            names = {tool['function']['name'] for tool in body['tools']}
            assert body['model'] == route.model and body['provider']['only'] == [route.provider]
            assert body['reasoning'] == {'effort': 'high', 'exclude': True}
            assert body['provider']['require_parameters']
            assert body['tool_choice'] == ('auto' if frontier else 'required')
            assert all(tool['function']['strict'] for tool in body['tools'])
            if 'study_status' in data:
                last = data['last_tool_result']
                if 'commit_round' not in names:
                    pytest.fail(f'Coordinator reached interpretation before the fixture advanced: {last}')
                if not data['study_status']['rounds']:
                    if 'inspect_document' in names:
                        page = 'docs/agent_architectures/parallel-discovery.md'
                        line = 1 if len(decisions) < 3 else 1 + len(decisions)
                        decisions.append('inspect')
                        return call('inspect_document', path=page, line=line)
                    notebook = data['research_notebook']
                    assert notebook['observations'][0]['turn'] == 0
                    assert 'Parallel Discovery' in str(notebook['observations'][0]['observation'])
                    assert data['progress']['protected_execution']['attempts'] >= 202
                    if len(decisions) == 8:
                        decisions.append('invalid')
                        return call('commit_round', **(plan | {
                            'treatment': {'id': 'extractor-v1', 'version': 1},
                        }))
                    if decisions[-1] == 'invalid':
                        assert last['status'] == 'rejected' and 'permitted' in last['reason']
                        decisions.append('recorded')
                        return call('record_research', topic='shortlist', decision='Use the retained Reflector.',
                                    observations=[{'finding': 'Discovery is the sealed parent.', 'turns': [0]}],
                                    remaining_gaps=['Check documentary eligibility.'], next_action='Commit the comparison.')
                    assert notebook['research_notes'][-1]['research_note']['observations'][0]['turns'] == [0]
                if last.get('status') == 'rejected':
                    pytest.fail(last['reason'])
                return next(actions)
            if stages.count('draft_repair') == 0 and 'repair_draft' in names:
                stages.append('draft_repair')
                return call('repair_draft', rationale='Correct an unfinished signature.',
                            findings=[{'source_id': 'deed', 'reason': 'Unfinished signature.'}], briefs=[])
            stages.append('accept')
            return call('accept', rationale='The record is complete.')
        schema = body['response_format'].get('json_schema', {})
        stage = schema['name'].removeprefix('pcg_case_') if schema else wire['required_json_schema']['title']
        stages.append(stage)
        if stage == 'design':
            assert body['model'] == route.model and schema['strict']
        if stage == 'author':
            wording = ('Signed [name].' if stages.count('author') == 1 else
                       f'Marta Bell is trustee of Alder Trust. {alternate_quote}')
            return ProviderResponse(output={'title': 'Appointment', 'text': wording})
        if stage == 'review':
            assert set(data) == {'sources', 'cutoff', 'ontology'}
            assert '[name]' not in str(data) and 'PRIVATE' not in str(data)
        if stage == 'adjudicate':
            assert body['provider']['only'] == ['google-ai-studio']
            reply = baseline(SimpleNamespace(stage=stage, payload=data))
            reply.output['rulings'][0]['single_source_check'] = 'complete_no_alternative'
            return reply
        if stage == 'SearchTerms':
            return ProviderResponse(output={'terms': ['Marta Bell']})
        if stage == 'BenchmarkUtility':
            return utility()
        return baseline(SimpleNamespace(stage=stage, payload=data))

    def route_openrouter(url, **kwargs):
        body = kwargs['json']
        assert kwargs['headers']['Authorization'] == 'Bearer fixture-router'
        assert not body['provider']['allow_fallbacks']
        response = case_reply(body, json.loads(body['messages'][1]['content']))
        message = {'content': json.dumps(response.output)}
        finish = 'stop'
        if response.tool_calls:
            finish = 'tool_calls'
            message = {'tool_calls': response.tool_calls}
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'id': f'fixture-router-{len(stages)}-{len(decisions)}-{len(graph_stages)}',
            'model': body['model'],
            'provider': body['provider']['only'][0].removesuffix('/fp8'),
            'choices': [{'finish_reason': finish, 'message': message}],
            'usage': {'prompt_tokens': 300, 'completion_tokens': 60, 'cost': '0.001',
                      'completion_tokens_details': {'reasoning_tokens': 12}},
        })

    def route_deepseek(_client, request, **_kwargs):
        body = json.loads(request.content)
        assert 'PRIVATE RESEARCH MECHANISM' not in str(body)
        assert 'PRIVATE STUDY BRIEF' not in str(body)
        user = body['messages'][1]['content']
        if body['model'] == 'deepseek-v4-pro':
            graph_stages.append('evidence_judge')
            finish = 'stop'
            message = {'role': 'assistant', 'content': json.dumps(_judgment(json.loads(user)))}
        elif body.get('tools'):
            graph_stages.append('discovery')
            if owner_stop and graph_stages.count('discovery') == 2:
                from private_client_graph.research.benchmark_v5.storage import put_record
                from private_client_graph.research.coordinator.study import study_directory

                put_record(study_directory(root) / 'cancel.json', {'reason': 'owner_cancelled'})
            reply = discover(SimpleNamespace(stage='graph_worker')).payload
            reply['relationships'][0]['supporting_text'] = alternate_quote
            tool = body['tools'][0]['function']['name']
            finish = 'tool_calls'
            message = {'role': 'assistant', 'content': '', 'tool_calls': [
                {'id': 'worker-tool', 'type': 'function',
                 'function': {'name': tool, 'arguments': json.dumps(reply)}}]}
        else:
            graph_stages.append('reflection')
            finish = 'stop'
            message = {'role': 'assistant', 'content': '{"decisions":[]}'}
        return httpx2.Response(200, request=request, json={
            'id': 'fixture-completion', 'model': body['model'], 'object': 'chat.completion', 'created': 1,
            'choices': [{'index': 0, 'finish_reason': finish, 'message': message}],
            'usage': {'prompt_tokens': 300, 'completion_tokens': 60, 'total_tokens': 360},
        })

    monkeypatch.setenv('OPENROUTER_API_KEY', 'fixture-router')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'fixture-deepseek')
    monkeypatch.setattr(httpx2, 'post', route_openrouter)
    monkeypatch.setattr(httpx2.Client, 'send', route_deepseek)
    monkeypatch.setattr('private_client_graph.research.coordinator.__main__._clean_checkout', lambda: None)
    status = _dispatch(Namespace(action='run', root=root))
    if owner_stop:
        assert status['terminal']['reason'] == 'owner_cancelled', status
        assert graph_stages == ['discovery', 'discovery']
        assert status['round_progress']['first']['verdict'] is None
        assert not _dispatch(Namespace(action='verify', root=root))['rounds']
        return
    assert status['terminal']['reason'] == 'no_useful_action', status
    assert decisions.count('inspect') == 8
    assert decisions[-2:] == ['invalid', 'recorded']
    assert stages.count('author') == 2 and stages.count('review') == 5
    assert {'draft_repair', 'adjudicate', 'BenchmarkUtility'} <= set(stages)
    assert graph_stages.count('discovery') == 2 and graph_stages.count('reflection') == 1, graph_stages
    assert graph_stages.count('evidence_judge') == 1
    verified = _dispatch(Namespace(action='verify', root=root))['rounds']['first']
    assert verified['guardrails'] == {
        'true_positive_removals': 'pass', 'new_unavailable': 'pass', 'evidence': 'inconclusive'}
    comparison = verified['comparison']
    assert comparison['right']['operations']['upstream_run_id'] == verified['baseline']
    assert comparison['evidence_classification'] == 'descriptive_unequal_assessment'
    assert 'proof_completion' not in comparison['deltas']
    assert any(item['path'] == 'reuse_from' for item in comparison['operational_differences'])


@pytest.mark.parametrize('grant_usd, maximum_reads', [('35', 8), ('14', 3)])
def test_repeated_inspection_yields_a_funded_commitment(tmp_path, grant_usd, maximum_reads):
    root = tmp_path / 'study'
    approval(root, max_usd=grant_usd)
    reads = 0

    def reason(packet):
        nonlocal reads
        tools = {item['function']['name'] for item in packet.tools}
        status = packet.payload['study_status']
        if status['rounds']:
            return call('finish', reason='no_useful_action', interpretation='This fixture stops after commitment.')
        if 'inspect_document' in tools:
            reads += 1
            return call('inspect_document', path='docs/agent_architectures/parallel-discovery.md', line=1)
        if 'commit_round' in tools:
            return call('commit_round', **round_plan())
        return call('finish', reason='no_useful_action', interpretation='The commissioning reserve was lost.')

    def unexpected(_):
        pytest.fail('This rehearsal stops at precommitment.')

    status = run_study(root, reason=reason, case_provider=unexpected, candidate=unexpected)
    assert status['rounds'] == ['first']
    assert 0 < reads <= maximum_reads
    assert Decimal(status['budget']['usd_remaining']) >= 4


@pytest.mark.parametrize('reported_cost, expected_charge', [('0.023', '0.023'), (None, '1.277952')])
def test_reasoning_releases_only_verified_provider_reported_cost(tmp_path, monkeypatch,
                                                               reported_cost, expected_charge):
    import httpx2

    root = tmp_path / 'study'
    approval(root)
    terminal = call('finish', reason='no_useful_action', interpretation='No defensible contrast emerged.')

    def send(url, **options):
        body = options['json']
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'id': 'generation-fixture', 'model': body['model'], 'provider': 'OpenAI',
            'usage': {'prompt_tokens': 100, 'completion_tokens': 20, 'cost': reported_cost},
            'choices': [{'finish_reason': 'tool_calls', 'message': {'tool_calls': terminal.tool_calls}}],
        })

    def no_dispatch(_):
        pytest.fail('Only Coordinator reasoning is authorized in this case.')

    monkeypatch.setattr(httpx2, 'post', send)
    status = run_study(root, reason=OpenRouter('fixture'), case_provider=no_dispatch, candidate=no_dispatch)
    assert status['budget']['attempts_used'] == 1
    assert status['budget']['usd_used'] == expected_charge
    assert verify_study(root)['status'] == status


def test_stubborn_investigation_terminates_with_experimental_capacity_intact(tmp_path):
    root = tmp_path / 'study'
    approval(root)
    offered = []

    def reason(packet):
        names = {item['function']['name'] for item in packet.tools}
        offered.append(names)
        return call('inspect_document', path='docs/agent_architectures/parallel-discovery.md', line=1)

    def no_dispatch(_):
        pytest.fail('No commissioning or evaluation action was requested.')

    status = run_study(root, reason=reason, case_provider=no_dispatch, candidate=no_dispatch)
    assert status['terminal']['reason'] == 'no_useful_action'
    assert status['rounds'] == []
    assert any('commit_round' in names and 'inspect_document' not in names for names in offered)
    assert len(offered) < 20
    assert Decimal(status['budget']['usd_remaining']) >= 4
    assert verify_study(root)['status'] == status


def test_inflight_target_does_not_expose_its_required_control_reserve(tmp_path):
    root = tmp_path / 'study'
    approval(root, desired_cases=2, max_usd='35')
    plan = round_plan()
    plan['cohorts'].append({'name': 'control', 'eligibility': 'Comparable independently commissioned deed',
                            'count': 1, 'minimum': 1, 'control': True,
                            'comparability': 'Same operative act with a separate documentary history.'})

    class IndependentHistories(RecordedCaseTransport):
        volume = 0

        def __call__(self, packet):
            result = super().__call__(packet)
            if packet.stage == 'design':
                self.volume += 1
            if packet.stage == 'author':
                return result.model_copy(update={'output': {**result.output, 'title': f'Volume {self.volume}'}})
            return result

    actions = [call('commit_round', **plan)]
    for cohort in ('target', 'control'):
        actions.extend([
            call('commission', round_id='first', cohort=cohort, slot=cohort, brief='An operative appointment.'),
            call('await_case', round_id='first', slot=cohort),
            call('assess_case', round_id='first', slot=cohort, eligible=True,
                 rationale='The operative appointment is documented.',
                 evidence=[{'source_id': 'deed', 'quote': 'Marta Bell is trustee of Alder Trust.'}]),
        ])
    actions.extend([
        call('evaluate', round_id='first'),
        call('finish', reason='no_useful_action', interpretation='The tested contrast was inconclusive.'),
    ])
    replies = iter(actions)

    def reason(packet):
        last = packet.payload['last_tool_result']
        if last.get('tool') == 'commission' and last['result']['slot'] == 'target':
            attempts = packet.payload['progress']['protected_execution']['attempts']
            if attempts < 46:
                pytest.fail(f'Expected an intact control and paired Run reserve, saw {attempts} attempts')
        return next(replies)

    def candidate(packet):
        return adjudicate(packet) if packet.stage == 'reflection' else discover(packet)

    state = run_study(root, reason=reason, case_provider=IndependentHistories(), candidate=candidate)
    assert state['terminal']['reason'] == 'no_useful_action'
    replay = verify_study(root)['rounds']['first']
    assert set(replay['cohorts']) == {'target', 'control'}
    assert replay['comparison']['right']['operations']['upstream_run_id'] == replay['baseline']


def test_five_case_round_uses_canonical_paired_allowances(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from private_client_graph.research.coordinator.contracts import Commission, Eligibility, RoundPlan, RoundRef, Slot
    from private_client_graph.research.coordinator.study import Study
    from test_benchmark_v5_retained_upstream import usage

    class DistinctCases(RecordedCaseTransport):
        index = 0

        def __call__(self, packet):
            response = super().__call__(packet)
            output = json.loads(json.dumps(response.output)
                                .replace('Marta Bell', f'Marta Bell{self.index}')
                                .replace('family trust review', f'family trust review {self.index}')
                                .replace('dated appointment', f'dated appointment {self.index}'))
            return response.model_copy(update={'output': output})

    root = tmp_path / 'study'
    approval(root, desired_cases=5, attempts=500, max_usd='200')
    provider = DistinctCases()
    plan = round_plan()
    plan['cohorts'][0].update(count=5, minimum=5)

    def candidate(packet):
        if packet.stage == 'reflection':
            return usage({'decisions': []})
        return usage({'relationships': [], 'findings': []})

    with ThreadPoolExecutor(max_workers=1) as executor:
        study = Study(root, executor=executor, case_provider=provider, candidate=candidate)
        study.commit_round(RoundPlan.model_validate(plan))
        for index in range(5):
            provider.index = index
            slot = {'round_id': 'first', 'slot': f'case-{index}'}
            study.commission(Commission(**slot, cohort='target', brief='An operative appointment.'))
            assert study.await_case(Slot(**slot))['disposition'] == 'admitted'
            study.assess_case(Eligibility(**slot, eligible=True, rationale='The deed states the appointment.',
                                          evidence=[{'source_id': 'deed',
                                                     'quote': f'Marta Bell{index} is trustee of Alder Trust.'}]))
        study.evaluate(RoundRef(round_id='first'))
    result = verify_study(root)['rounds']['first']
    assert result['comparison']['classification'] == 'controlled_intervention'
    assert len(result['cases']) == 5


def test_committed_round_restores_exploration_without_changing_replay(tmp_path):
    root = tmp_path / 'study'
    approval(root, max_usd='80')
    offered = []

    def reason(packet):
        names = {item['function']['name'] for item in packet.tools}
        stalled = packet.payload['progress']['turns_without_experimental_progress']
        offered.append((names, stalled))
        if packet.payload['study_status']['rounds']:
            assert stalled == 0 and 'inspect_document' in names
            return call('finish', reason='no_useful_action', interpretation='The comparison has been committed.')
        if 'inspect_document' in names:
            return call('inspect_document', path='docs/agent_architectures/parallel-discovery.md', line=1)
        assert 'commit_round' in names and stalled == 8
        return call('commit_round', **round_plan())

    def no_dispatch(_):
        pytest.fail('Only the substituted Coordinator reasoning transport is used.')

    status = run_study(root, reason=reason, case_provider=no_dispatch, candidate=no_dispatch)
    assert status['rounds'] == ['first']
    assert [stalled for _, stalled in offered] == [*range(9), 0]
    assert verify_study(root)['status'] == status
