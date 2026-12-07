"""Rehearse an unattended campaign at the production entry point without provider network access."""

from argparse import Namespace
from contextlib import closing
from decimal import Decimal
import json
import sqlite3

import httpx
import pytest

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, locked, read_record
from private_client_graph.research.coordinator import __main__ as cli, rsi_campaign, rsi_contracts, rsi_live_graphs
from private_client_graph.research.coordinator.authority import ProviderLimits, open_grant, preview_study, verify_study_inputs
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_PROFILE
from private_client_graph.research.coordinator.rsi_contracts import (
    CampaignPolicy, LiveFixedPolicy, RsiStudyPolicy, StandingRequirements, TeamAllowance,
)
from private_client_graph.research.coordinator.rsi_discovery import DOCUMENTS
from private_client_graph.research.coordinator.study import study_directory
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence import assessment
from private_client_graph.research.provider_funding import WalletPolicy
from private_client_graph.rsi.contracts import FRONTIER_CODING_MODEL
from private_client_graph.rsi.execution import Exchange, Observation
from private_client_graph.rsi.opencode import _stream

from test_coordinator_rsi_implementation import _APPLICATION, _owner_grant, _stubs
from test_research_coordinator import call
from test_rsi_improvement_study import _authorization, intervention_plan
from test_rsi_live_fixed_entrypoint import _candidate_rows, _reasoning_frames, v4_archive
from test_semantic_evidence import _response


def test_status_projects_pending_and_completed_nodes_from_one_checkpoint_read(tmp_path, monkeypatch):
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.graph import END, START, StateGraph

    from private_client_graph.research.coordinator import rsi_workflow
    from private_client_graph.research.coordinator.rsi_workflow_state import WorkflowState

    monkeypatch.setattr(rsi_workflow, 'study_directory', lambda _: tmp_path)
    builder = StateGraph(WorkflowState)
    stages = ('scientific_feasibility', 'candidate_implementation', 'implementation_review')
    for name in stages:
        builder.add_node(name, lambda _, phase=name: {'phase': phase})
    for left, right in zip((START, *stages), (*stages, END), strict=True):
        builder.add_edge(left, right)
    config = {'configurable': {'thread_id': 'fixture'}}
    with rsi_workflow._checkpoint(tmp_path, create=True) as writer:
        execution = builder.compile(checkpointer=writer)
        execution.invoke({'grant': 'fixture'}, config, interrupt_before=['candidate_implementation'], durability='sync')
        history = SqliteSaver.list

        def complete_implementation_before_listing(saver, *args, **kwargs):
            execution.invoke(None, config, interrupt_before=['implementation_review'], durability='sync')
            return history(saver, *args, **kwargs)

        monkeypatch.setattr(SqliteSaver, 'list', complete_implementation_before_listing)
        status = rsi_workflow.workflow_status(tmp_path, 'fixture', 24)
    assert status['phase'] == 'implementation_review'
    assert status['next_nodes'] == ['implementation_review']
    assert status['last_completed_phase'] == 'candidate_implementation'
    assert status['completed_nodes'] == ['scientific_feasibility', 'candidate_implementation']


