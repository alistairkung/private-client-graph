"""Exercise continuation admission, construction and both gate outcomes through the CLI."""
from decimal import Decimal
from itertools import count
import json
from pathlib import Path
import subprocess

import httpx2
import pytest
import yaml

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.case import _documentary_identity, continue_case, preflight_case, submit_case
from private_client_graph.research.benchmark_v5.comparison import operational_changes
from private_client_graph.research.benchmark_v5.contracts import CaseRequest
from private_client_graph.research.benchmark_v5.evaluation import EvaluationPlan
from private_client_graph.research.benchmark_v5.providers import ProviderResponse
from private_client_graph.research.benchmark_v5.retained_case import RetainedRuntime
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.coordinator import __main__ as cli, study
from private_client_graph.research.coordinator.prospective_continuation import COHORTS, retained_mechanism_draft
from private_client_graph.research.retained_inputs import value_digest
from test_arh_prospective_execution import CHECKPOINT, EXECUTION, _authorize, execute
from test_coordinator_precommitment import _substitute_checkpoint_openrouter, call, plan_call


_ROUND = 'retained-cohort'
_HISTORIES = ('Birch', 'Alder', 'Oak', 'Yew')
_DEFECT = 'Filing date missing.'
_FILED = 'Filed on 2 January 2025.'


def _texts(history):
    trust = f'{history} Trust'
    names = [f'{history} Trustee {index}' for index in range(1, 15)]
    deed = [f'{name} is trustee of {trust}.' for name in names]
    minute = f'{history} office confirmed the appointments and referred informally to {history} Parent and {history} Child.'
    return trust, names, deed, minute


def _design(history):
    trust, _names, deed, minute = _texts(history)
    return {'cutoff': '2025-03-01', 'setting': trust, 'contribution': f'Independent {trust} archive.',
            'documentary_independence': f'Separate synthetic authors and custody for {trust}.',
            'coverage_reflection': 'The deed, office minute and filing slip form separate Sources.',
            'sources': [{'id': key, 'participant': f'{history} office', 'date': '2025-01-02',
                         'purpose': f'{key} of {trust}', 'known_facts': [text]}
                        for key, text in [('deed', ' '.join(deed)), ('minute', minute), ('notice', _FILED)]]}


def _fixture_case(packet):
    wire = packet.payload
    text = json.dumps(wire)
    history = next((entry for entry in _HISTORIES if f'{entry} Trust' in text), None)
    if packet.stage == 'design':
        return ProviderResponse(output=_design(wire['documentary_brief'].split()[-1]))
    if packet.stage == 'author':
        return ProviderResponse(output={'title': wire['purpose'], 'text': wire['known_facts'][0]})
    if packet.stage == 'reflect':
        findings = wire.get('outstanding_findings', [])
        if findings:
            pending, = findings
            if any(document['text'] == _DEFECT for document in wire['sources']):
                if wire['turns_remaining'] == 19:
                    return call('disposition_findings', rationale='Try leaving the retained defect for later.',
                                accept=False, dispositions=[{'finding_id': pending['id'], 'status': 'deferred',
                                                             'reason': 'Defer for now.', 'basis': []}])
                assert 'Resolve or refute each retained finding' in json.dumps(wire['feedback'])
                return call('repair_draft', rationale='Supply the committed filing date.',
                            findings=[pending['finding']], briefs=[])
            assert wire['repairs_remaining'] == 2
            return call('disposition_findings', rationale='The revised Source supplies its filing date.',
                        accept=True, dispositions=[{'finding_id': pending['id'], 'status': 'resolved',
                                                     'reason': 'The targeted change supplies the date.',
                                                     'basis': [{'source_id': 'notice', 'quote': _FILED}]}])
        return call('accept', rationale='The independent Sources are ready for blind qualification.')
    if packet.stage == 'coordinate':
        return call('accept', rationale='The independent native qualification is complete.')
    assert history is not None
    trust, names, sentences, minute = _texts(history)
    rows = []
    for name, sentence in zip(names, sentences, strict=True):
        edge = {'source': name, 'predicate': 'trustee_of', 'target': trust}
        citations = [{'source_id': 'deed', 'quote': sentence}, {'source_id': 'minute', 'quote': minute}]
        if packet.stage == 'review':
            rows.append({**edge, 'position': 'support', 'confidence': 'high', 'timing': 'current',
                         'reason': 'Operative appointment and independent corroboration.',
                         'routes': [{'complete': True, 'members': citations}]})
        else:
            rows.append({**edge, 'decision': 'supported', 'reason': 'Signed appointment and corroboration.',
                         'support': citations, 'alternatives': [{'members': citations,
                                                                  'contributions': ['Deed', 'Office minute']}],
                         'single_source_check': 'complete_no_alternative'})
    if packet.stage == 'review':
        return ProviderResponse(output={'relationships': rows, 'unresolved': [], 'contradictions': []})
    if packet.stage == 'adjudicate':
        return ProviderResponse(output={'rulings': rows, 'inspected_sources': ['deed', 'minute', 'notice'],
                                        'limitations': []})
    if packet.stage == 'search_plan':
        return ProviderResponse(output={'terms': [trust]})
    assert packet.stage == 'utility'
    return ProviderResponse(output={key: 'adequate' for key in ('documentary_realism', 'natural_evidence',
        'ontology_fit', 'portfolio_contribution', 'history_independence')} | {'rationale': 'Independent synthetic files.'})


