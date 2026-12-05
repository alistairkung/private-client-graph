"""Rehearse an unattended campaign at the production entry point without provider network access."""

from argparse import Namespace
import json

import httpx
import pytest

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.coordinator import __main__ as cli, rsi_campaign, rsi_contracts, rsi_live_graphs
from private_client_graph.research.coordinator.authority import ProviderLimits, verify_study_inputs
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_PROFILE
from private_client_graph.research.coordinator.rsi_contracts import (
    CampaignPolicy, LiveFixedPolicy, RsiStudyPolicy, StandingRequirements, TeamAllowance,
)
from private_client_graph.research.coordinator.study import study_directory
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence import assessment
from private_client_graph.rsi.execution import Exchange, Observation

from test_coordinator_rsi_implementation import _APPLICATION, _owner_grant, _stubs
from test_research_coordinator import call
from test_rsi_improvement_study import _authorization, intervention_plan
from test_rsi_live_fixed_entrypoint import _candidate_rows, _reasoning_frames, v4_archive
from test_semantic_evidence import _response


@pytest.mark.parametrize('scenario', ('adapt', 'resume', 'cancel', 'decline', 'deadline', 'spending_limit', 'integrity'))
def test_unattended_campaign(tmp_path, monkeypatch, v4_archive, scenario):
    root = tmp_path / 'study'
    custody, _, _ = v4_archive
    scope = publish_snapshot(root, SnapshotSelection(v4_development=('v4_a0',),
                             rationale='Original-qualified development fixture'), v4_custody=custody)
    template = _owner_grant(tmp_path)
    baseline = template.request.parent
    monkeypatch.setattr(rsi_contracts, 'HACKATHON_BASELINE', baseline)
    acceptance = tmp_path / 'acceptance.json'
    acceptance.write_text(json.dumps({key: row.model_dump(mode='json')
                                      for key, row in template.test_authority.acceptance.items()}))
    acceptance.chmod(0o600)
    campaign = CampaignPolicy(root=root, team=TeamAllowance(direction=2, analysis=3, design=3, selection=3, recovery=2),
                              implementation_recoveries=1, review_requests=2, interpretation_requests=2)
    live = LiveFixedPolicy(acceptance_file=acceptance, acceptance_sha256=checksum(acceptance.read_bytes()),
                           judge_calls_per_architecture=8, evaluation_seconds=60, max_rounds=2, campaign=campaign)
    policy = RsiStudyPolicy(mode='fixed', fixed_snapshot=scope.digest, repository=template.repository,
                            baseline=baseline, baseline_tree=template.parent_tree, image=template.image,
                            regression_tests=3, implementation_attempts=2, live=live, coding_profile='compacting-v1',
                            standing=StandingRequirements(graph_f1=0, evidence_adjusted_f1=0, maximum_unavailable=0))
    spec = _authorization(root, policy, reasoning_profile=DIRECT_PROFILE, attempts=43 if scenario == 'spending_limit' else 200,
                          provider_limits=ProviderLimits(deepseek=35), deadline=None, dispatch_window_seconds=22_000)
    if scenario == 'adapt':
        other_root = tmp_path / 'other-study'
        publish_snapshot(other_root, scope.selection, v4_custody=custody)
        with pytest.raises(ValueError, match='single frozen execution root'):
            verify_study_inputs(other_root, spec)
    env_file = tmp_path / 'trusted.env'
    env_file.write_text('DEEPSEEK_API_KEY=substituted-deepseek\n')
    env_file.chmod(0o600)
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    monkeypatch.setattr(cli, '_clean_checkout', lambda: None)
    coding, graphs, judgments, research = [], [], [], []
    edits = {}

    def mark_coding_attempt():
        edits[_APPLICATION] = f'VALUE = {len(coding)}\n'.encode()

    _stubs(monkeypatch, edits=edits, after_delivery=mark_coding_attempt)

    cycle = -1
    design_calls = 0

    def reason_action(data):
        nonlocal cycle, design_calls
        payload = json.loads(data['messages'][-1]['content'])['documentary_input']
        tools = {tool['function']['name'] for tool in data['tools']}
        assert tools.isdisjoint({'commission', 'implement_rsi', 'evaluate', 'promote_candidate'})
        assert str(env_file) not in str(data) and 'substituted-deepseek' not in str(data)
        if 'submit_implementation_review' in tools:
            assert set(payload) == {'grant', 'round_commitment', 'intervention', 'contrast', 'admission',
                                    'candidate', 'parent', 'sealed_diff', 'last_tool_result'}
            if scenario == 'spending_limit' and research.count('submit_implementation_review') == 0:
                return call('submit_implementation_review', verdict='unfaithful', rationale='Review requires evidence.',
                            discrepancies=[])
            assert len(data['messages']) == 2 or scenario == 'spending_limit'
            wrong = cycle == 0 and len(coding) == 1
            return call('submit_implementation_review', verdict='unfaithful' if wrong else 'faithful',
                        rationale='Review the sealed candidate against its planned contrast.',
                        discrepancies=['The change does not yet implement the requested contrast.'] if wrong else [])
        if 'interpret_experiment' in tools:
            assert payload['verdict'] == ('refuted' if cycle == 0 else 'supported')
            return call('interpret_experiment', decision='retain' if cycle == 0 else 'promote',
                        interpretation='The sealed paired evidence distinguishes the development result.',
                        rationale='The experiment passes its promotion checks.' if cycle else 'The negative result informs the next hypothesis.',
                        remaining_uncertainty='Documentary families are reused development material.')
        if 'delegate_research' in tools:
            cycle += 1
            prefix = payload['history']
            assert prefix['kind'] == ('baseline_only' if cycle == 0 else 'paired_development')
            if cycle == 1:
                assert prefix['prior_rounds'][0]['hypothesis_disposition'] == 'refuted'
                assert prefix['incumbent'] == baseline
            return call('delegate_research', analysis_objective='Interpret the graph failures.',
                        design_objective='Seek a discriminating fixed-roster intervention.')
        if 'submit_analysis' in tools:
            if cycle == 1 and 'read_team_evidence' in tools and 'read_team_evidence' not in research:
                handle = next(handle for handle, label in payload['evidence_labels'].items()
                              if handle.startswith('candidate-code-') and label == _APPLICATION)
                assert 'candidate-patch' in payload['available_evidence']
                return call('read_team_evidence', evidence=handle, decision_relevance='Inspect the candidate mechanism.')
            return call('submit_analysis', disposition='usable',
                        facts=[{'observation': 'Canonical results differ in delivery.', 'evidence': ['comparison']}],
                        recurring_patterns=[], mechanisms=[{'possible_explanation': 'An extraction constraint limits delivery.',
                            'rival': 'Document interpretation may explain the gap.', 'evidence': ['comparison'],
                            'attribution_limit': 'One synthetic development history.'}],
                        limitations='The fixture is not representative of the wider population.', open_questions=[])
        if 'submit_proposals' in tools:
            design_calls += 1
            proposal = intervention_plan() | {'round_id': f'cycle-{cycle}', 'run_seconds': 60, 'judge_calls': 8,
                                               'outcome': {'metric': 'graph_f1', 'support_at_least': 0.01,
                                                           'disconfirm_at_most': 0}}
            if cycle == 1:
                proposal['intervention'].update(parent='candidate:cycle-0', comparator='incumbent',
                                                parent_rationale='Use the admitted branch for a competing contrast.')
            if design_calls == 1 and scenario != 'decline':
                proposal['outcome']['support_at_least'] = 1.01
            if design_calls == 2:
                assert payload['last_tool_result']['status'] == 'rejected'
            return call('submit_proposals', proposals=[] if scenario == 'decline' else [{
                'kind': 'new', 'proposal_id': 'p', 'round': proposal, 'evidence': ['comparison'],
                'scientific_value': 'Test a concrete explanation against the sealed comparator.',
                'uncertainty': 'One fixed test history.', 'implementation_and_evaluation_requirements': 'Use trusted admission.',
                'inconclusive_if': 'The bounds straddle the target.', 'operational_guardrails': 'Retain delivery.',
            }], interpretation='Preserve the exact comparator.', unresolved_questions=[])
        return call('decide_research', decision='decline' if scenario == 'decline' else 'select',
                    proposal_id=None if scenario == 'decline' else 'p', interpretation='Use the precommitted comparison.',
                    rationale='The most informative proposal is identifiable.', alternatives_considered='Retaining the baseline.',
                    evidence=['comparison'])

    def deepseek(request):
        data = json.loads(request.content)
        assert request.url.host == 'api.deepseek.com'
        assert request.headers['Authorization'] == 'Bearer substituted-deepseek'
        if data.get('reasoning_effort') == 'high':
            assert data['model'] == 'deepseek-v4-pro' and data['thinking'] == {'type': 'enabled'}
            try:
                answer = reason_action(data)
            except Exception as error:
                pytest.fail(str(error))
            identity = f'fixture-{len(research)}'
            research.append(answer.tool_calls[0]['function']['name'])
            if scenario == 'cancel' and research[-1] == 'submit_implementation_review':
                (study_directory(root) / 'cancel.json').write_text('{"reason":"owner_cancelled"}')
            return httpx.Response(200, content=b''.join(_reasoning_frames({
                'id': identity, 'model': data['model'],
                'choices': [{'finish_reason': 'tool_calls', 'message': {
                    'reasoning_content': 'Sealed role-local reasoning.',
                    'tool_calls': [dict(row, id=identity) for row in answer.tool_calls],
                }}], 'usage': {'prompt_tokens': 100, 'completion_tokens': 20,
                              'prompt_cache_hit_tokens': 30, 'prompt_cache_miss_tokens': 70,
                              'completion_tokens_details': {'reasoning_tokens': 10}},
            })), headers={'content-type': 'text/event-stream'})
        if data.get('response_format') == {'type': 'json_object'}:
            judgments.append(request)
            return _response(json.loads(data['messages'][1]['content']))
        packet = {'model': data['model'], 'choices': [], 'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}
        if data.get('stream'):
            coding.append(request)
            return httpx.Response(200, content=f'data: {json.dumps(packet)}\n\ndata: [DONE]\n\n')
        return httpx.Response(200, json=packet)

    def graph(repository, runtime, sources, model, limit, deadline, completion):
        graphs.append(runtime.candidate)
        body = {'model': model, 'messages': [{'role': 'user', 'content': 'Bound documentary input.'}]}
        reply = completion(body)
        rows = _candidate_rows() if cycle == 1 else []
        return Observation(sources_sha256=value_digest([source.model_dump(mode='json') for source in sources]),
            prediction=SourcedExtractionResult.model_validate({'relationships': rows}), outcome='scored',
            exchanges=(Exchange(request=body, response=reply, disposition='substituted'),))

    monkeypatch.setattr(cli.httpx, 'HTTPTransport', lambda **_: httpx.MockTransport(deepseek))
    monkeypatch.setattr(rsi_live_graphs, 'execute', graph)
    command = Namespace(action='run', root=root, env_file=env_file)
    if scenario == 'resume':
        native = assessment._dispatch_for_run
        interrupted = []

        def disconnect(*args, **kwargs):
            receipt = native(*args, **kwargs)
            if cycle == 1 and not interrupted:
                interrupted.append(receipt.request_sha256)
                raise KeyboardInterrupt
            return receipt

        monkeypatch.setattr(assessment, '_dispatch_for_run', disconnect)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        before = len(coding), len(graphs), len(judgments)
        assert before[:2] == (3, 3)
    if scenario == 'integrity':
        native_review = rsi_campaign.review_candidate

        def change_review(study, reason, directory, *args, **kwargs):
            verdict = native_review(study, reason, directory, *args, **kwargs)
            retained = directory / 'campaign-admission.json'
            if retained.exists():
                retained.write_text(json.dumps(read_record(retained) | {'review': '0' * 64}))
            return verdict

        monkeypatch.setattr(rsi_campaign, 'review_candidate', change_review)
        assert cli._dispatch(command)['terminal']['reason'] == 'integrity_stop'
        assert graphs == [baseline]
        return
    if scenario == 'deadline':
        from datetime import datetime, timedelta, timezone

        # The baseline can settle, but the remaining dispatch window cannot safely admit a full cycle.
        monkeypatch.setattr('private_client_graph.research.coordinator.study.dispatch_deadline',
                            lambda *_: datetime.now(timezone.utc) + timedelta(minutes=3))
    status = cli._dispatch(command)
    base = study_directory(root)
    result = cli._dispatch(Namespace(action='verify', root=root))
    before = len(research), len(coding), len(graphs), len(judgments)
    assert cli._dispatch(command) == status
    assert before == (len(research), len(coding), len(graphs), len(judgments))
    assert 'development_commission' not in spec.operations
    assert not list((root / 'v5-cases').glob('*/request.json'))
    assert not list((base / 'capacity').glob('case-*.json'))
    if scenario == 'cancel':
        assert status['terminal']['reason'] == 'owner_cancelled'
        assert graphs == [baseline]
        return
    if scenario in ('decline', 'deadline'):
        assert status['terminal']['reason'] == ('no_useful_action' if scenario == 'decline' else 'limits_reached')
        assert not result['rounds']
        return
    assert result['campaign']['cycles'][0]['incumbent'] == baseline
    assert result['campaign']['cycles'][0]['hypothesis_disposition'] == 'refuted'
    assert result['rounds']['cycle-0']['promotion_eligibility'] == 'ineligible'
    assert read_record(base / 'rounds' / 'cycle-0' / 'initial-review.json')['verdict'] == 'unfaithful'
    assert read_record(base / 'rounds' / 'cycle-0' / 'recovery-review.json')['verdict'] == 'faithful'
    assert status['terminal']['reason'] == 'limits_reached'
    if scenario == 'spending_limit':
        assert len(result['campaign']['cycles']) == 1
        return
    first, second = result['campaign']['cycles']
    assert second['incumbent'] == second['candidate'] and first['candidate'] != second['candidate']
    assert graphs == [baseline, first['candidate'], second['candidate']]
    assert result['rounds']['cycle-1']['lineage']['parent'] == first['candidate']
    assert result['rounds']['cycle-1']['lineage']['comparator'] == baseline
    assert len(coding) == 3 and judgments
    reviewed = base / 'rounds' / 'cycle-0' / 'campaign-admission.json'
    reviewed.write_text(json.dumps(read_record(reviewed) | {'review': '0' * 64}))
    with pytest.raises(JournalIntegrityError, match='sealed independent Campaign Implementation Review'):
        cli._dispatch(Namespace(action='verify', root=root))