@pytest.mark.parametrize(('scenario', 'runner'), [
    (scenario, runner)
    for scenario in ('adapt', 'resume', 'cancel', 'decline', 'deadline', 'spending_limit', 'integrity',
                     'recovery_exhausted', 'continuation', 'selection_recovery', 'selection_recovery_decline')
    for runner in ('native', 'langgraph')
] + [(scenario, 'langgraph') for scenario in (
    'operational_pause', 'research_pause', 'reason_receipt', 'uncertain_reason',
    'baseline_publication', 'cancel_after_baseline', 'selection_publication', 'cancel_after_promotion',
    'enforced_coding', 'frontier', 'frontier_resume', 'discovery', 'discovery_frontier',
    'discovery_read_batches', 'discovery_development',
    'evaluation_first', 'evaluation_exploratory', 'evaluation_measured_parent',
    'evaluation_review_limit', 'evaluation_pages', 'evaluation_unsafe',
    'evaluation_regression', 'evaluation_diagnostics', 'evaluation_v2_unsafe', 'evaluation_cancel_before_review', 'open_cycle_continuation', 'open_cycle_chain',
)])
def test_unattended_campaign(tmp_path, monkeypatch, v4_archive, scenario, runner):
    root = tmp_path / 'study'
    selection_recovery = scenario.startswith('selection_recovery')
    retained_campaign = scenario == 'continuation' or selection_recovery
    discovery = scenario.startswith('discovery')
    development_inference = scenario == 'discovery_development'
    read_batches = scenario == 'discovery_read_batches' or development_inference
    chained = scenario == 'open_cycle_chain'
    open_cycle = scenario.startswith('open_cycle_')
    evaluation_first = scenario.startswith('evaluation_') or open_cycle or development_inference
    diagnostic_measurement = scenario in ('evaluation_diagnostics', 'evaluation_v2_unsafe')
    unsafe_candidate = scenario in ('evaluation_unsafe', 'evaluation_v2_unsafe')
    measured_parent = scenario == 'evaluation_measured_parent'
    exploratory_first = scenario == 'evaluation_exploratory' or open_cycle or measured_parent
    frontier = 'frontier' in scenario
    collaborative = frontier or discovery
    briefing = 'A public synthetic domain briefing for the fictional application.'
    model = FRONTIER_CODING_MODEL if frontier else 'deepseek-v4-pro'
    tmp_path.chmod(0o700)
    custody, _, _ = v4_archive
    scope = publish_snapshot(root, SnapshotSelection(v4_development=('v4_a0',),
                             rationale='Original-qualified development fixture'), v4_custody=custody)
    documents = {path: f'Sealed {handle} for provider-free verification.' for handle, path in DOCUMENTS.items()}
    documents['docs/research-brief.md'] = briefing
    template = _owner_grant(tmp_path, documents=documents if discovery else None)
    baseline = template.request.parent
    monkeypatch.setattr(rsi_contracts, 'HACKATHON_BASELINE', baseline)
    acceptance = tmp_path / 'acceptance.json'
    acceptance.write_text(json.dumps({key: row.model_dump(mode='json')
                                      for key, row in template.test_authority.acceptance.items()}))
    acceptance.chmod(0o600)
    team = TeamAllowance(direction=2, analysis=5 if read_batches else 3, design=3, selection=3, recovery=2)
    campaign = CampaignPolicy(root=root, team=team, research_tool_policy='read-batch-v1' if read_batches else None,
                              implementation_recoveries=1, review_requests=5 if scenario == 'evaluation_pages' else 2,
                              interpretation_requests=2,
                              evaluation_order=('evaluation-first-v2' if diagnostic_measurement else
                                                'evaluation-first-v1' if evaluation_first else None),
                              research_parent_policy='measured-development-v1' if measured_parent else None)
    wallet = None
    if collaborative:
        from private_client_graph.research import provider_funding
        from private_client_graph.research.coordinator.rsi_contracts import CollaborationAllowance

        campaign = campaign.model_copy(update={'research_feedback': True, 'collaboration': CollaborationAllowance(
            coding_usd=12, investigations_per_round=1, investigation_requests=2, investigation_seconds=60,
            architecture_readiness='advisory-v1')})
        if frontier or development_inference:
            wallet = WalletPolicy(directory=tmp_path / 'provider-wallet', deepseek_protected_usd=12, openrouter_protected_usd=12)
        monkeypatch.setattr(provider_funding, 'read_provider_headroom', lambda *_args, **_kwargs: Decimal(100))
    if development_inference:
        campaign = campaign.model_copy(update={'development_requests': 1})
    live = LiveFixedPolicy(acceptance_file=acceptance, acceptance_sha256=checksum(acceptance.read_bytes()),
                           judge_calls_per_architecture=8, evaluation_seconds=60,
                           max_rounds=1 if scenario == 'evaluation_regression' else 2, campaign=campaign)
    policy = RsiStudyPolicy(mode='fixed', fixed_snapshot=scope.digest, repository=template.repository,
                            baseline=baseline, baseline_tree=template.parent_tree, image=template.image,
                            regression_tests=3, implementation_attempts=12 if retained_campaign else (4 if scenario == 'enforced_coding' else 2),
                            live=live, coding_profile=('native-v1' if collaborative else
                                'progress-v2' if scenario == 'enforced_coding' else 'compacting-v1'),
                            coding_model=FRONTIER_CODING_MODEL if frontier else None,
                            starting_architecture='owner-sealed-v1' if discovery else None,
                            research_mode='architecture-discovery-v1' if discovery else None,
                            standing=StandingRequirements(graph_f1=0, evidence_adjusted_f1=0, maximum_unavailable=0))
    spec = _authorization(root, policy, reasoning_profile=DIRECT_PROFILE, rsi_runner=runner, attempts=43 if scenario == 'spending_limit' else 200,
                          provider_limits=ProviderLimits(deepseek=10 if frontier else 35, openrouter=16 if frontier else 0),
                          rolling_funding=wallet, deadline=None, dispatch_window_seconds=35_000 if open_cycle else 22_000)
    if scenario == 'adapt':
        other_root = tmp_path / 'other-study'
        publish_snapshot(other_root, scope.selection, v4_custody=custody)
        with pytest.raises(ValueError, match='single frozen execution root'):
            verify_study_inputs(other_root, spec)
    env_file = tmp_path / 'trusted.env'
    env_file.write_text('DEEPSEEK_API_KEY=substituted-deepseek\n'
                        + ('OPENROUTER_API_KEY=substituted-openrouter\n' if frontier else ''))
    env_file.chmod(0o600)
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
    monkeypatch.setattr(cli, '_clean_checkout', lambda: None)
    coding, graphs, judgments, research = [], [], [], []
    edits = {}

    def mark_coding_attempt():
        edits[_APPLICATION] = f'VALUE = {len(coding)}\n'.encode()
        if scenario == 'evaluation_pages':
            edits[_APPLICATION] += b'# ' + b'analysis ' * 1100 + b'\n'
        if unsafe_candidate:
            edits['private_client_graph/research/unsafe_fixture.py'] = b'VALUE = 1\n'

    _stubs(monkeypatch, edits=edits, model=model, documents=documents if discovery else None,
           after_delivery=(lambda: None) if retained_campaign else mark_coding_attempt,
           use_development=development_inference, acceptance=scenario != 'evaluation_diagnostics')

    cycle = -1
    design_calls = 0
    continuing = False
    correcting_selection = False
    uncertain = []
    doc_reads = set()
    second_cycle_analysis_turns = 0
    if scenario == 'evaluation_review_limit':
        from private_client_graph.research.coordinator import rsi_campaign_review

        monkeypatch.setattr(rsi_campaign_review, 'direct_input_fits', lambda packet: False)

    def reason_action(data):
        nonlocal cycle, design_calls, second_cycle_analysis_turns
        payload = json.loads(data['messages'][-1]['content'])['documentary_input']
        tools = {tool['function']['name'] for tool in data['tools']}
        assert tools.isdisjoint({'commission', 'implement_rsi', 'evaluate', 'promote_candidate'})
        assert str(env_file) not in str(data) and 'substituted-deepseek' not in str(data)
        phase = payload.get('team_phase')
        if discovery and phase is not None:
            assert payload['research_mode'] == 'architecture-discovery-v1'
            assert payload['domain_briefing'] == briefing
            if read_batches:
                assert set(payload['sealed_domain_documents']) <= set(payload['available_evidence'])
            else:
                assert payload['sealed_domain_documents'] == DOCUMENTS
            assert 'foundational capabilities' in data['messages'][0]['content']
            assert 'agentic AI application' in data['messages'][0]['content']
            assert 'DeepSeek Flash' in data['messages'][0]['content']
            if not read_batches and phase not in doc_reads and 'read_team_evidence' in tools:
                doc_reads.add(phase)
                return call('read_team_evidence', evidence='domain-product',
                            decision_relevance='Read the application objective and authorized model interface.')
            received = payload['last_tool_result']
            if received.get('tool') == 'read_team_evidence' and received['result'].get('document'):
                handle = received['result']['evidence']
                assert received['result']['observation']['excerpt'] == documents[DOCUMENTS[handle]]
        elif phase is not None:
            assert 'research_mode' not in payload and 'domain_briefing' not in payload
            assert 'agentic AI application' not in data['messages'][0]['content']
        if 'decide_research' in tools and continuing:
            assert set(payload['prior_analyses']) == set(payload['prior_team_decisions']) == {'cycle-0', 'cycle-1'}
            prior = payload['last_tool_result']
            proposal_id, decision, evidence = 'cycle-1', 'select', ['comparison']
            if correcting_selection:
                properties = data['tools'][0]['function']['parameters']['properties']
                assert properties['evidence']['items']['enum'] == ['comparison', 'cycle-0', 'cycle-1']
                assert properties['proposal_id']['anyOf'][0]['enum'] == ['cycle-1']
                retained = payload['retained_rejected_selection']
                assert retained['submission']['proposal_id'] == 'cycle-1'
                assert retained['submission']['rationale'] == 'Continue the unchanged bounded contrast.'
                assert retained['submission']['evidence'] == ['comparison', 'case-v4_a0']
                issue = (prior or retained['feedback'])['validation_feedback']['issues'][0]
                assert issue['field'] == 'evidence' and issue['code'] == 'unknown_evidence_reference'
                assert all(handle in issue['message'] for handle in ('case-v4_a0', 'comparison', 'cycle-0', 'cycle-1'))
                if not prior:
                    evidence.append('case-v4_a0')
                elif scenario == 'selection_recovery_decline':
                    proposal_id, decision = None, 'decline'
            elif selection_recovery:
                evidence.append('case-v4_a0')
            elif not prior:
                proposal_id = 'unapproved'
            else:
                assert prior['status'] == 'rejected'
                assert prior['validation_feedback']['issues'][0]['code'] == 'unknown_retained_contrast'
            return call('decide_research', decision=decision, proposal_id=proposal_id,
                        interpretation='The earlier baseline comparison remains informative.',
                        rationale='Continue the unchanged bounded contrast.',
                        alternatives_considered='Decline the other contrast.', evidence=evidence)
        if 'submit_implementation_review' in tools and evaluation_first:
            destination = 'second-continuation' if chained else 'continuation'
            active_root = tmp_path / destination if open_cycle and cycle == 1 else root
            directory = study_directory(active_root) / 'rounds' / f'cycle-{cycle}'
            measurement = read_record(directory / 'result.json')
            assert measurement['candidate'] in graphs and measurement['hypothesis_disposition'] == 'untested'
            assert 'comparison' not in payload and 'fidelity_review' not in payload
            assert 'Performance is withheld' in data['messages'][0]['content']
            if diagnostic_measurement:
                diagnostics = payload['implementation_diagnostics']
                assert diagnostics['protected_regression'] == {'exit_code': 0, 'passed_tests': 3}
                assert diagnostics['protected_acceptance'] == {'passed': 0, 'total': 1}
                assert measurement['implementation_diagnostics'] == diagnostics
            else:
                assert 'implementation_diagnostics' not in payload
            if 'sealed_diff_parts' in payload:
                if not payload['last_tool_result']:
                    return call('read_review_artifact', path='.env', revision='parent')
                unread = set(range(1, payload['sealed_diff_parts'] + 1)) - set(payload['inspected_parts'])
                if unread:
                    return call('read_review_artifact', part=min(unread))
                last = payload['last_tool_result'].get('result', {})
                if 'excerpt' not in last:
                    return call('read_review_artifact', path='private_client_graph/candidate.py', revision='parent')
                assert last['path'] == 'private_client_graph/candidate.py' and last['revision'] == 'parent'
            fidelity = 'unfaithful' if exploratory_first and cycle == 0 else 'faithful'
            return call('submit_implementation_review', verdict=fidelity, rationale='Inspect the sealed diff.',
                        discrepancies=['The implementation differs from its specification.'] if fidelity != 'faithful' else [])
        if 'submit_implementation_review' in tools:
            assert set(payload) == {'grant', 'round_commitment', 'intervention', 'contrast', 'admission',
                                    'candidate', 'parent', 'sealed_diff', 'last_tool_result'}
            if scenario == 'spending_limit' and research.count('submit_implementation_review') == 0:
                return call('submit_implementation_review', verdict='unfaithful', rationale='Review requires evidence.',
                            discrepancies=[])
            assert len(data['messages']) == 2 or scenario == 'spending_limit'
            wrong = ((cycle == 0 and len(coding) == 1) or (scenario == 'recovery_exhausted' and cycle == 1)
                     or (retained_campaign and not continuing))
            return call('submit_implementation_review', verdict='unfaithful' if wrong else 'faithful',
                        rationale='Review the sealed candidate against its planned contrast.',
                        discrepancies=['The change does not yet implement the requested contrast.'] if wrong else [])
        if 'interpret_experiment' in tools:
            if scenario == 'evaluation_diagnostics':
                assert payload['verdict'] == ('refuted' if cycle == 0 else 'supported')
                assert payload['measurement_classification'] == 'faithful'
                return call('interpret_experiment', decision='retain', interpretation='Keep the measured result.',
                            rationale='The sealed diagnostics did not qualify the candidate for admission.',
                            remaining_uncertainty='A later experiment can address the cause of the failed diagnostics.')
            if evaluation_first and (scenario == 'evaluation_review_limit' or
                                     exploratory_first and cycle == 0):
                assert payload['verdict'] == 'untested' and payload['measurement_classification'] == 'exploratory'
                attempted = payload['last_tool_result'].get('status') == 'rejected'
                decision = 'promote' if exploratory_first and not attempted else 'retain'
                return call('interpret_experiment', decision=decision, interpretation='Record this empirical observation.',
                            rationale='Fidelity was not established.', remaining_uncertainty='Run a revised contrast.')
            if measured_parent:
                assert cycle == 1
                return call('interpret_experiment', decision='retain', interpretation='Continue observing this contrast.',
                            rationale='Retain the original incumbent.', remaining_uncertainty='One development history.')
            assert payload['verdict'] == ('refuted' if cycle == 0 else 'supported')
            return call('interpret_experiment', decision='retain' if cycle == 0 else 'promote',
                        interpretation='The sealed paired evidence distinguishes the development result.',
                        rationale='The experiment passes its promotion checks.' if cycle else 'The negative result informs the next hypothesis.',
                        remaining_uncertainty='Documentary families are reused development material.')
        if 'delegate_research' in tools:
            cycle += 1
            prefix = payload['history']
            if discovery:
                roadmap = prefix['architecture_roadmap']
                assert roadmap['incumbent_status'] == 'starting_architecture'
                expected = ['cycle-0'] if cycle else []
                assert [row['round'] for row in roadmap['experiments']] == expected
            if retained_campaign and cycle == 1:
                assert prefix['prior_rounds'][0]['hypothesis_disposition'] == 'untested'
                return call('delegate_research', analysis_objective='Review the unsuccessful coding.',
                            design_objective='Consider an alternative comparison against the baseline.')
            assert prefix['kind'] == ('baseline_only' if cycle == 0 or unsafe_candidate else 'paired_development')
            if cycle == 1:
                exploratory = (exploratory_first or unsafe_candidate or scenario == 'evaluation_review_limit')
                assert prefix['prior_rounds'][0]['hypothesis_disposition'] == ('untested' if exploratory else 'refuted')
                if exploratory_first or scenario == 'evaluation_review_limit':
                    assert prefix['kind'] == 'paired_development' and prefix['measurement_classification'] == 'exploratory'
                assert prefix['incumbent'] == baseline
            return call('delegate_research', analysis_objective='Interpret the graph failures.',
                        design_objective='Seek a discriminating fixed-roster intervention.')
        if 'submit_analysis' in tools:
            if read_batches and cycle == 1:
                second_cycle_analysis_turns += 1
                read = _second_cycle_read(data, payload, tools, second_cycle_analysis_turns)
                if read is not None:
                    return read
            if (not retained_campaign and cycle == 1 and not unsafe_candidate
                    and 'read_team_evidence' in tools and research.count('read_team_evidence') < (2 if chained else 1)):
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
            if read_batches and cycle == 1:
                assert payload['analysis_handoff']['disposition'] == 'usable'
                assert payload['analysis_handoff']['facts'][0]['evidence'] == ['comparison']
                assert any(handle.startswith('candidate-code-') for handle in payload['acquired_evidence'])
            design_calls += 1
            proposal = intervention_plan() | {'round_id': f'cycle-{cycle}', 'run_seconds': 60, 'judge_calls': 8,
                                               'outcome': {'metric': 'graph_f1', 'support_at_least': 0.01,
                                                           'disconfirm_at_most': 0}}
            if discovery and cycle == 0:
                proposal['hypothesis']['mechanism'] = 'The executable baseline has no relationship delivery capability.'
                proposal['intervention']['specification'] = 'Establish an observable, document-supported foundational capability.'
            if (not retained_campaign and not open_cycle and not diagnostic_measurement and not unsafe_candidate
                    and cycle == 1 and scenario not in ('evaluation_exploratory', 'evaluation_review_limit')):
                proposal['intervention'].update(parent='candidate:cycle-0', comparator='incumbent',
                                                parent_rationale='Use the admitted branch for a competing contrast.')
            if measured_parent and cycle == 1:
                assert 'candidate:cycle-0' in payload['fixed_round_terms']['parent_selectors']
                assert payload['history']['incumbent'] == baseline
                proposal['intervention'].update(parent='candidate:cycle-0', comparator='parent',
                                                parent_rationale='Build on the measured exploratory candidate.')
                proposal['outcome'].update(support_at_least=0, disconfirm_at_most=-0.1)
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
        if chained and request.extensions.get('timeout', {}).get('read') == 1800:
            payload = json.loads(data['messages'][-1]['content'])['documentary_input']
            offered = [tool['function']['name'] for tool in data.get('tools', [])]
            if 'submit_analysis' in offered:
                assert data['reasoning_effort'] == 'low'
                assert offered == ['submit_analysis']
                assert 'columns' in payload['paired_roster_summary']
                assert payload['acquired_evidence']
            else:
                assert data['reasoning_effort'] == 'high'
            assert data['thinking'] == {'type': 'enabled'}
            assert data['max_tokens'] == 32768
        assert request.url.host == 'api.deepseek.com'
        assert request.headers['Authorization'] == 'Bearer substituted-deepseek'
        if data.get('reasoning_effort') in ('high', 'low'):
            assert data['model'] == 'deepseek-v4-pro' and data['thinking'] == {'type': 'enabled'}
            if scenario == 'uncertain_reason' and not uncertain:
                uncertain.append(request)
                raise httpx.ReadTimeout('Delivery could not be established')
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
                    'tool_calls': [dict(row, id=identity if len(answer.tool_calls) == 1 else f'{identity}-{index}')
                                   for index, row in enumerate(answer.tool_calls)],
                }}], 'usage': {'prompt_tokens': 100, 'completion_tokens': 20,
                              'prompt_cache_hit_tokens': 30, 'prompt_cache_miss_tokens': 70,
                              'completion_tokens_details': {'reasoning_tokens': 10}},
            })), headers={'content-type': 'text/event-stream'})
        if data.get('response_format') == {'type': 'json_object'}:
            judgments.append(request)
            return _response(json.loads(data['messages'][1]['content']))
        packet = {'model': data['model'], 'choices': [], 'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}
        if data.get('stream'):
            if scenario == 'enforced_coding' and not coding:
                workflow = cli._dispatch(Namespace(action='status', root=root))['workflow']
                assert workflow['phase'] == 'candidate_implementation'
                assert workflow['next_nodes'] == ['candidate_implementation']
                assert workflow['last_completed_phase'] == 'scientific_feasibility'
                assert {'baseline_evaluation', 'coordinator_selection'} <= set(workflow['completed_nodes'])
                assert workflow['checkpoint']['id'] and workflow['checkpoint']['saved_at']
                assert workflow['checkpoint']['state'] == 'pending' and workflow['dispatch_deadline']
                job, = workflow['coding']
                assert job['state'] == 'running'
                assert job['requests'] == {'limit': 4, 'reserved': 1, 'completed': 0, 'failed': 0, 'uncertain': 0,
                                            'unsettled': 1, 'remaining': 3}
                assert job['progress']['last_observation'] == {
                    'phase': 'edit', 'requests_remaining_after': 3, 'edit_attempt_observed': False,
                    'workspace_changed': False}
            coding.append(request)
            return httpx.Response(200, content=f'data: {json.dumps(packet)}\n\ndata: [DONE]\n\n')
        return httpx.Response(200, json=packet)

    def graph(repository, runtime, sources, model, limit, deadline, completion, *, classify_process_exit=False):
        assert classify_process_exit is diagnostic_measurement
        graphs.append(runtime.candidate)
        digest = value_digest([source.model_dump(mode='json') for source in sources])
        if scenario == 'evaluation_diagnostics' and cycle == 0 and runtime.candidate != baseline:
            return Observation(sources_sha256=digest, outcome='execution_failure', exchanges=())
        body = {'model': model, 'messages': [{'role': 'user', 'content': 'Bound documentary input.'}]}
        reply = completion(body)
        if scenario == 'evaluation_regression' and runtime.candidate == baseline:
            rows = _candidate_rows()[:1]
        elif retained_campaign:
            rows = _candidate_rows() if continuing else _candidate_rows()[:1]
        else:
            improves = cycle == 1 or exploratory_first and runtime.candidate != baseline
            rows = _candidate_rows() if improves else []
        return Observation(sources_sha256=digest,
            prediction=SourcedExtractionResult.model_validate({'relationships': rows}), outcome='scored',
            exchanges=(Exchange(request=body, response=reply, disposition='substituted'),))

    def send_provider(request):
        if request.url.host != 'openrouter.ai':
            return deepseek(request)
        assert frontier and request.headers['Authorization'] == 'Bearer substituted-openrouter'
        body = json.loads(request.content)
        assert body['model'] == FRONTIER_CODING_MODEL
        assert body['reasoning'] == {'effort': 'high'} and body['provider']['only'] == ['anthropic']
        assert 'substituted-openrouter' not in str(body) and 'substituted-deepseek' not in str(body)
        coding.append(request)
        frames = []
        for line in _stream({'content': 'Provider-free coding response.'}, model, len(coding)).splitlines():
            if not line.startswith('data: ') or line == 'data: [DONE]':
                continue
            frame = json.loads(line[6:]) | {'provider': 'Anthropic'}
            if 'usage' in frame:
                frame['usage']['cost'] = 0.0008
            frames.append('data: ' + json.dumps(frame))
        return httpx.Response(200, content='\n\n'.join([*frames, 'data: [DONE]']) + '\n\n')

    monkeypatch.setattr(cli.httpx, 'HTTPTransport', lambda **_: httpx.MockTransport(send_provider))
    monkeypatch.setattr(cli.httpx, 'AsyncHTTPTransport', lambda **_: httpx.MockTransport(send_provider))
    monkeypatch.setattr(rsi_live_graphs, 'execute', graph)
    command = Namespace(action='run', root=root, env_file=env_file)
    if open_cycle:
        return _assert_open_cycle_continues(tmp_path, root, env_file, spec, custody, scope, command,
                                            monkeypatch, research, graphs, coding, chained=chained)
    if runner == 'langgraph' and scenario == 'adapt':
        checkpoint = study_directory(root) / 'rsi-workflow-v1.sqlite'
        checkpoint.touch(mode=0o600)
        assert cli._dispatch(Namespace(action='status', root=root))['workflow']['phase'] == 'authorized'
        assert checkpoint.stat().st_size == 0
    if scenario in ('baseline_publication', 'cancel_after_baseline', 'selection_publication'):
        from private_client_graph.research.coordinator import rsi_workflow_campaign, study

        module, name = ((study, 'baseline-result.json') if scenario != 'selection_publication'
                        else (rsi_workflow_campaign, 'selection.json'))
        _interrupt_publication(monkeypatch, module, name)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        assert graphs == [baseline]
        if scenario == 'cancel_after_baseline':
            before_cancel = len(research), len(coding), len(graphs), len(judgments)
            cli._dispatch(Namespace(action='cancel', root=root))
        command.action = 'resume'
    if scenario == 'evaluation_cancel_before_review':
        from private_client_graph.research.coordinator import rsi_workflow_campaign

        native_evaluate = rsi_workflow_campaign._Campaign.evaluate

        def disconnect_after_measurement(self, state):
            native_evaluate(self, state)
            raise KeyboardInterrupt

        monkeypatch.setattr(rsi_workflow_campaign._Campaign, 'evaluate', disconnect_after_measurement)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        pending = cli._dispatch(Namespace(action='verify', root=root))['rounds']['cycle-0']
        assert pending['measurement_classification'] == 'awaiting_fidelity_review'
        assert pending['hypothesis_disposition'] == 'untested'
        assert pending['promotion_eligibility'] == 'ineligible'
        cli._dispatch(Namespace(action='cancel', root=root))
        command.action = 'resume'
        assert cli._dispatch(command)['terminal']['reason'] == 'owner_cancelled'
        closed = cli._dispatch(Namespace(action='verify', root=root))
        assert closed['rounds']['cycle-0'] == pending and not closed['promotions']
        assert 'submit_implementation_review' not in research and len(graphs) == 2
        return
    if scenario == 'cancel_after_promotion':
        from private_client_graph.research.coordinator.study import Study

        promote = Study.promote_candidate

        def disconnect_after_promotion(self, action):
            promote(self, action)
            raise KeyboardInterrupt

        monkeypatch.setattr(Study, 'promote_candidate', disconnect_after_promotion)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        before_cancel = len(research), len(coding), len(graphs), len(judgments)
        cli._dispatch(Namespace(action='cancel', root=root))
        command.action = 'resume'
    if scenario in ('resume', 'operational_pause', 'frontier_resume'):
        native = assessment._dispatch_for_run
        interrupted = []

        def disconnect(*args, **kwargs):
            receipt = native(*args, **kwargs)
            if cycle == 1 and not interrupted:
                interrupted.append(receipt.request_sha256)
                if scenario == 'operational_pause':
                    raise TimeoutError('Simulated transient local I/O after authorizing Evaluation')
                raise KeyboardInterrupt
            return receipt

        monkeypatch.setattr(assessment, '_dispatch_for_run', disconnect)
        if scenario in ('resume', 'frontier_resume'):
            with pytest.raises(KeyboardInterrupt):
                cli._dispatch(command)
        else:
            paused = cli._dispatch(command)
            assert paused['workflow']['operator_interrupts'] == [
                {'reason': 'transient_local_io', 'phase': 'paired_evaluation'}]
            before = len(coding), len(graphs), len(judgments)
            assert cli._dispatch(command) == paused
            assert before == (len(coding), len(graphs), len(judgments))
        if runner == 'langgraph':
            command.action = 'resume'
        assert (len(coding), len(graphs)) == (3, 3)
    if scenario == 'research_pause':
        from private_client_graph.research.coordinator import rsi_workflow_campaign

        dispatch = rsi_workflow_campaign.dispatch_team_turn

        def disconnect_role(*args, **kwargs):
            outcome = dispatch(*args, **kwargs)
            if len(research) == 1:
                raise BlockingIOError('Simulated local I/O after sealing the direction')
            return outcome

        monkeypatch.setattr(rsi_workflow_campaign, 'dispatch_team_turn', disconnect_role)
        paused = cli._dispatch(command)
        assert paused['workflow']['operator_interrupts'] == [
            {'reason': 'transient_local_io', 'phase': 'coordinator_direction'}]
        assert research == ['delegate_research']
        assert cli._dispatch(command) == paused
        command.action = 'resume'
    if scenario == 'reason_receipt':
        from private_client_graph.research.coordinator import agent

        retain = agent._retain_reason_completion
        interrupted = False

        def disconnect_before_receipt(*args, **kwargs):
            nonlocal interrupted
            if not interrupted:
                interrupted = True
                raise KeyboardInterrupt
            return retain(*args, **kwargs)

        monkeypatch.setattr(agent, '_retain_reason_completion', disconnect_before_receipt)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        assert research == ['delegate_research']
        command.action = 'resume'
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
    assert cli._dispatch(Namespace(action='status', root=root)) == status
    assert cli._dispatch(command) == status
    if runner == 'langgraph':
        assert status['workflow']['runner'] == 'langgraph'
        assert status['workflow']['operator_interrupts'] == []
        checkpoint = study_directory(root) / 'rsi-workflow-v1.sqlite'
        assert checkpoint.stat().st_mode & 0o077 == 0
        with closing(sqlite3.connect(f'{checkpoint.as_uri()}?mode=ro', uri=True)) as database:
            namespaces = database.execute('SELECT DISTINCT checkpoint_ns FROM checkpoints').fetchall()
        assert all(namespace == '' or namespace.startswith('research_team:') for namespace, in namespaces)
        checkpoint.rename(checkpoint.with_suffix('.retained-sqlite'))
        assert cli._dispatch(Namespace(action='verify', root=root)) == result
    if scenario in ('reason_receipt', 'research_pause', 'uncertain_reason'):
        assert research.count('delegate_research') == 2
    if scenario == 'uncertain_reason':
        assert len(uncertain) == 1
        assert read_record(study_directory(root) / 'turns/000000/outcome.json')['status'] == 'provider_attempt_unavailable'
    assert before == (len(research), len(coding), len(graphs), len(judgments))
    if read_batches:
        assert second_cycle_analysis_turns == 5
        roles = [read_record(base / 'turns' / f'{index:06d}' / 'outcome.json') for index in range(101, 107)]
        assert [(row['status'], row.get('tool')) for row in roles] == [
            ('rejected', None), ('rejected', None), ('accepted', 'read_team_evidence'),
            ('accepted', 'read_team_evidence'), ('accepted', 'submit_analysis'), ('accepted', 'submit_proposals')]
        assert roles[2]['result']['observations'][0] == roles[3]['result']
    assert 'development_commission' not in spec.operations
    assert not list((root / 'v5-cases').glob('*/request.json'))
    assert not list((base / 'capacity').glob('case-*.json'))
    if scenario == 'cancel_after_baseline':
        assert status['terminal']['reason'] == 'owner_cancelled'
        assert before_cancel == (len(research), len(coding), len(graphs), len(judgments))
        assert result['fixed_baseline']['state'] == 'complete'
        assert not result['rounds']
        return
    if scenario == 'cancel_after_promotion':
        assert status['terminal']['reason'] == 'owner_cancelled'
        assert before_cancel == (len(research), len(coding), len(graphs), len(judgments))
        assert len(result['campaign']['cycles']) == 2
        assert result['campaign']['incumbent'] == result['promotions'][0]['to']
        return
    if measured_parent:
        from private_client_graph.rsi.git_store import git

        assert status['terminal']['reason'] == 'limits_reached'
        first, second = (result['rounds'][f'cycle-{i}'] for i in range(2))
        assert first['measurement_classification'] == 'exploratory' and first['hypothesis_disposition'] == 'untested'
        assert first['promotion_eligibility'] == 'ineligible'
        assert result['campaign']['incumbent'] == baseline and not result['promotions']
        assert second['lineage']['parent'] == second['lineage']['comparator'] == first['candidate']
        assert second['lineage']['incumbent'] == baseline
        assert second['baseline'] == first['treatment']
        assert git(policy.repository, 'rev-parse', f"{second['candidate']}^").decode().strip() == first['candidate']
        assert len(graphs) == 3 and graphs == [baseline, first['candidate'], second['candidate']]
        return
    if scenario == 'cancel':
        assert status['terminal']['reason'] == 'owner_cancelled'
        assert graphs == [baseline]
        return
    if scenario in ('decline', 'deadline'):
        assert status['terminal']['reason'] == ('no_useful_action' if scenario == 'decline' else 'limits_reached')
        assert not result['rounds']
        if runner == 'langgraph' and scenario == 'decline':
            (base / 'fixed-baseline' / 'baseline-result.json').unlink()
            with pytest.raises(FileNotFoundError):
                cli._dispatch(Namespace(action='verify', root=root))
        return
    if retained_campaign:
        assert all(row['hypothesis_disposition'] == 'untested' for row in result['campaign']['cycles'])
        assert len(result['campaign']['selections']) == 2 and graphs == [baseline]
        next_root = _prepare_retained_campaign(root, tmp_path, scope, custody, spec, result)
        continuing = True
        if selection_recovery:
            stopped_root = next_root
            stopped_status = cli._dispatch(Namespace(action='run', root=stopped_root, env_file=env_file))
            assert stopped_status['terminal']['reason'] == 'progress_limit'
            assert len(coding) == before[1] and graphs == [baseline]
            stopped_report = cli._dispatch(Namespace(action='verify', root=stopped_root))
            assert stopped_report['campaign']['selections'][0]['state'] == 'exhausted'
            stopped_owner, _ = open_grant(stopped_root)
            next_root = _prepare_retained_campaign(stopped_root, tmp_path, scope, custody, stopped_owner,
                                                  stopped_report, correction=True)
            correcting_selection = True
            before = len(research), len(coding), len(graphs), len(judgments)
            if scenario == 'selection_recovery_decline':
                status = cli._dispatch(Namespace(action='run', root=next_root, env_file=env_file))
                assert status['terminal']['reason'] == 'no_useful_action' and not status['rounds']
                assert len(coding) == before[1] and graphs == [baseline]
                declined = cli._dispatch(Namespace(action='verify', root=next_root))
                assert declined['campaign']['selections'][0]['state'] == 'declined'
                assert cli._dispatch(Namespace(action='verify', root=stopped_root)) == stopped_report
                return
        _exercise_progress_relay(monkeypatch, mark_coding_attempt)
        assert cli._dispatch(Namespace(action='run', root=next_root, env_file=env_file))['terminal']['reason'] == 'limits_reached'
        verified = cli._dispatch(Namespace(action='verify', root=next_root))
        assert list(verified['rounds']) == ['cycle-1']
        assert verified['rounds']['cycle-1']['precommitment'] == value_digest(
            result['campaign']['selections'][1]['plan'])
        assert verified['rounds']['cycle-1']['hypothesis_disposition'] == 'supported'
        assert verified['promotions'][0]['round_id'] == 'cycle-1'
        assert verified['fixed_baseline']['operations']['attempts'] == 0 and len(graphs) == 2
        assert len(coding) - before[1] == 12
        assert research[before[0]:].count('decide_research') == 2
        next_round = study_directory(next_root) / 'rounds' / 'cycle-1'
        assert (next_round / 'coding-recovery.json').is_file()
        assert read_record(next_round / 'campaign-admission.json')['job'].endswith('repair-cycle-1')
        replayed = cli._dispatch(Namespace(action='run', root=next_root, env_file=env_file))
        assert replayed['terminal']['rounds'] == ['cycle-1'] and len(coding) - before[1] == 12
        owner, _ = open_grant(next_root)
        competing = preview_study(owner.spec.model_copy(update={
            'dispatch_window_seconds': owner.spec.dispatch_window_seconds - 1,
        }))
        with pytest.raises(JournalIntegrityError, match='already transferred'):
            verify_study_inputs(next_root, competing)
        assert cli._dispatch(Namespace(action='verify', root=root)) == result
        if selection_recovery:
            assert cli._dispatch(Namespace(action='verify', root=stopped_root)) == stopped_report
        return
    if evaluation_first:
        if scenario == 'evaluation_regression':
            first = result['rounds']['cycle-0']
            assert first['comparison']['deltas']['graph_f1'] < 0
            assert first['measurement_classification'] == 'faithful'
            assert first['hypothesis_disposition'] == 'refuted' and not result['promotions']
            return
        assert len(result['campaign']['cycles']) == 2
        if unsafe_candidate:
            assert graphs == [baseline] and not list((base / 'rounds').glob('*/campaign-measurement.json'))
            assert all(outcome['hypothesis_disposition'] == 'untested' for outcome in result['rounds'].values())
            return
        first, second = (result['rounds'][f'cycle-{index}'] for index in range(2))
        assert graphs == [baseline, first['candidate'], second['candidate']]
        assert len(coding) == 2
        if development_inference:
            operations = sorted((base / 'capacity').glob('rsi-development-*.json'))
            assert len(operations) == 2
            for record in operations:
                assert read_record(record)['provider'] == 'deepseek'
                assert read_record(base / 'settled' / record.name) == {
                    'attempts': 1, 'usd': '0.000054'}
            assert status['funding']['openrouter']['verified_usd'] == '0'
        assert 'campaign-measurement.json' in {path.name for path in (base / 'rounds' / 'cycle-0').iterdir()}
        assert not list((base / 'rounds').glob('*/coding-recovery.json'))
        if scenario == 'evaluation_diagnostics':
            cases = first['comparison']['right']['cases']
            assert len(cases) == 1 and cases[0]['outcome'] == cases[0]['operational_failure'] == 'execution_failure'
            assert cases[0]['fn'] and not cases[0]['tp']
            assert second['comparison']['right']['graph_f1'] > second['comparison']['left']['graph_f1']
            assert (first['hypothesis_disposition'], second['hypothesis_disposition']) == ('refuted', 'supported')
            for outcome in (first, second):
                assert outcome['measurement_classification'] == 'faithful'
                assert outcome['fidelity_review']['verdict'] == 'faithful'
                assert outcome['promotion_eligibility'] == 'ineligible'
            assert not result['promotions'] and not list((base/'rounds').glob('*/campaign-admission.json'))
            return
        assert first['hypothesis_disposition'] == (
            'untested' if scenario in ('evaluation_exploratory', 'evaluation_review_limit') else 'refuted')
        assert first['promotion_eligibility'] == 'ineligible'
        if scenario == 'evaluation_pages':
            assert 'read_review_artifact' in research and first['fidelity_review']['verdict'] == 'faithful'
        if scenario == 'evaluation_exploratory':
            assert first['comparison']['deltas']['graph_f1'] > 0
            assert first['measurement_classification'] == 'exploratory'
            assert research.count('interpret_experiment') == 3
        if scenario == 'evaluation_review_limit':
            assert not result['promotions'] and second['measurement_classification'] == 'exploratory'
            return
        assert second['hypothesis_disposition'] == 'supported' and second['promotion_eligibility'] == 'eligible'
        assert result['promotions'][0]['to'] == second['candidate']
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
    if scenario == 'recovery_exhausted':
        assert second['state'] == 'operational_failure' and second['hypothesis_disposition'] == 'untested'
        assert status['terminal']['partial_rounds'] == []
        assert not (base / 'rounds' / 'cycle-1' / 'coding-recovery.json').exists()
        assert len(coding) == 3 and graphs == [baseline, first['candidate']]
        return
    assert second['incumbent'] == second['candidate'] and first['candidate'] != second['candidate']
    assert graphs == [baseline, first['candidate'], second['candidate']]
    assert result['rounds']['cycle-1']['lineage']['parent'] == first['candidate']
    assert result['rounds']['cycle-1']['lineage']['comparator'] == baseline
    assert len(coding) == 3 and judgments
    if discovery:
        if not read_batches:
            assert doc_reads == {'direction', 'analysis', 'design', 'selection'}
        briefing_file = base / 'brief.json'
        original = briefing_file.read_bytes()
        record = json.loads(original)
        record['references']['README.md'] = 'Substituted stale private material'
        briefing_file.write_text(json.dumps(record))
        with pytest.raises(JournalIntegrityError, match='retained discovery briefing'):
            cli._dispatch(Namespace(action='verify', root=root))
        briefing_file.write_bytes(original)
        for file in (base / 'rounds').glob('*/plan.json'):
            assert 'architecture-discovery-v1' not in file.read_text()
        for path in base.glob('rsi-implementation-*/grant.json'):
            assert read_record(path)['request']['research_mode'] == 'architecture-discovery-v1'
    if frontier:
        assert status['funding']['openrouter'] == {'verified_usd': '0.0024', 'outstanding_usd': '0',
            'protected_usd': '12', 'settlement_basis': 'provider_receipt'}
        assert all(request.url.host == 'openrouter.ai' for request in coding)
        assert all(request.url.host == 'api.deepseek.com' for request in judgments)
        for path in (base / 'capacity').glob('rsi-implementation-*.json'):
            assert read_record(path)['provider'] == 'openrouter'
            assert read_record(base / 'settled' / path.name)['usd'] == '0.0008'
    reviewed = base / 'rounds' / 'cycle-0' / 'campaign-admission.json'
    reviewed.write_text(json.dumps(read_record(reviewed) | {'review': '0' * 64}))
    with pytest.raises(JournalIntegrityError, match='sealed independent Campaign Implementation Review'):
        cli._dispatch(Namespace(action='verify', root=root))


def _second_cycle_read(data, payload, tools, step):
    last = payload['last_tool_result']
    if step == 5:
        assert payload['role_allowance_remaining'] == 1
        assert 'read_team_evidence' not in tools and payload['available_evidence'] == []
        assert last['status'] == 'accepted' and last['result']['evidence'].startswith('candidate-code-')
        assert last['result']['evidence'] in payload['citable_evidence']
        return None

    properties = next(tool['function']['parameters']['properties'] for tool in data['tools']
                      if tool['function']['name'] == 'read_team_evidence')
    assert properties['evidence']['enum'] == payload['available_evidence']
    handle = next(key for key, label in payload['evidence_labels'].items()
                  if key.startswith('candidate-code-') and label == _APPLICATION)
    candidate_read = call('read_team_evidence', evidence=handle, decision_relevance='Inspect the candidate mechanism.')
    if step == 1:
        return call('read_team_evidence', evidence='protected-final-case',
                    decision_relevance='Try a handle outside the advertised development inventory.')
    if step == 2:
        assert last['validation_feedback']['issues'][0]['code'] == 'unavailable_evidence_handle'
        mixed = candidate_read.tool_calls + call('submit_analysis').tool_calls
        return candidate_read.model_copy(update={'tool_calls': mixed})
    if step == 3:
        assert last['validation_feedback']['issues'][0]['code'] == 'incompatible_read_batch'
        assert payload['investigation_progress']['drift'] == 2
        assert handle not in payload['acquired_evidence']
        document_read = call('read_team_evidence', evidence='domain-product',
                             decision_relevance='Check the model and product boundaries.')
        batch = candidate_read.tool_calls + document_read.tool_calls + candidate_read.tool_calls
        return candidate_read.model_copy(update={'tool_calls': batch})
    assert step == 4
    observations = last['result']['observations']
    assert [row['evidence'] for row in observations] == [handle, 'domain-product', handle]
    assert observations[0] == observations[2]
    replies = data['messages'][-4:-1]
    assert [json.loads(reply['content']) for reply in replies] == observations
    assert len({reply['tool_call_id'] for reply in replies}) == 3
    assert set(payload['acquired_evidence']) == {handle, 'domain-product'}
    return candidate_read


def _interrupt_publication(monkeypatch, module, filename):
    publish = module.put_record
    interrupted = False

    def disconnect(path, record):
        nonlocal interrupted
        if not interrupted and path.name == filename:
            interrupted = True
            path.parent.mkdir(parents=True, exist_ok=True)
            raise KeyboardInterrupt
        return publish(path, record)

    monkeypatch.setattr(module, 'put_record', disconnect)


def _exercise_progress_relay(monkeypatch, mark_coding_attempt):
    from io import BytesIO
    import os
    from threading import Event
    from types import SimpleNamespace

    from private_client_graph.rsi import implementation
    from private_client_graph.rsi.coding_progress import CodingProgress
    from private_client_graph.rsi.contracts import ProcessResult
    from private_client_graph.rsi.opencode import CodingRun, _prompt, _serve

    def run_opencode(sandbox, request, fixtures, deadline, live):
        assert not fixtures and request.coding_profile == 'progress-v1'
        contract = _prompt(request)
        system = {'role': 'system', 'content': 'OpenCode application implementation instructions'}
        history = [system, {'role': 'user', 'content': contract}]
        tools = [{'type': 'function', 'function': {'name': name, 'parameters': {'type': 'object'}}}
                 for name in ('read', 'edit', 'bash')]

        def tool_turn(name, index, arguments, content):
            call_id = f'progress-{index}'
            return [{'role': 'assistant', 'content': None,
                     'tool_calls': [{'type': 'function', 'id': call_id,
                                     'function': {'name': name, 'arguments': json.dumps(arguments)}}]},
                    {'role': 'tool', 'tool_call_id': call_id, 'content': content}]

        original = []
        for index in range(3):
            original.append({'messages': history, 'tools': tools})
            history = history + tool_turn('read', index, {'filePath': _APPLICATION}, '# fixture source\n' * 140)
        original.append({'messages': [system, {'role': 'user', 'content': 'Summarize for native compaction.'}]})
        history = [system, {'role': 'user', 'content': 'Continue from the compacted checkpoint.'}]
        original.append({'messages': history, 'tools': tools})
        history = history + tool_turn('edit', 3, {'filePath': _APPLICATION}, 'Modified fixture source.')
        original.append({'messages': history.copy(), 'tools': tools})
        history += tool_turn('bash', 4, {'command': 'pytest'}, 'Focused tests passed.')
        original.append({'messages': history, 'tools': tools})
        if request.recovery_feedback is None:
            original = original[:5]
        raw = BytesIO(b''.join(json.dumps(item | {'model': 'deepseek-v4-pro', 'stream': True}).encode() + b'\n'
                               for item in original))
        receipts, dispatched = [], []

        def check(body, until):
            index = len(dispatched)
            names = {item['function']['name'] for item in body.get('tools', [])}
            if index in (3, 4):
                assert contract in body['messages'][0]['content']
            expected = {3: set(), 4: {'edit'}}.get(index, {'read', 'edit', 'bash'})
            assert names == expected
            dispatched.append(names)
            return live(body, until)

        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, 'rb'), os.fdopen(write_fd, 'wb') as sink:
            _serve(sink, SimpleNamespace(line=raw.readline, deadline=deadline), 'deepseek-v4-pro',
                   [], 0, receipts, check, Event(), CodingProgress(contract))
        assert len(dispatched) == len(original) and all(row['permitted'] for row in receipts)
        if request.recovery_feedback is not None:
            mark_coding_attempt()
        return CodingRun([ProcessResult(exit_code=0, output='')], [], ['progress-fixture'], receipts)

    monkeypatch.setattr(implementation, 'run_opencode', run_opencode)


