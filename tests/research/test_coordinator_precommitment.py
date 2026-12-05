from argparse import Namespace
from decimal import Decimal
from pathlib import Path
import json
import socket
import sys

import httpx2
import pytest
import yaml

from private_client_graph.research.benchmark_v5.providers import ProviderResponse, packet_wire_input
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.coordinator import __main__ as cli, agent, arh_workflow
from private_client_graph.research.coordinator.agent import run_study
from private_client_graph.research.coordinator.authority import (
    REPOSITORY, Budget, CapacityError, StudySpec, authorize_study, preview_study, reserve_capacity,
)
from private_client_graph.research.coordinator.study import cancel_study, study_directory, verify_study
from test_research_coordinator import call, round_plan

PROFILE = REPOSITORY / 'research/protocols/benchmark-v5-deepseek-precommitment-checkpoint.yml'
GPT_PROFILE = PROFILE.with_name('benchmark-v5-gpt55-precommitment-checkpoint.yml')
RESPONSES = read_record(Path(__file__).with_name('fixtures') / 'benchmark_v5/deepseek-uncommitted-responses.json')['responses']
REFLECTOR = 'docs/agent_architectures/parallel-discovery-reflector.md'
DECLINE = call('finish', reason='no_useful_action', interpretation='The retained documentary observations cannot separate the mechanism.')


def forbidden(*args, **kwargs):
    pytest.fail('A provider or downstream workflow was invoked outside the substituted transport')


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket.socket, 'connect_ex', forbidden)
    monkeypatch.setattr(httpx2, 'post', forbidden)
    monkeypatch.setattr(httpx2.Client, 'send', forbidden)


@pytest.fixture
def checkpoint(tmp_path, request):
    return authorize_checkpoint(tmp_path / 'planning-checkpoint', getattr(request, 'param', PROFILE))


def authorize_checkpoint(root, profile):
    spec = StudySpec.model_validate(yaml.safe_load(profile.read_text()))
    plan = preview_study(spec)
    authorize_study(root, spec, approved_digest=plan.digest, approval_reference='Offline checkpoint fixture')
    return root, plan


def plan_call(**overrides):
    plan = round_plan() | {
        'cohorts': [
            {'name': 'supersession', 'eligibility': 'An executed instrument expressly supersedes the stale role.',
             'count': 2, 'minimum': 2},
            {'name': 'comparison', 'eligibility': 'A later operative record establishes the current role.',
             'count': 2, 'minimum': 2, 'control': True, 'comparability': 'Same role, cutoff and plausible stale cues.'},
        ],
        'judge_calls': 8,
        'guardrails': {'minimum_false_positive_removals': 1, 'maximum_true_positive_removals': 0,
                       'maximum_new_unavailable': 0, 'evidence': {'metric': 'proof_completion', 'minimum_delta': 0}},
    }
    return call('commit_round', **(plan | overrides))


def run_script(root, responses):
    packets = []
    scripted = iter(responses)

    def reason(packet):
        packets.append(packet)
        response = next(scripted)
        return response.model_copy(update={
            'model': packet.route.model, 'provider': 'OpenAI' if packet.route.family == 'openai' else 'DeepInfra',
            'prompt_tokens': 500, 'completion_tokens': 80, 'generation_id': f'fixture-{len(packets)}', 'usd': Decimal(0),
        })

    result = run_study(root, reason=reason, case_provider=forbidden, candidate=forbidden)
    return result, packets


def menu(packet):
    return {tool['function']['name'] for tool in packet.tools}


def outcomes(root):
    return [read_record(path) for path in sorted(study_directory(root).glob('turns/*/outcome.json'))]