def _checkpoint(tmp_path, execute, monkeypatch):
    checkpoint = tmp_path / 'checkpoint'
    proposal = plan_call(round_id=_ROUND, run_seconds=360, judge_calls=12,
                         stopping_rule='Close inconclusive if the sealed parent does not satisfy the frozen cohorts.',
                         cohorts=[{'name': cohort, 'eligibility': 'Independent trust archive with formal Evidence.',
                                   'count': 1, 'minimum': 1, 'control': index >= 2,
                                   'comparability': 'Comparable Source and parent edge bands.'}
                                  for index, cohort in enumerate(COHORTS)])
    _substitute_checkpoint_openrouter(monkeypatch, [proposal])
    checkpoint_plan = _authorize(execute, checkpoint, CHECKPOINT)
    execute(checkpoint, 'run')
    replay = execute(checkpoint, 'verify')
    commitment = replay['precommitment']
    review = tmp_path / 'approval.json'
    put_record(review, {'checkpoint_grant': checkpoint_plan['digest'], 'precommitment': commitment['digest'],
                        'decision': 'approved', 'reviewer': 'Independent fixture', 'rationale': 'Cohort design approved.'})
    spec = yaml.safe_load(EXECUTION.read_text())
    spec['standalone_execution'].update(precommitment=commitment['digest'], independent_review=checksum(review.read_bytes()),
        prospective={'checkpoint_root': str(checkpoint), 'checkpoint_grant': checkpoint_plan['digest'], 'review': str(review)})
    return checkpoint, replay, spec


