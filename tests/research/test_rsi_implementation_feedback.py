"""Replay the retained candidate-interface ambiguity through paid-shape substitutes."""

from argparse import Namespace
import json

import httpx
import pytest

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.coordinator import (
    __main__ as cli, rsi_contracts, rsi_implementation, rsi_live_graphs, rsi_rfi, rsi_workflow_campaign,
)
from private_client_graph.research.coordinator.authority import CapacityError, ProviderLimits
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_PROFILE
from private_client_graph.research.coordinator.rsi_contracts import (
    CampaignPolicy, CollaborationAllowance, LiveFixedPolicy, RsiStudyPolicy, StandingRequirements, TeamAllowance,
)
from private_client_graph.research.coordinator.rsi_rounds import job_key
from private_client_graph.research.coordinator.study import study_directory, verify_study
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.coordinator.rsi_discovery import DOCUMENTS
from private_client_graph.rsi import implementation
from private_client_graph.rsi.contracts import ArchitectureFinding, ImplementationRfi
from private_client_graph.rsi.execution import Exchange, Observation
from private_client_graph.rsi.opencode import CodingRun, NativeCodingAuthority, _stream

from test_coordinator_rsi_implementation import _APPLICATION, _owner_grant, _stubs
from test_research_coordinator import call
from test_rsi_improvement_study import _authorization, intervention_plan
from test_rsi_live_fixed_entrypoint import _candidate_rows, _reasoning_frames, v4_archive
from test_semantic_evidence import _response


_RETAINED_CONSTRAINT = 'The committed fallback refers to an existing per-relation unavailable route absent from the worker interface.'
_FINDING = ImplementationRfi(constraint=_RETAINED_CONSTRAINT,
    evidence=[{'path': 'private_client_graph/candidate.py', 'line': 2,
               'observation': 'The candidate protocol returns extraction output and does not expose a per-relation outcome.'}],
    why_clarification_is_needed='The whole-Case failure route is different from preserving supported relations.',
    alternatives=('Clarify the intended existing boundary.', 'Recommit a different observable contrast.'),
    can_continue=False)