@pytest.mark.parametrize('recorded_turn', [0, 1, 2, 5, 15])
def test_retained_multi_action_responses_execute_no_reads(checkpoint, recorded_turn):
    root, _ = checkpoint
    prefix = [call('inspect_document', path=REFLECTOR, line=1)] * (10 if recorded_turn == 15 else 0)
    supplied = ProviderResponse.model_validate(RESPONSES[str(recorded_turn)])
    state, packets = run_script(root, [*prefix, supplied, DECLINE])
    result = outcomes(root)[len(prefix)]
    assert result['status'] == 'rejected'
    assert result['validation_feedback']['issues'][0]['code'] == 'multiple_tool_calls'
    assert result['validation_feedback']['issues'][0]['path'] == ['tool_calls']
    assert 'Choose exactly one' in result['validation_feedback']['instruction']
    assert 'Wait for its result' in result['validation_feedback']['instruction']
    assert packets[-1].payload['last_tool_result'] == result
    assert [entry['turn'] for entry in packets[-1].payload['research_notebook']['index']] == ([0] if prefix else [])
    assert state['terminal']['reason'] == 'no_useful_action'
    assert verify_study(root)['precommitment'] is None


def test_retained_nonexistent_case_references_are_rejected_before_lookup(checkpoint):
    root, _ = checkpoint
    replies = [ProviderResponse.model_validate(RESPONSES[str(turn)]) for turn in (8, 9, 10, 11, 13)]
    _, packets = run_script(root, [*replies, DECLINE])
    for packet, outcome in zip(packets, outcomes(root), strict=True):
        assert not {'inspect_case', 'commission', 'evaluate', 'inspect_history'} & menu(packet)
        assert 'commit_round' in menu(packet)
        if outcome['status'] == 'rejected':
            assert outcome['validation_feedback']['issues'][0]['code'] == 'unavailable_tool'
            assert 'No such file' not in outcome['reason']


def test_retained_note_citations_receive_exact_fields_and_valid_turns(checkpoint):
    root, _ = checkpoint
    invalid = ProviderResponse.model_validate(RESPONSES['12'])
    multiple = ProviderResponse.model_validate(RESPONSES['0'])
    first = call('inspect_document', path=REFLECTOR, line=1)
    workflow = call('inspect_document', path='docs/workflows/benchmark-v5.md', line=1)
    later = call('inspect_document', path=REFLECTOR, line=40)
    _, packets = run_script(root, [multiple, multiple, multiple, first, workflow, first, first, later,
                                    invalid, DECLINE])
    issues = outcomes(root)[8]['validation_feedback']['issues']
    assert ['tool_calls', 0, 'arguments', 'observations', 3, 'turns', 3] in [row['path'] for row in issues]
    assert all('[3, 4]' in row['message'] for row in issues)
    scope = packets[8].payload['study_status']['standalone_tools']
    assert scope['notebook_turns'] == [3, 4]
    assert scope['phase'] == 'decide' and 'inspect_notebook' in menu(packets[8])
    assert verify_study(root)['research_notes'] == []


@pytest.mark.parametrize('checkpoint', [PROFILE, GPT_PROFILE], indirect=True)
def test_closure_rejects_retained_out_of_menu_read_then_commits_in_last_turn(checkpoint):
    root, plan = checkpoint
    held = [call('inspect_document', path=REFLECTOR, line=1)] * 10
    rejected = ProviderResponse.model_validate(RESPONSES['14'])
    state, packets = run_script(root, [*held, rejected, plan_call()])
    assert all(menu(packet) == {'commit_round', 'finish'} for packet in packets[-2:])
    assert 'protected final decision' in packets[-1].payload['progress']['next_action_feedback']
    assert outcomes(root)[10]['validation_feedback']['issues'][0]['code'] == 'unavailable_tool'
    assert state['terminal']['reason'] == 'precommitment_recorded'
    replay = verify_study(root)
    assert replay['precommitment']['scientific_review'] == 'pending'
    assert replay['precommitment']['dispatch_authorized'] is False
    assert replay['rounds'] == {}
    assert state['budget']['attempts_used'] == plan.spec.attempts == 12
    holds = study_directory(root) / 'capacity'
    assert read_record(holds / 'reason-000009.json')['protected']['attempts'] == 2
    assert read_record(holds / 'reason-000010.json')['protected']['attempts'] == 0
    assert not list(root.glob('v5-cases/*')) and not list(root.glob('*/v5-binding.json'))