def _fixture_archive(tmp_path, execute, monkeypatch, checkpoint, checkpoint_replay, spec):
    root, request = tmp_path / 'donor', tmp_path / 'donor.json'
    put_record(request, spec)
    source = _authorize(execute, root, request)
    policy = CaseRequest.model_validate(spec['case_policy']).model_copy(update={'documentary_brief': 'Fixture Birch'})
    native = preflight_case(policy)
    identity = submit_case(root, native, request_key='qualified-fixture')
    result = continue_case(root, identity, _fixture_case)
    assert result.admission is not None and len(result.admission.reference.proofs) == 14, result.reason
    round_directory = study.study_directory(root) / 'rounds' / _ROUND
    eligibility = {'slot': 'commission_03', 'round_id': _ROUND, 'case_id': identity, 'cohort': COHORTS[0],
                   'eligible': True, 'native_disposition': 'admitted', 'rationale': 'The signed appointments qualify.',
                   'evidence': [{'source_id': 'deed', 'quote': _texts('Birch')[2][0]}]}
    terminal = {'reason': 'no_useful_action', 'interpretation': 'The original cohort fell short.'}
    put_record(round_directory / 'cases' / 'commission_03.json', {'case_id': identity,
               'request': {'cohort': COHORTS[0], 'objective': 'relationship_coverage'}})
    put_record(round_directory / 'eligibility' / 'commission_03.json', eligibility)
    previous = 'retained-draft'
    put_record(round_directory / 'cases' / 'commission_04.json', {'case_id': previous,
               'request': {'cohort': COHORTS[1], 'brief': 'Retained Alder', 'objective': 'relationship_coverage'}})
    former = root / 'v5-cases' / previous
    outcome = result.objective_outcome.model_copy(update={'qualification_rounds': 0, 'status': 'incomplete'})
    put_record(former / 'result.json', result.model_copy(update={'case_id': previous, 'admission': None,
               'disposition': 'failed', 'objective_outcome': outcome}).model_dump(mode='json'))
    matter = _design('Alder')
    sources = [{'id': brief['id'], 'title': brief['purpose'], 'text': brief['known_facts'][0]}
               for brief in matter['sources']]
    sources[-1]['text'] = _DEFECT
    finding = {'source_id': 'notice', 'reason': 'Supply the missing filing date.',
               'basis': [{'source_id': 'notice', 'quote': _DEFECT}]}
    finding_id = 'f-' + value_digest(finding)[:12]
    put_record(former / 'attempts' / 'draft-reflection-stop.json', {'status': 'progress_limit', 'outstanding_findings': [finding_id]})
    put_record(former / 'attempts' / 'r0-reflect-20.decision.json', {'draft_digest': value_digest(sources), 'findings': [{
        'id': finding_id, 'finding': finding, 'first_seen': 'r0-reflect-1', 'attempts': [], 'disposition': None,
        'original_source_digest': value_digest(_DEFECT)}]})
    put_record(former / 'attempts' / 'r0-reflect-20.start.json', {'request': {'payload': {'matter': matter, 'sources': sources}}})
    draft = retained_mechanism_draft(root, round_directory, 'commission_04')
    original_replay = {'status': {'terminal': terminal, 'round_progress': {_ROUND: {'eligibility': [eligibility]}}},
                       'rounds': {_ROUND: {'verdict': 'inconclusive'}}}

    def archived(_runtime, _module, selected, *args):
        if selected == checkpoint:
            return checkpoint_replay
        assert selected == root
        return result.model_dump(mode='json') if args else original_replay

    monkeypatch.setattr(RetainedRuntime, 'verify', archived)
    spec['standalone_execution'].update(profile='pcg-standalone-prospective-continuation-v1',
        matching={'sources': [4], 'formal_targets': [15], 'parent_edges': [16], 'maximum_control_opportunities': 0},
        continuation={'execution_root': str(tmp_path / 'continuation'),
                      'source_grant': source['digest'], 'source_terminal': value_digest(terminal),
                      'draft_digest': value_digest(draft.draft.model_dump(mode='json')),
                      'enrollment': {'slot': 'commission_03', 'eligibility_digest': value_digest(eligibility),
                          'admission': {'source_root': str(root), 'case_id': identity, 'result_digest': value_digest(result.model_dump(mode='json')),
                              'admission_digest': value_digest(result.admission.model_dump(mode='json')),
                              'documentary_digest': _documentary_identity(result.admission),
                              'runtime': {'checkout': str(tmp_path / 'archived-runtime'), 'revision': source['revision']}}}})
    return identity, eligibility


def _substitute_continuation(monkeypatch, outcome):
    events = []
    generations = count(1)
    controls = {COHORTS[2]: 'Oak', COHORTS[3]: 'Yew'}
    permit = outcome not in ('zero', 'excess_control', 'insufficient_parent')
    excess_control = outcome == 'excess_control'

    def reason(packet):
        available = {tool['function']['name'] for tool in packet.tools}
        context = packet.payload['current_study_decision']
        if 'commission' in available:
            cohort = context['commissionable_cohorts'][0]
            events.append(cohort)
            arguments = {'cohort': cohort} if len(context['commissionable_cohorts']) > 1 else {}
            if cohort in controls:
                brief = f'Fixture {controls[cohort]}'
            else:
                brief = 'Fixture Alder' if outcome == 'fresh_mechanism' else context['recover_mechanism']['brief']
            action = call('commission', brief=brief, **arguments)
        elif 'assess_case' in available:
            packet_case, = context['eligibility_packets']
            action = call('assess_case', eligible=True, rationale='Separate qualifying history with comparable Sources.',
                          evidence=[{'source_id': 'deed', 'quote': packet_case['sources'][0]['text']}])
        elif 'await_case' in available:
            action = call('await_case')
        else:
            assert 'finish' in available
            if permit:
                assert context['parent_gate']['allowed']
                action = call('finish', reason='objective_achieved', interpretation='The exact matched pair completed.')
            else:
                assert not context['parent_gate']['allowed']
                action = call('finish', interpretation='The sealed parent has no eligible pruning opportunity.')
        return metered(packet, action)

    def metered(packet, reply):
        return reply.model_copy(update={'model': packet.route.model, 'provider': packet.route.provider.removesuffix('/fp8'),
                                        'generation_id': f'gen-fixture-{next(generations)}',
                                        'prompt_tokens': 900, 'completion_tokens': 100, 'usd': Decimal('0.001')})

    def direct(_client, request, **_kwargs):
        body = json.loads(request.content)
        user = body['messages'][1]['content']
        history, = [entry for entry in _HISTORIES if f'{entry} Trust' in user]
        trust, names, sentences, minute = _texts(history)
        if body.get('tools'):
            events.append('parent')
            relationships = [{'source_name': name, 'relationship_type': 'trustee_of', 'target_name': trust,
                              'source_id': 'deed', 'supporting_text': sentence}
                             for name, sentence in zip(names, sentences, strict=True)]
            if ((permit or excess_control) and history in _HISTORIES[:2]) or (excess_control and history == 'Oak'):
                relationships.append({'source_name': f'{history} Child', 'relationship_type': 'trustee_of',
                                      'target_name': trust, 'source_id': 'minute', 'supporting_text': minute})
            action = call(body['tools'][0]['function']['name'], relationships=relationships, findings=[])
            message = {'role': 'assistant', 'content': '', 'tool_calls': action.tool_calls}
        else:
            events.append('child')
            if outcome == 'unavailable_child':
                raise httpx2.ConnectError('Substituted unavailable Reflector Condition', request=request)
            message = {'role': 'assistant', 'content': json.dumps({'decisions': []})}
        return httpx2.Response(200, request=request, json={'id': f'gen-fixture-{next(generations)}',
            'model': body['model'], 'object': 'chat.completion', 'created': 1,
            'choices': [{'index': 0, 'message': message, 'finish_reason': 'tool_calls' if body.get('tools') else 'stop'}],
            'usage': {'prompt_tokens': 900, 'completion_tokens': 100, 'total_tokens': 1000}})

    monkeypatch.setattr(cli, 'OpenRouter', lambda _key: reason)
    monkeypatch.setattr(cli, 'CaseOpenRouter', lambda _key: lambda packet: metered(packet, _fixture_case(packet)))
    monkeypatch.setattr(httpx2.Client, 'send', direct)
    return events