@pytest.mark.parametrize('scenario', [
    'clarify', 'investigate', 'revise', 'abandon', 'checkpoint', 'collaborate', 'collaborate_abandon',
    'collaborate_checkpoint', 'collaborate_unused_hold', 'collaborate_two_rounds', 'collaborate_premature_selection',
    'collaborate_advisory_direct', 'collaborate_advisory_revision', 'collaborate_advisory_discovery',
])
def test_live_shape_rfi_uses_native_role_receipts_and_protected_rounds(tmp_path, monkeypatch, v4_archive, scenario):
    collaboration = scenario.startswith('collaborate')
    premature_selection = scenario == 'collaborate_premature_selection'
    advisory = scenario.startswith('collaborate_advisory_')
    discovery = scenario == 'collaborate_advisory_discovery'
    advisory_revision = scenario == 'collaborate_advisory_revision' or discovery
    root = tmp_path / 'study'
    tmp_path.chmod(0o700)
    custody, _, _ = v4_archive
    snapshot = publish_snapshot(root, SnapshotSelection(v4_development=('v4_a0',),
                                rationale='Provider-free fixed cohort'), v4_custody=custody)
    documents = {path: f'Sealed {handle} for a fictional case.' for handle, path in DOCUMENTS.items()}
    documents['docs/research-brief.md'] = 'Sealed mandate context for the synthetic application.'
    owner = _owner_grant(tmp_path, documents=documents if discovery else None)
    monkeypatch.setattr(rsi_contracts, 'HACKATHON_BASELINE', owner.request.parent)
    manifest = tmp_path / 'acceptance.json'
    manifest.write_text(json.dumps({name: case.model_dump(mode='json')
                                    for name, case in owner.test_authority.acceptance.items()}))
    manifest.chmod(0o600)
    campaign = CampaignPolicy(root=root, research_feedback=True, implementation_recoveries=1,
        application_test_edits=advisory,
        team=TeamAllowance(direction=2, analysis=3, design=6 if collaboration else 3,
                           selection=8 if collaboration and not premature_selection else 3, recovery=2),
        collaboration=CollaborationAllowance(coding_usd=3, investigations_per_round=1 if advisory else 2,
            investigation_requests=2, investigation_seconds=60,
            architecture_readiness='advisory-v1' if advisory else None) if collaboration else None,
        review_requests=2, interpretation_requests=2)
    live = LiveFixedPolicy(acceptance_file=manifest, acceptance_sha256=checksum(manifest.read_bytes()),
        judge_calls_per_architecture=8, evaluation_seconds=60,
        max_rounds=2 if scenario in ('revise', 'collaborate_two_rounds') else 1, campaign=campaign)
    policy = RsiStudyPolicy(mode='fixed', fixed_snapshot=snapshot.digest, repository=owner.repository,
        baseline=owner.request.parent, baseline_tree=owner.parent_tree, image=owner.image, regression_tests=3,
        implementation_attempts=8, coding_profile='native-v1', live=live,
        starting_architecture='owner-sealed-v1' if discovery else None,
        research_mode='architecture-discovery-v1' if discovery else None,
        standing=StandingRequirements(graph_f1=0, evidence_adjusted_f1=0, maximum_unavailable=0))
    _authorization(root, policy, reasoning_profile=DIRECT_PROFILE, rsi_runner='langgraph', attempts=200,
        provider_limits=ProviderLimits(deepseek=35), deadline=None, dispatch_window_seconds=44_000 if scenario == 'collaborate_two_rounds' else 22_000)
    env_file = tmp_path / 'fixture.env'
    env_file.write_text('DEEPSEEK_API_KEY=substituted-rfi\n')
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    monkeypatch.setattr(cli, '_clean_checkout', lambda: None)
    edits, coding, paid_roles, plans, findings, evaluations = {}, [], [], [], [], []
    _stubs(monkeypatch, edits=edits, documents=documents if discovery else None)
    if collaboration:
        isolated = implementation.isolated

        def isolation(repository, commit, image, *, read_only=False):
            if read_only:
                assert commit == owner.request.parent
            return isolated(repository, commit, image)

        monkeypatch.setattr(implementation, 'isolated', isolation)
    round_number = 0
    role_mode = 'clarify' if collaboration or scenario == 'checkpoint' else scenario
    if scenario == 'investigate':
        role_mode = 'investigate'
    replies, inquiries = [], []
    tried_early_selection = False
    tried_unreachable_delta = False

    def worker(sandbox, request, fixtures, deadline, live_completion, *, ask_research=None):
        nonlocal role_mode
        gate = NativeCodingAuthority(request)
        requests = []

        def complete(action, note):
            body = {'model': 'deepseek-v4-pro', 'messages': [{'role': 'user', 'content': note}]}
            replies.append(action)
            attempt, _ = live_completion(gate.prepare(body), deadline)
            requests.append({'body': body, 'attempt': attempt, 'permitted': True})

        if request.investigation:
            assert ask_research is None
            assert 'Architectur' in request.investigation_question
            ready = premature_selection or bool(round_number) or len(inquiries) == 1
            report = _FINDING.model_dump(mode='json') | {'can_continue': ready}
            if premature_selection:
                report['constraint'] = report['constraint'] * 15 + ' Final caveat: evidence still needs review.'
                report['evidence'] = [
                    {**report['evidence'][0], 'observation': f'Observation {index} about the verified interface.'}
                    for index in range(1, 7)
                ]
            finding = ArchitectureFinding.model_validate(report)
            terminal = json.dumps({'implementation_rfi': finding.model_dump(mode='json')})
            complete({'content': 'Read-only architecture assessment follows.\n' + terminal},
                     request.investigation_question)
            inquiries.append(request)
            return CodingRun([], [], ['fixture-session'], requests, architecture_finding=finding)
        if collaboration:
            assert ('Implementation milestones' in request.intervention) is not premature_selection
        blocked = None
        if round_number == 0 and not request.recovery_feedback:
            finding = _FINDING
            while finding:
                complete({'content': json.dumps({'implementation_rfi': finding.model_dump(mode='json')})},
                         request.intervention)
                findings.append(finding)
                response = ask_research(finding)
                if response is None or not response.resumes_implementation:
                    blocked = finding
                    break
                if response.disposition == 'investigate':
                    role_mode = 'clarify'
                    finding = finding.model_copy(update={'constraint': 'Further inspection confirms ' + _RETAINED_CONSTRAINT})
                    continue
                assert response.disposition == 'clarify'
                finding = None
        if not blocked:
            assert round_number or request.recovery_feedback or role_mode == 'clarify'
            complete({'content': 'Implemented the bounded fixture change.'}, request.intervention)
            edits[_APPLICATION] = f'VALUE = {round_number + 1}\n'.encode()
            if advisory:
                assert request.application_test_edits
                edits['tests/development/test_evidence.py'] = b'def test_supports_evidence(): pass\n'
        return CodingRun([], [], ['fixture-session'], requests, rfi=blocked)

    monkeypatch.setattr(implementation, 'run_opencode', worker)

    def outcome(data):
        nonlocal round_number, tried_early_selection, tried_unreachable_delta
        name = data['tools'][0]['function']['name']
        names = {tool['function']['name'] for tool in data['tools']}
        payload = json.loads(data['messages'][-1]['content'])['documentary_input']
        if name.startswith('implementation_rfi_'):
            if discovery:
                assert payload['domain_briefing'] == documents['docs/research-brief.md']
                assert payload['research_mode'] == 'architecture-discovery-v1'
            frozen = payload['frozen_intervention']['specification']
            if collaboration:
                assert frozen.startswith(plans[-1]['intervention']['specification'])
                assert ('Implementation milestones' in frozen) is not premature_selection
            else:
                assert frozen == plans[0]['intervention']['specification']
            assert 'paired_roster_summary' not in payload and 'application_requirements' not in payload
            assert 'def analyze' in payload['sealed_parent_evidence'][0]['sealed_parent_excerpt']
            if name.endswith('analyst'):
                return call(name, finding='The worker protocol has only a whole-prediction outcome.',
                            uncertainty='The intended fallback matters to the original contrast.')
            return call(name, decision={'disposition': role_mode, 'response': 'Use the already authorized interface.',
                                        'rationale': 'Preserve the committed contract or recommit separately.'})
        if 'delegate_research' in names:
            if plans:
                round_number = 1
                if scenario == 'collaborate_two_rounds':
                    assert payload['history']['kind'] == 'paired_development'
                    assert payload['history']['latest_round'] == 'original'
                    assert payload['history']['prior_architecture_findings'][0]['state'] == 'objection'
                else:
                    assert payload['history']['implementation_rfis']['original']['disposition'] == 'revise'
                    assert 'rfi-original' in payload['citable_evidence']
            return call('delegate_research', analysis_objective='Investigate the application protocol.',
                        design_objective='Propose a feasible, controlled intervention.')
        if 'submit_analysis' in names:
            handle = 'rfi-original' if scenario == 'revise' and round_number else 'comparison'
            return call('submit_analysis', disposition='usable', facts=[{'observation': 'Verified fixture observation.',
                'evidence': [handle]}], recurring_patterns=[], mechanisms=[{'possible_explanation': 'A protocol boundary matters.',
                'rival': 'The analysis may conflate Case and relation outcomes.', 'evidence': [handle],
                'attribution_limit': 'Development fixture only.'}], limitations='The roster is small.', open_questions=[])
        if 'submit_proposals' in names:
            plan = intervention_plan() | {'round_id': 'revised' if round_number else 'original', 'run_seconds': 60,
                                         'judge_calls': 8, 'outcome': {'metric': 'graph_f1',
                                         'support_at_least': 0.01, 'disconfirm_at_most': 0}}
            initial_specification = {
                'collaborate_abandon': ('Omit identical quotations appearing in multiple Sources while retaining '
                                        'both unchanged valid source-specific attribution records.'),
                'collaborate_checkpoint': ('Improve proof coverage on accepted edges. Choose the precise '
                                           'observable treatment during implementation.'),
                'collaborate_two_rounds': ('Preserve emitted quotations through a boundary presumed to lose '
                                           'source identity without establishing the loss mechanism.'),
            }.get(scenario, 'Preserve unchanged extraction and route unsupported exact-source anchors '
                            'to the existing unavailable path.')
            plan['intervention']['specification'] = (
                'Test a new bounded delivery mechanism.' if round_number or (collaboration and plans)
                else initial_specification
            )
            if scenario == 'collaborate_advisory_direct' and not plans and not tried_unreachable_delta:
                plan['outcome']['disconfirm_at_most'] = -1
                tried_unreachable_delta = True
            else:
                if scenario == 'collaborate_advisory_direct' and not plans:
                    feedback = payload['last_tool_result']['validation_feedback']
                    assert any(issue['code'] == 'unreachable_delta' for issue in feedback['issues'])
                plans.append(plan)
            planning = {'architectural_decisions': ['Keep the worker boundary and define its response first.'],
                        'milestones': [{'objective': 'Pin observable boundary behaviour.',
                                       'components_and_dependencies': 'Candidate extraction worker.',
                                       'completion_and_verification': 'Replay independent fixture and validate output.'}]} if collaboration and not premature_selection else {}
            return call('submit_proposals', proposals=[{**planning, 'kind': 'new', 'proposal_id': 'p', 'round': plan,
                'evidence': ['comparison'], 'scientific_value': 'Test the contrast.', 'uncertainty': 'Small fixture.',
                'implementation_and_evaluation_requirements': 'Use independent tests.', 'inconclusive_if': 'Bounds overlap.',
                'operational_guardrails': 'Keep protection.'}], interpretation='Preserve the comparator.',
                unresolved_questions=['Which existing interface can implement the fixed treatment?'] if advisory else [])
        if 'decide_research' in names:
            if advisory_revision and not inquiries:
                return call('investigate_intervention', proposal_id='p',
                            question='Architectural question about the proposed worker boundary.')
            if advisory_revision:
                assert 'investigate_intervention' not in names
                assert payload['architecture_findings'][0]['exchanges'][0]['state'] == 'objection'
                if len(plans) == 1:
                    return call('revise_team_handoff', role='designer', question='Refine the implementation scope.',
                                evidence=['comparison'])
            if advisory:
                return call('decide_research', decision='select', proposal_id='p',
                            interpretation='Test the defined contrast despite implementation uncertainty.',
                            rationale='The frozen treatment is testable; use implementation RFI if needed.',
                            alternatives_considered='Retain the baseline.', evidence=['comparison'])
            if premature_selection and not inquiries:
                if tried_early_selection:
                    assert 'investigate_intervention' in names
                    feedback = payload['last_tool_result']['validation_feedback']
                    assert feedback['issues'][0]['code'] == 'architecture_readiness_required'
                    assert 'investigate_intervention' in feedback['instruction']
                    return call('investigate_intervention', proposal_id='p',
                                question='Architectural question about the proposed worker boundary.')
                tried_early_selection = True
            if round_number and collaboration and len(inquiries) == 2:
                return call('investigate_intervention', proposal_id='p',
                            question='Architectural question arising from the first measured result.')
            if collaboration and not premature_selection and len(inquiries) < 2:
                if not inquiries or len(plans) > 1:
                    return call('investigate_intervention', proposal_id='p',
                                question='Architectural question about the proposed worker boundary.')
                assert payload['architecture_findings'][0]['exchanges'][0]['state'] == 'objection'
                if scenario == 'collaborate_abandon':
                    return call('decide_research', decision='decline', interpretation='Abandon the contradiction.',
                                rationale='The interface does not support the mechanism.',
                                alternatives_considered='Use another mechanism.', evidence=['comparison'])
                return call('revise_team_handoff', role='designer', question='Resolve the contradicted boundary.',
                            evidence=['comparison'])
            if collaboration and (not premature_selection or inquiries):
                assert len(payload['architecture_findings']) == (1 if round_number or premature_selection else 2)
                exchange = payload['architecture_findings'][-1]['exchanges'][-1]
                assert exchange['state'] == 'ready'
                assert exchange['receipt']['response_sha256']
                if premature_selection:
                    assert exchange['finding']['constraint'].endswith('Final caveat: evidence still needs review.')
                    assert len(exchange['finding']['evidence']) == 6
            return call('decide_research', decision='select', proposal_id='p', interpretation='Select the controlled proposal.',
                        rationale='It is feasible.', alternatives_considered='Retain the baseline.', evidence=['comparison'])
        if 'submit_implementation_review' in names:
            if advisory:
                assert 'tests/development/test_evidence.py' in payload['sealed_diff']
                assert 'Candidate tests do not replace trusted regression or independent acceptance.' in data['messages'][0]['content']
            return call('submit_implementation_review', verdict='faithful', rationale='The fixture preserves the commitment.',
                        discrepancies=[])
        return call('interpret_experiment', decision='retain', interpretation='Retain the incumbent.',
                    rationale='This fixture provides limited evidence.', remaining_uncertainty='One development history.')

    def provider(request):
        data = json.loads(request.content)
        if data.get('reasoning_effort') == 'high':
            response = outcome(data)
            paid_roles.append(response.tool_calls[0]['function']['name'])
            identity = f'fixture-{len(paid_roles)}'
            return httpx.Response(200, content=b''.join(_reasoning_frames({'id': identity, 'model': data['model'],
                'choices': [{'finish_reason': 'tool_calls', 'message': {'reasoning_content': 'role-local fixture',
                    'tool_calls': [dict(row, id=identity) for row in response.tool_calls]}}],
                'usage': {'prompt_tokens': 100, 'completion_tokens': 20, 'prompt_cache_hit_tokens': 0,
                          'prompt_cache_miss_tokens': 100, 'completion_tokens_details': {'reasoning_tokens': 10}}})),
                headers={'content-type': 'text/event-stream'})
        if data.get('response_format') == {'type': 'json_object'}:
            return _response(json.loads(data['messages'][1]['content']))
        if data.get('stream'):
            coding.append(request)
            return httpx.Response(200, content=_stream(replies.pop(0), data['model'], len(coding)).encode())
        return httpx.Response(200, json={'model': data['model'], 'choices': [],
                                        'usage': {'prompt_tokens': 100, 'completion_tokens': 20}})

    def graph(repository, runtime, sources, model, limit, deadline, completion):
        evaluations.append(runtime.candidate)
        body = {'model': model, 'messages': [{'role': 'user', 'content': 'Substituted graph fixture.'}]}
        reply = completion(body)
        return Observation(sources_sha256=value_digest([x.model_dump(mode='json') for x in sources]),
            prediction=SourcedExtractionResult.model_validate({'relationships': [] if runtime.candidate == owner.request.parent
                                                                  else _candidate_rows()}), outcome='scored',
            exchanges=(Exchange(request=body, response=reply, disposition='substituted'),))

    monkeypatch.setattr(cli.httpx, 'HTTPTransport', lambda **_: httpx.MockTransport(provider))
    monkeypatch.setattr(rsi_live_graphs, 'execute', graph)
    command = Namespace(action='run', root=root, env_file=env_file)
    if scenario == 'checkpoint':
        original_turn = rsi_rfi.role_turn

        def interrupt_after_analyst(study, path, *args, **kwargs):
            result = original_turn(study, path, *args, **kwargs)
            if path.name == '020000':
                raise KeyboardInterrupt
            return result

        monkeypatch.setattr(rsi_rfi, 'role_turn', interrupt_after_analyst)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        assert len(coding) == 1 and paid_roles.count('implementation_rfi_analyst') == 1
        assert (study_directory(root) / 'campaign/000/rfis/000/request.json').is_file()
        monkeypatch.setattr(rsi_rfi, 'role_turn', original_turn)
        command.action = 'resume'
    if scenario == 'collaborate_checkpoint':
        complete_investigation = rsi_workflow_campaign.complete_investigation

        def interrupt_after_inquiry(*args, **kwargs):
            complete_investigation(*args, **kwargs)
            raise KeyboardInterrupt

        monkeypatch.setattr(rsi_workflow_campaign, 'complete_investigation', interrupt_after_inquiry)
        with pytest.raises(KeyboardInterrupt):
            cli._dispatch(command)
        assert len(coding) == 1 and len(inquiries) == 1
        assert verify_study(root)['rounds'] == {}
        monkeypatch.setattr(rsi_workflow_campaign, 'complete_investigation', complete_investigation)
        command.action = 'resume'
    if scenario == 'collaborate_unused_hold':
        def stop_before_dispatch(*_args, **_kwargs):
            raise CapacityError('The authorized window expired before the worker started')

        monkeypatch.setattr(rsi_implementation, 'authorize_external_invocation', stop_before_dispatch)
        cli._dispatch(command)
        result = verify_study(root)
        directory = study_directory(root)
        charges = [read_record(path) for path in (directory / 'settled').glob('rsi-investigation-*.json')]
        assert charges == [{'attempts': 0, 'usd': '0'}]
        assert result['status']['terminal']['reason'] == 'limits_reached'
        assert not inquiries and not coding and not result['rounds']
        return
    cli._dispatch(command)
    result = verify_study(root)
    if scenario == 'collaborate_abandon':
        assert result['campaign']['selections'][0]['state'] == 'declined'
        assert result['rounds'] == {} and len(inquiries) == 1 and len(evaluations) == 1
        return
    if scenario == 'collaborate_two_rounds':
        assert len(inquiries) == 3 and len(evaluations) == 3
        assert [row['state'] for row in result['campaign']['cycles']] == ['evaluated', 'evaluated']
        assert {row['round'] for row in result['campaign']['cycles']} == {'original', 'revised'}
        return
    if premature_selection:
        assert tried_early_selection and len(inquiries) == 1 and len(plans) == 1
        assert result['campaign']['cycles'][0]['state'] == 'evaluated'
        assert len(evaluations) == 2
        directory = study_directory(root)
        receipt, = directory.glob('rsi-investigation-*/receipts/*.response.json')
        original = read_record(receipt)
        receipt.write_text(json.dumps(dict(original, body=original['body'].replace('Observation 6', 'false evidence'))))
        with pytest.raises(JournalIntegrityError, match='provider completion'):
            verify_study(root)
        return
    if advisory:
        assert len(inquiries) == int(advisory_revision)
        assert len(plans) == 1 + int(advisory_revision)
        if discovery:
            assert inquiries[0].research_mode == 'architecture-discovery-v1'
        assert result['campaign']['cycles'][0]['state'] == 'evaluated'
        if advisory_revision:
            selection = result['campaign']['selections'][0]
            assert selection['decision']['handoff_digest'] not in selection['architecture_findings']
            assert selection['plan']['intervention']['specification'] != inquiries[0].intervention
    elif collaboration:
        assert len(inquiries) == 2 and inquiries[0].parent == inquiries[1].parent
        assert inquiries[0].intervention != inquiries[1].intervention
        assert len(evaluations) == 2 and result['rounds']['original']['hypothesis_disposition'] != 'untested'
    directory = study_directory(root); original = directory / 'rounds/original/plan.json'
    retained = read_record(directory / 'campaign/000/rfis/000/request.json')
    assert retained['commitment'] == value_digest(read_record(original)['plan'])
    expected_exchanges = 2 if scenario == 'investigate' else 1
    assert paid_roles.count('implementation_rfi_analyst') == expected_exchanges
    assert paid_roles.count('implementation_rfi_coordinator') == expected_exchanges
    assert len(coding) == len(inquiries) + (1 if scenario == 'abandon' else 3 if scenario == 'investigate' else 2)
    if advisory or scenario in ('clarify', 'investigate', 'checkpoint', 'collaborate', 'collaborate_checkpoint'):
        assert result['rounds']['original']['candidate'] != owner.request.parent
        assert len(evaluations) == 2
        assert (directory/job_key('original', recovery=True)/'result.json').exists() == (scenario=='checkpoint')
    else:
        assert result['rounds']['original']['hypothesis_disposition'] == 'untested'
        assert result['campaign']['cycles'][0]['state'] == 'specification_unresolved'
        assert not (directory/'rounds/original/result.json').exists()
        assert len(evaluations) == (2 if scenario == 'revise' else 1)
        if scenario == 'revise':
            assert 'revised' in result['rounds']
            new = read_record(directory/'rounds/revised/plan.json')['plan']
            assert new['intervention']['specification'] != read_record(original)['plan']['intervention']['specification']
    resolution = directory/'campaign/000/rfis/000/resolution.json'
    record = read_record(resolution)
    resolution.write_text(json.dumps({**record, 'response': 'Unbound response'}))
    with pytest.raises(JournalIntegrityError, match='RFI resolution'):
        verify_study(root)


def test_expanded_rfi_research_authority_has_disjoint_turns(tmp_path):
    from pydantic import ValidationError
    from private_client_graph.research.coordinator.rsi_campaign_turn import research_turn_path, rfi_turn_path, turn_path

    team = TeamAllowance(direction=15, analysis=30, design=30, selection=25, recovery=15)
    with pytest.raises(ValidationError, match='Extended research allowances'):
        CampaignPolicy(root=tmp_path, team=team, implementation_recoveries=1, review_requests=2, interpretation_requests=2)
    assert CampaignPolicy(root=tmp_path, team=team, research_feedback=True, implementation_recoveries=1,
                          review_requests=2, interpretation_requests=2).team.total == 115
    turn_ids = []
    for cycle in range(12):
        turn_ids.extend(research_turn_path(tmp_path, cycle, n).name for n in range(team.total))
        turn_ids.extend(turn_path(tmp_path, cycle, n).name for n in (40, 41, 42, 50, 51, 52, 60, 61, 62, 63))
        turn_ids.extend(rfi_turn_path(tmp_path, cycle, n).name for n in range(team.total))
    assert len(set(turn_ids)) == len(turn_ids)