def _prepare_retained_campaign(root, tmp_path, scope, custody, source, original_report, *, correction=False):
    from private_client_graph.research.benchmark_v5.evidence import assessment_directory
    from private_client_graph.research.benchmark_v5.protected_rsi import BaselineRecovery
    from private_client_graph.research.coordinator.rsi_baseline_recovery import source_receipt_digest
    from private_client_graph.research.coordinator.authority import available
    from private_client_graph.research.coordinator.rsi_campaign_continuation import (
        campaign_source_clock, retained_selection_rejection,
    )
    from private_client_graph.research.coordinator.rsi_contracts import CampaignContinuation
    from private_client_graph.research.semantic_evidence.assessment import _reuse_judgments, open_plan
    from private_client_graph.rsi.git_store import git

    target = tmp_path / ('corrected-study' if correction else 'next-study')
    assert publish_snapshot(target, scope.selection, v4_custody=custody) == scope
    old = source.spec.rsi_study
    base = study_directory(root)
    baseline = read_record(base / 'fixed-baseline/baseline-run.json')
    evidence = assessment_directory(root, baseline['run_id'])
    plan, digest, _ = open_plan(evidence)
    valid, invalid = _reuse_judgments(plan, (evidence,), strict=True, carry_settled_failures=True)
    recovery = BaselineRecovery(source_root=root, destination_root=target, source_grant=source.digest,
        source_run=baseline['run_id'], source_publication=baseline['publication'], source_assessment=digest,
        source_receipts=source_receipt_digest(evidence), source_result=checksum((base/'fixed-baseline/baseline-result.json').read_bytes()),
        source_terminal=checksum((base/'terminal.json').read_bytes()), reused_judgments=len(valid),
        payable_judgments=0, carried_judgments=len(invalid), source_clock=campaign_source_clock(root))
    repo = tmp_path / ('corrected-candidate' if correction else 'fresh-candidate')
    repo.mkdir()
    git(repo, 'init', '--quiet')
    git(repo, 'fetch', '--no-tags', str(old.repository), old.baseline)
    git(repo, 'checkout', '--detach', 'FETCH_HEAD')
    git(repo, 'tag', 'experiment-baseline')
    if correction:
        _, rejected_digest, _ = retained_selection_rejection(root, source)
        continuation = old.live.campaign.continuation.model_copy(update={
            'rejected_selection': rejected_digest, 'decision_requests': 2,
        })
    else:
        continuation = CampaignContinuation(source_selections=value_digest(original_report['campaign']['selections']))
    campaign = old.live.campaign.model_copy(update={'root':target, 'continuation': continuation})
    live = old.live.model_copy(update={'max_rounds': 1, 'campaign': campaign, 'baseline_recovery': recovery})
    policy = old.model_copy(update={'live': live, 'repository': repo, 'coding_profile': 'progress-v1'})
    remaining = available(root, source)
    attempts = remaining.attempts if correction else 100
    usd = remaining.usd if correction else 20
    _authorization(target, policy, reasoning_profile=DIRECT_PROFILE, rsi_runner=source.spec.rsi_runner,
                   attempts=attempts, max_usd=str(usd), provider_limits=ProviderLimits(deepseek=usd),
                   deadline=None, dispatch_window_seconds=11_000 if correction else 12_000)
    return target