def test_exhaustion_replays_with_no_extra_attempt_or_false_decline(checkpoint):
    root, plan = checkpoint
    invalid = ProviderResponse.model_validate(RESPONSES['0'])
    state, packets = run_script(root, [invalid] * plan.spec.attempts)
    assert len(packets) == state['budget']['attempts_used'] == plan.spec.attempts
    assert state['terminal']['reason'] == 'no_useful_action'
    assert outcomes(root)[-1] == {'status': 'progress_stopped'}
    assert verify_study(root)['precommitment'] is None


def test_repairable_note_can_advance_to_valid_commitment(checkpoint):
    root, _ = checkpoint
    read = call('inspect_document', path=REFLECTOR, line=1)
    note = call('record_research', topic='checkpoint_decision', decision='Compare qualified documentary patterns.',
                observations=[{'finding': 'The treatment uses its own parent.', 'turns': [0]}])
    state, packets = run_script(root, [read, note, plan_call()])
    assert state['terminal']['reason'] == 'precommitment_recorded'
    assert 'inspect_notebook' in menu(packets[1])
    result = verify_study(root)
    assert result['research_notes'][0]['observations'][0]['turns'] == [0]
    assert [cohort['control'] for cohort in result['precommitment']['plan']['cohorts']] == [False, True]


def test_native_schema_acceptance_alone_does_not_complete_checkpoint(checkpoint):
    root, _ = checkpoint
    invalid = plan_call(cohorts=round_plan()['cohorts'])
    state, packets = run_script(root, [invalid, DECLINE])
    assert 'two mechanism histories and two comparable control histories' in packets[1].payload['last_tool_result']['reason']
    assert state['terminal']['reason'] == 'no_useful_action'
    assert verify_study(root)['precommitment'] is None
    assert not (study_directory(root) / 'precommitment.json').exists()


@pytest.mark.parametrize('kind', ['case', 'evaluation'])
def test_checkpoint_ledger_rejects_downstream_authority(checkpoint, kind):
    root, plan = checkpoint
    assert plan.operations == ('coordinator_reasoning',)
    assert plan.case_path.attempts == 0
    with pytest.raises(CapacityError, match='reasoning only'):
        reserve_capacity(root, 'unauthorized', 'fixture', Budget(attempts=1), kind=kind)


def test_checkpoint_opt_in_cannot_be_combined_with_case_authority():
    data = yaml.safe_load(PROFILE.read_text())
    data['case_policy'] = {}
    with pytest.raises(ValueError, match='reasoning-only authority'):
        StudySpec.model_validate(data)


def test_checkpoint_tool_menu_cannot_replace_the_retained_execution_menu():
    retained = PROFILE.with_name('benchmark-v5-standalone-decoy-execution.yml')
    data = yaml.safe_load(retained.read_text())
    data['standalone_tools'] = 'state-aware-v1'
    with pytest.raises(ValueError, match='cannot be combined with RSI or retained execution policies'):
        StudySpec.model_validate(data)


def test_minimum_grant_preserves_a_research_turn_and_two_final_decisions(tmp_path):
    data = yaml.safe_load(PROFILE.read_text())
    data.update(attempts=3, max_usd='0.847872', provider_limits={'openrouter': '0.847872', 'deepseek': '0'})
    spec = StudySpec.model_validate(data)
    plan = preview_study(spec)
    authorize_study(tmp_path, spec, approved_digest=plan.digest, approval_reference='Offline minimum grant')
    state, packets = run_script(tmp_path, [call('record_research', topic='checkpoint_decision', decision='Evidence is too limited.'), DECLINE])
    assert {'commit_round', 'finish', 'record_research'} <= menu(packets[0])
    assert outcomes(tmp_path)[0]['status'] == 'accepted'
    assert menu(packets[1]) == {'commit_round', 'finish'}
    assert state['terminal']['reason'] == 'no_useful_action'
    assert verify_study(tmp_path)['precommitment'] is None