@pytest.mark.parametrize('outcome', ['allow', 'zero', 'excess_control', 'altered_parent', 'unavailable_child',
                                    'fresh_mechanism', 'owner_cancelled', 'insufficient_parent'])
def test_actual_cli_imports_and_recovers_before_sealed_parent_gate(tmp_path, execute, monkeypatch, outcome):
    permit = outcome not in ('zero', 'excess_control', 'insufficient_parent')
    excess_control = outcome == 'excess_control'
    checkpoint, checkpoint_replay, spec = _checkpoint(tmp_path, execute, monkeypatch)
    identity, eligibility = _fixture_archive(tmp_path, execute, monkeypatch, checkpoint, checkpoint_replay, spec)
    request, root = tmp_path / 'continuation.json', tmp_path / 'continuation'
    if outcome in ('allow', 'insufficient_parent'):
        spec['rolling_funding'] = {'directory': str(tmp_path / 'wallet'),
                                   'openrouter_protected_usd': '1', 'deepseek_protected_usd': '1'}
        monkeypatch.setattr('private_client_graph.research.provider_funding.read_provider_headroom',
                            lambda provider, *_, **__: Decimal('1.4') if provider == 'deepseek'
                            and outcome == 'insufficient_parent' else Decimal('6'))
    put_record(request, spec)
    wrong_root = tmp_path / 'unapproved-root'
    with pytest.raises(SystemExit, match='2'):
        execute(wrong_root, 'preflight', request)
    assert not wrong_root.exists()
    archive_path = checkpoint / 'new-custody'
    spec['standalone_execution']['continuation']['execution_root'] = str(archive_path)
    put_record(tmp_path / 'overlapping-request.json', spec)
    with pytest.raises(SystemExit, match='2'):
        execute(archive_path, 'preflight', tmp_path / 'overlapping-request.json')
    assert not archive_path.exists()
    frozen = _authorize(execute, root, request)
    assert frozen['admitted_round'] == checkpoint_replay['precommitment']['plan']
    if outcome == 'allow':
        assert Decimal(frozen['spec']['max_usd']) > Decimal('6')
    events = _substitute_continuation(monkeypatch, outcome)
    interruptions = []
    run_arm = study.Study._run_arm

    def interrupt_before_child(self, directory, plan, snapshot, label, **kwargs):
        if permit and label == 'treatment' and not interruptions:
            assert read_record(directory / 'parent-gate.json')['allowed']
            interruptions.append(label)
            raise BlockingIOError('Parent gate is durable before child dispatch')
        return run_arm(self, directory, plan, snapshot, label, **kwargs)

    monkeypatch.setattr(study.Study, '_run_arm', interrupt_before_child)
    status = execute(root, 'run')
    directory = study.study_directory(root) / 'rounds' / _ROUND
    if permit:
        assert interruptions == ['treatment'] and status['terminal'] is None
        assert events.count('parent') == 8 and 'child' not in events
        if outcome == 'altered_parent':
            path = directory / 'baseline-result.json'
            record = read_record(path)
            record['cases'][0]['fp'] = []
            path.write_text(json.dumps(record))
            status = execute(root, 'resume')
            assert status['terminal']['reason'] == 'integrity_stop'
            assert events.count('parent') == 8 and 'child' not in events
            return
        if outcome == 'owner_cancelled':
            status = execute(root, 'cancel')
            assert status['terminal'] is None
            assert read_record(directory.parents[1] / 'cancel.json') == {'reason': 'owner_cancelled'}
            status = execute(root, 'resume')
            assert status['terminal']['reason'] == 'owner_cancelled'
            assert execute(root, 'verify')['status']['terminal'] == status['terminal']
            assert events.count('parent') == 8 and 'child' not in events
            return
        status = execute(root, 'resume')
    assert status['terminal']['reason'] == ('objective_achieved' if permit else 'no_useful_action'), status
    if outcome == 'allow':
        assert Decimal(status['funding']['openrouter']['verified_usd']) > 0
        assert status['funding']['openrouter']['outstanding_usd'] == '0'
    assert read_record(directory / 'eligibility' / 'commission_03.json') == eligibility
    assert not (root / 'v5-cases' / identity).exists()
    assert events[:3] == [*COHORTS[2:], COHORTS[1]]
    recovered = [row for path in (directory / 'cases').glob('*.json') if (row := read_record(path)).get('recovered_from')]
    assert [row['recovered_from'] for row in recovered] == ([] if outcome == 'fresh_mechanism' else ['retained-draft'])
    gate = read_record(directory / 'parent-gate.json')
    assert gate['allowed'] is permit
    expected_children = 1 if outcome == 'unavailable_child' else 4 if permit else 0
    assert events.count('parent') == (0 if outcome == 'insufficient_parent' else 8)
    assert events.count('child') == expected_children
    if outcome == 'insufficient_parent':
        assert status['funding']['deepseek']['outstanding_usd'] == '0'
        parent = read_record(directory / 'baseline-result.json')
        assert parent['operations']['attempts'] == 0
        assert 'cannot fund' in parent['execution_stop']
    if outcome == 'insufficient_parent':
        assert all(row['opportunity_state'] == 'unknown' for row in gate['histories'].values())
    else:
        assert gate['histories'][COHORTS[0]]['opportunity_state'] == ('positive' if permit or excess_control else 'zero')
        assert gate['histories'][COHORTS[2]]['opportunity_state'] == ('positive' if excess_control else 'zero')
    assert (directory / 'treatment-run.json').exists() is permit
    previous = list(events)
    replay = execute(root, 'verify')
    assert replay['status']['terminal'] == status['terminal']
    assert replay['parent_gates'][_ROUND] == gate
    assert events == previous
    if permit:
        result = replay['rounds'][_ROUND]
        assert result['comparison']['right']['operations']['upstream_run_id'] == gate['parent']
        parent, child = [EvaluationPlan.model_validate(read_record(root / result[label] / 'v5-binding.json'))
                         for label in ('baseline', 'treatment')]
        changed = child.request.model_copy(update={'task_cap': child.request.task_cap + 1})
        differences = operational_changes(parent, child.model_copy(update={'request': changed}))
        assert [item.path for item in differences][-2:] == ['stop_on_unavailable', 'task_cap']
        if outcome == 'unavailable_child':
            assert result['verdict'] == 'inconclusive'
            assert [row['outcome'] for row in result['comparison']['right']['cases']] == [
                'provider_error', 'unattempted', 'unattempted', 'unattempted']


def test_retained_runtime_uses_the_real_provider_free_checkpoint_cli(tmp_path, execute, monkeypatch):
    checkpoint, replay, _ = _checkpoint(tmp_path, execute, monkeypatch)
    repo = Path(study.__file__).resolve().parents[3]
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()
    archive = tmp_path / 'archived-runtime'
    subprocess.run(['git', 'clone', '--local', '--shared', '--no-checkout', str(repo), str(archive)],
                   check=True, capture_output=True)
    subprocess.run(['git', 'checkout', '--detach', revision], cwd=archive, check=True, capture_output=True)
    runtime = RetainedRuntime(checkout=archive, revision=revision)
    assert runtime.verify('private_client_graph.research.coordinator', checkpoint) == replay
    subprocess.run(['git', '-c', 'user.name=Replay Fixture', '-c', 'user.email=replay@example.invalid',
                    '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-m', 'Wrong archive revision'],
                   cwd=archive, check=True, capture_output=True)
    with pytest.raises(JournalIntegrityError, match='checkout differs'):
        runtime.verify('private_client_graph.research.coordinator', checkpoint)