def _assert_open_cycle_continues(tmp_path, root, env_file, spec, custody, scope, command,
                                 monkeypatch, research, graphs, coding, *, chained):
    from private_client_graph.research.benchmark_v5.protected_rsi import read_rsi_publication
    from private_client_graph.research.coordinator import authority, rsi_open_cycle, rsi_workflow_campaign
    from private_client_graph.research.coordinator.rsi_contracts import OpenCycleContinuation
    from private_client_graph.research.coordinator.rsi_rounds import baseline_runtime

    dispatch = rsi_workflow_campaign.dispatch_team_turn

    def stop_after_read(*args, **kwargs):
        outcome = dispatch(*args, **kwargs)
        if research[-1] == 'read_team_evidence':
            raise KeyboardInterrupt
        return outcome

    with monkeypatch.context() as paused:
        paused.setattr(rsi_workflow_campaign, 'dispatch_team_turn', stop_after_read)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
    source, _ = open_grant(root)
    original = cli._dispatch(Namespace(action='verify', root=root))
    assert original['rounds']['cycle-0']['measurement_classification'] == 'exploratory'
    assert not original['promotions']
    baseline = baseline_runtime(source.spec.rsi_study)
    base = study_directory(root)
    settled = base / 'fixed-evaluations' / baseline.candidate
    run = read_record(settled / 'run.json')
    # The real donor runs this replay in its own pinned checkout. This fixture has one checkout.
    retained = {
        'report': original,
        'comparators': {baseline.candidate: {
            'record': run, 'runtime': baseline.model_dump(mode='json'),
            'result': read_record(settled / 'result.json'),
            'binding': read_record(root / run['run_id'] / 'v5-binding.json'),
            'publication': read_rsi_publication(root, run['publication']).model_dump(mode='json'),
        }},
        'budget': authority.available(root, source).model_dump(mode='json'),
        'providers': authority.provider_available(root, source).model_dump(mode='json'),
    }
    archived = {root: retained}
    monkeypatch.setattr(rsi_open_cycle, '_donor_replay', lambda source, *_: archived[source])
    if not chained:
        # Native replay may produce immutable sequences that serialize as JSON arrays.
        original_manifest = rsi_open_cycle.donor_manifest

        def manifest(*args, **kwargs):
            data = original_manifest(*args, **kwargs)
            data['campaign'] = {**data['campaign'], 'cycles': tuple(data['campaign']['cycles'])}
            return data

        monkeypatch.setattr(rsi_open_cycle, 'donor_manifest', manifest)
    seal = rsi_open_cycle.donor_manifest(root, tmp_path, recover_reads=True)
    assert seal['cycle'] == 1
    assert any(handle.startswith('candidate-code-') for handle in seal['observations'])
    destination = tmp_path / 'continuation'
    publish_snapshot(destination, scope.selection, v4_custody=custody)
    policy = source.spec.rsi_study
    profile = OpenCycleContinuation(source_root=root, source_execution=tmp_path,
        source_grant=source.digest, source_seal=value_digest(seal), analyst_turns=4, recover_rejected_reads=True)
    campaign = policy.live.campaign.model_copy(update={
        'root': destination, 'research_tool_policy': 'read-batch-v1', 'open_cycle_continuation': profile,
    })
    replacement = source.spec.model_copy(update={
        'rsi_study': policy.model_copy(update={'live': policy.live.model_copy(update={'campaign': campaign})}),
        'attempts': seal['budget']['attempts'], 'max_usd': Decimal(seal['budget']['usd']),
        'provider_limits': ProviderLimits.model_validate(seal['providers']), 'dispatch_window_seconds': 34_900,
    })
    # Give only Coordinator grant planning a replacement revision. Fixture native runs still
    # bind to and verify against their actual code and executable.
    preview = authority.preview_study

    def replacement_preview(spec):
        plan = preview(spec)
        profile = rsi_open_cycle.continuation(plan)
        if profile is None:
            return plan
        return plan.model_copy(update={'revision': ('c' if profile.source_root == root else 'd') * 40})

    monkeypatch.setattr(authority, 'preview_study', replacement_preview)
    from private_client_graph.research.coordinator import agent

    monkeypatch.setattr(agent, 'preview_study', replacement_preview)
    new = replacement_preview(replacement)
    from private_client_graph.research.coordinator.rsi_campaign_budget import research_calls

    assert research_calls(new) == research_calls(source) + 1
    with locked(base / '.worker.lock'):
        with pytest.raises(JournalIntegrityError, match='Pause the donor worker'):
            authority.authorize_study(destination, replacement, approved_digest=new.digest,
                                      approval_reference='fixture owner')
        assert not (base / 'cancel.json').exists()
    authority.authorize_study(destination, replacement, approved_digest=new.digest, approval_reference='fixture owner')
    assert read_record(base / 'cancel.json') == rsi_open_cycle.transfer_record(new)
    second_grant = replacement_preview(replacement.model_copy(update={'dispatch_window_seconds': 34_800}))
    with pytest.raises(JournalIntegrityError, match='transferred under different authority'):
        authority.authorize_study(destination, second_grant.spec, approved_digest=second_grant.digest,
                                  approval_reference='second fixture approval')
    assert authority.available(root, source).model_dump(mode='json') == retained['budget']
    assert cli._dispatch(Namespace(action='verify', root=root)) == original
    immediate_source = source
    if chained:
        first_spec = replacement
        with monkeypatch.context() as paused:
            paused.setattr(rsi_workflow_campaign, 'dispatch_team_turn', stop_after_read)
            with pytest.raises(KeyboardInterrupt):
                cli._dispatch(Namespace(action='run', root=destination, env_file=env_file))
        first = cli._dispatch(Namespace(action='verify', root=destination))
        assert first['rounds'] == original['rounds']
        assert first['fixed_baseline'] == original['fixed_baseline']
        archived[destination] = {
            'report': first,
            'comparators': retained['comparators'],
            'budget': authority.available(destination, new).model_dump(mode='json'),
            'providers': authority.provider_available(destination, new).model_dump(mode='json'),
        }
        chain = rsi_open_cycle.donor_manifest(destination, tmp_path, recover_reads=False)
        assert chain['observations'].keys() >= seal['observations'].keys()
        assert chain['corrections_used'] == seal['corrections_used']
        assert chain['budget']['attempts'] < seal['budget']['attempts']
        assert Decimal(chain['budget']['usd']) < Decimal(seal['budget']['usd'])
        assert chain['campaign']['incumbent'] == original['campaign']['incumbent']
        previous, immediate_source = destination, new
        destination = tmp_path / 'second-continuation'
        publish_snapshot(destination, scope.selection, v4_custody=custody)
        chained_profile = profile.model_copy(update={
            'source_root': previous, 'source_grant': new.digest, 'source_seal': value_digest(chain),
            'recover_rejected_reads': False, 'handoff_only': True,
        })
        first_policy = first_spec.rsi_study
        chained_campaign = campaign.model_copy(update={'root': destination, 'open_cycle_continuation': chained_profile})
        replacement = first_spec.model_copy(update={
            'rsi_study': first_policy.model_copy(update={
                'live': first_policy.live.model_copy(update={'campaign': chained_campaign}),
            }),
            'attempts': chain['budget']['attempts'], 'max_usd': Decimal(chain['budget']['usd']),
            'provider_limits': ProviderLimits.model_validate(chain['providers']), 'dispatch_window_seconds': 34_700,
        })
        replacement = type(replacement).model_validate(replacement.model_dump(mode='json') | {
            'rsi_reasoning': {'timeout_seconds': 1800, 'analyst_effort': 'low', 'compact_analyst_handoff': True,
                              'rolling_campaign_window': True},
        })
        new = replacement_preview(replacement)
        assert new.route.timeout_seconds == 1800 and new.route.output_limit == source.route.output_limit
        authority.authorize_study(destination, replacement, approved_digest=new.digest, approval_reference='fixture owner')
        assert cli._dispatch(Namespace(action='verify', root=previous)) == first
        assert cli._dispatch(Namespace(action='verify', root=root)) == original
        assert read_record(study_directory(previous) / 'cancel.json') == rsi_open_cycle.transfer_record(new)
    prior_coding, prior_graphs, prior_research = len(coding), len(graphs), len(research)
    assert cli._dispatch(Namespace(action='run', root=destination, env_file=env_file))['terminal']
    verified = cli._dispatch(Namespace(action='verify', root=destination))
    assert verified['rounds']['cycle-0'] == original['rounds']['cycle-0']
    assert verified['rounds']['cycle-1']['comparison']['classification'] == 'complete_architectures'
    assert verified['rounds']['cycle-1']['baseline'] == run['run_id']
    assert len(graphs) == prior_graphs + 1 and len(coding) == prior_coding + 1
    assert research[prior_research:prior_research + 2] == ['submit_analysis', 'submit_proposals']
    assert 'delegate_research' not in research[prior_research:]
    assert verified['operator_recovery']['source_grant'] == immediate_source.digest
    if chained:
        turns = sorted((study_directory(destination) / 'turns').glob('*/request.json'))
        assert len(turns) >= 5
        packets = [read_record(path) for path in turns]
        assert all(packet['route']['timeout_seconds'] == 1800 for packet in packets)
        assert packets[0]['reasoning_effort'] == 'low'
        assert [tool['function']['name'] for tool in packets[0]['tools']] == ['submit_analysis']
        assert all('reasoning_effort' not in packet for packet in packets[1:])
        assert all(path.with_name('stream-timing.json').exists() for path in turns)