@pytest.mark.parametrize('checkpoint', [PROFILE, GPT_PROFILE], indirect=True)
def test_wire_keeps_high_reasoning_and_prominent_single_action_instructions(checkpoint, monkeypatch):
    root, plan = checkpoint
    serving_label = 'OpenAI' if plan.route.family == 'openai' else 'DeepInfra'
    monkeypatch.setenv('OPENROUTER_API_KEY', 'fixture-router')
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    monkeypatch.setattr('private_client_graph.research.coordinator.__main__._clean_checkout', lambda: None)
    observed = []

    def post(url, *, json, headers, timeout):
        observed.append(json)
        first = json['messages'][0]['content'].splitlines()[0]
        assert first.startswith('Choose exactly one advertised native tool')
        assert 'Wait for its result' in first
        assert 'Case commissioning and Evaluation are outside this grant' in json['messages'][0]['content']
        assert json['reasoning'] == {'effort': 'high', 'exclude': True}
        assert json['tool_choice'] == 'auto' and 'parallel_tool_calls' not in json
        assert json['provider']['only'] == [plan.route.provider]
        assert json['provider']['require_parameters'] and not json['provider']['allow_fallbacks']
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'model': json['model'], 'provider': serving_label, 'id': 'fixture-wire', 'usage': {'cost': 0},
            'choices': [{'finish_reason': 'tool_calls', 'message': {'tool_calls': DECLINE.tool_calls}}],
        })

    monkeypatch.setattr(httpx2, 'post', post)
    result = cli._dispatch(Namespace(action='run', root=root))
    assert result['terminal']['reason'] == 'no_useful_action' and len(observed) == 1


def test_matched_checkpoint_changes_only_provider_configuration(tmp_path):
    script = [call('inspect_document', path=REFLECTOR, line=1)] * 10 + [plan_call()]
    deepseek_root, deepseek = authorize_checkpoint(tmp_path / 'deepseek', PROFILE)
    gpt_root, gpt = authorize_checkpoint(tmp_path / 'gpt', GPT_PROFILE)
    provider_fields = {'reasoning_profile', 'max_usd', 'provider_limits'}
    assert deepseek.spec.model_dump(exclude=provider_fields) == gpt.spec.model_dump(exclude=provider_fields)
    assert gpt.spec.max_usd == Decimal('15.335424') == gpt.spec.attempts * gpt.route.reservation
    assert gpt.spec.provider_limits.deepseek == 0
    assert deepseek.operations == gpt.operations == ('coordinator_reasoning',)
    assert deepseek.case_path == gpt.case_path
    assert deepseek.route.input_limit == gpt.route.input_limit == 65536
    assert deepseek.route.output_limit == gpt.route.output_limit == 24576

    _, deepseek_packets = run_script(deepseek_root, script)
    _, gpt_packets = run_script(gpt_root, script)
    for left, right in zip(deepseek_packets, gpt_packets, strict=True):
        assert left.prompt == right.prompt and left.tools == right.tools
        assert left.payload['study_status']['standalone_tools'] == right.payload['study_status']['standalone_tools']
        assert left.payload['brief'] == right.payload['brief']
        assert packet_wire_input(left)[1]['tool_choice'] == packet_wire_input(right)[1]['tool_choice'] == 'auto'
    assert packet_wire_input(gpt_packets[0].model_copy(update={'tool_choice': None}))[1]['tool_choice'] == 'required'
    assert verify_study(deepseek_root)['precommitment'] == verify_study(gpt_root)['precommitment']


def test_tampering_with_frozen_plan_is_detected_provider_free(checkpoint):
    root, _ = checkpoint
    run_script(root, [plan_call()])
    record = study_directory(root) / 'precommitment.json'
    mutated = read_record(record)
    mutated['plan']['hypothesis']['mechanism'] = 'Altered after the fact.'
    record.write_text(json.dumps(mutated))
    with pytest.raises(JournalIntegrityError, match='frozen precommitment differs'):
        verify_study(root)


def test_resumes_publication_of_an_already_retained_commitment(checkpoint):
    root, _ = checkpoint
    state, _ = run_script(root, [plan_call()])
    directory = study_directory(root)
    (directory / 'precommitment.json').unlink()
    (directory / 'terminal.json').unlink()
    resumed = run_study(root, reason=forbidden, case_provider=forbidden, candidate=forbidden)
    assert resumed == state
    assert verify_study(root)['precommitment']['scientific_review'] == 'pending'


def test_native_checkpoint_cli_rejects_resume_before_loading_credentials(checkpoint, monkeypatch):
    root, _ = checkpoint
    monkeypatch.setattr(cli, '_clean_checkout', lambda: None)
    monkeypatch.setattr(cli, '_provider_keys', forbidden)
    with pytest.raises(ValueError, match='Use run to continue a native study'):
        cli._dispatch(Namespace(action='resume', root=root))
    assert verify_study(root)['status']['budget']['attempts_used'] == 0


def _checkpoint_cli(tmp_path, monkeypatch, capsys, runner):
    monkeypatch.setattr(cli, '_clean_checkout', lambda: None)
    monkeypatch.setenv('OPENROUTER_API_KEY', 'fixture-router')
    spec = tmp_path / f'{runner}.yml'
    spec.write_text(GPT_PROFILE.read_text() + f'\narh_runner: {runner}\n')
    root = tmp_path / runner

    def execute(*args):
        monkeypatch.setattr(sys, 'argv', ['coordinator', '--root', str(root), *args])
        cli.main()
        return json.loads(capsys.readouterr().out)

    plan = execute('preflight', str(spec))
    assert plan['spec'].get('arh_runner') == (None if runner == 'native' else 'langgraph')
    execute('authorize', str(spec), '--approve-digest', plan['digest'], '--approval-reference', 'Substituted CLI test')
    return root, execute


def _substitute_checkpoint_openrouter(monkeypatch, actions):
    calls = []
    replies = iter(actions)

    def respond(url, **kwargs):
        request = kwargs['json']
        calls.append(request)
        action = next(replies)
        response = {'id': f'fixture-{len(calls)}', 'model': request['model'], 'provider': 'OpenAI',
                    'choices': [{'finish_reason': 'tool_calls', 'message': {'role': 'assistant',
                                  'content': '', 'tool_calls': action.tool_calls}}],
                    'usage': {'prompt_tokens': 500, 'completion_tokens': 80, 'cost': 0.001}}
        return httpx2.Response(200, request=httpx2.Request('POST', url), json=response)

    monkeypatch.setattr(httpx2, 'post', respond)
    return calls


def test_arh_precommitment_matches_native_cli(tmp_path, monkeypatch, capsys):
    calls = _substitute_checkpoint_openrouter(monkeypatch, [plan_call(), plan_call()])
    reports = {}
    for runner in ('native', 'langgraph'):
        _, execute = _checkpoint_cli(tmp_path, monkeypatch, capsys, runner)
        status = execute('run')
        assert status['terminal']['reason'] == 'precommitment_recorded'
        if runner == 'langgraph':
            assert status['workflow']['checkpoint']['state'] == 'idle'
        reports[runner] = execute('verify')

    native, graph = reports['native'], reports['langgraph']
    assert len(calls) == 2
    assert graph['precommitment'] == native['precommitment']
    assert graph['precommitment']['scientific_review'] == 'pending'
    assert graph['precommitment']['dispatch_authorized'] is False
    assert graph['rounds'] == native['rounds'] == {}
    assert graph['status']['budget'] == native['status']['budget']


@pytest.mark.parametrize('failure', ['response_lost', 'retained_response', 'retained_outcome', 'cancel_paused'])
def test_arh_cli_reconciles_reasoning_without_redispatch(tmp_path, monkeypatch, capsys, failure):
    root, execute = _checkpoint_cli(tmp_path, monkeypatch, capsys, 'langgraph')
    assert execute('status')['workflow']['phase'] == 'authorized'
    calls = _substitute_checkpoint_openrouter(monkeypatch, [plan_call(), plan_call()] if failure == 'response_lost' else [plan_call()])
    put_record = agent.put_record
    target = 'outcome.json' if failure == 'retained_outcome' else 'response.json'
    interrupted = False

    def interrupt_turn(path, value):
        nonlocal interrupted
        if not interrupted and path.parent.name == '000000' and path.name == target:
            interrupted = True
            if failure == 'response_lost':
                raise RuntimeError('Lost process before response publication')
            put_record(path, value)
            raise BlockingIOError('Pause after durable publication')
        put_record(path, value)

    monkeypatch.setattr(agent, 'put_record', interrupt_turn)
    if failure == 'response_lost':
        with pytest.raises(RuntimeError, match='before response publication'):
            execute('run')
        assert execute('status')['workflow']['checkpoint']['state'] == 'pending'
    else:
        paused = execute('run')['workflow']
        assert paused['checkpoint']['state'] == 'paused'
        assert paused['operator_interrupts'] == [{'phase': 'coordinator_turn', 'reason': 'transient_local_io'}]
        operation, = paused['operations']
        assert operation['operation'] == 'reason-000000' and operation['consumed_attempts'] == 1
        if failure in ('retained_response', 'cancel_paused'):
            assert operation['state'] == 'uncertain' and operation['settlement'] is None
        assert execute('run')['workflow']['checkpoint'] == paused['checkpoint']
    assert len(calls) == 1
    if failure == 'cancel_paused':
        execute('cancel')
    resumed = execute('resume')
    terminal = 'owner_cancelled' if failure == 'cancel_paused' else 'precommitment_recorded'
    assert resumed['terminal']['reason'] == terminal
    assert execute('run')['terminal'] == resumed['terminal']
    assert len(calls) == (2 if failure == 'response_lost' else 1)
    (study_directory(root) / 'arh-workflow-v1.sqlite').unlink()
    report = execute('verify')
    assert report['status']['budget']['attempts_used'] == len(calls)
    if failure == 'response_lost':
        assert read_record(study_directory(root) / 'settled/reason-000000.json')['usd'] != '0.001'
        assert not (study_directory(root) / 'turns/000000/response.json').exists()
        assert outcomes(root)[0]['status'] == 'provider_attempt_unavailable'
    assert report['status']['terminal']['reason'] == terminal


def test_arh_cli_uses_scheduler_headroom_for_the_protected_decision(tmp_path, monkeypatch, capsys):
    _, execute = _checkpoint_cli(tmp_path, monkeypatch, capsys, 'langgraph')
    config = arh_workflow._config
    monkeypatch.setattr(arh_workflow, '_config', lambda plan: config(plan) | {'recursion_limit': 8})
    calls = _substitute_checkpoint_openrouter(monkeypatch, [plan_call()])
    status = execute('run')
    assert status['terminal']['reason'] == 'precommitment_recorded'
    assert 'protected_decision' in status['workflow']['completed_nodes']
    assert {tool['function']['name'] for tool in calls[0]['tools']} == {'commit_round', 'finish'}
    assert status['budget']['attempts_used'] == len(calls) == 1


def test_owner_cancellation_enforces_zero_reasoning_dispatch(checkpoint):
    root, _ = checkpoint
    cancel_study(root)
    result = run_study(root, reason=forbidden, case_provider=forbidden, candidate=forbidden)
    assert result['terminal']['reason'] == 'owner_cancelled'
    assert verify_study(root)['status']['budget']['attempts_used'] == 0
