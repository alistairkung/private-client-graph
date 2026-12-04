"""Provider-free contracts for the Parallel Discovery merge and worker pair."""
from hashlib import sha256
import json
from pathlib import Path
from threading import Barrier, Event
from typing import Any

import httpx
import pytest

from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, worker_prompt
from private_client_graph.models import ExtractionResult, GroundTruth
from private_client_graph.models.source import Source
from private_client_graph.research.agent_designs import PARALLEL_DISCOVERY, get_agent_design
from private_client_graph.research.artifacts import Bundle, write_json_once
from private_client_graph.research.inputs import ResearchInput
from private_client_graph.research.live_accounting import initialize_task, plan_digest
from private_client_graph.research.parallel_discovery import execute_parallel_discovery
from private_client_graph.research.parallel_discovery_replay import build_parallel_result, worker_request
from private_client_graph.research.plan import Pricing
from private_client_graph.research.provider import ModelResponse, ModelSettings, TokenUsage, invoke_deepseek
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.run_plan import ObservationSlot, RunPlan

_DEED = 'The {deed} creates the office.'
_NOTICE = 'Alex is designated to the office.'
_DELIVERY = 'The notice was delivered.'
_COMMON = 'The appointment is recorded.'
_FAMILY = 'Alex and Riley are related.'


def _template(index: int = 0) -> ResearchInput:
    return ResearchInput(
        sample_id=f'template_{index}', case_id=f'case_{index}', cohort='authored', source='legacy text',
        extraction=ExtractionResult(relationships=[]), truth=GroundTruth(entities=[], relationships=[]),
        sources=[
            Source(id='notice', title=f'Notice {index}', text=f'{_NOTICE} {_DELIVERY} {_COMMON}'),
            Source(id='deed', title='Deed', text=f'{_DEED} {_COMMON} {_FAMILY}'),
        ])


def _bundle(path: Path, *, invocation_cap: int = 70, task_cap: int = 0) -> Bundle:
    options: dict[str, Any] = dict(execution_mode='recorded')
    if task_cap:
        task = initialize_task(path.parent, 'Substituted Parallel Discovery test')
        options = dict(kind='live_experiment', execution_mode='live', task_id=task['task_id'],
                       task_ledger=Path(task['ledger']), task_call_cap=task_cap)
    ledger = options.pop('task_ledger', None)
    plan = RunPlan(inputs=[_template(i) for i in range(35)], input_mode='fresh', fresh_extractions=1,
                   invocation_cap=invocation_cap, max_calls=70,
                   agent_design=get_agent_design(PARALLEL_DISCOVERY).commit(),
                   benchmark_v4_sha256='a' * 64, **options)
    bundle = Bundle.create(path, plan, task_ledger=ledger)
    if task_cap:
        bundle.authorization_id = 'test'
        write_json_once(bundle.path / 'execution-binding.json', {})
        authority = f'{bundle.path.name}-test'
        approval = dict(authorization=authority, task_id=plan.task_id, invocation='test',
                        task_cap=task_cap, invocation_cap=invocation_cap,
                        bundle_path=str(bundle.path.resolve()), plan_digest=plan_digest(bundle))
        write_json_once(bundle.path / 'authorizations' / 'test.json', approval)
        write_json_once(bundle.task_ledger / 'authorizations' / f'{authority}.json', approval)
    return bundle


def _execute(bundle, provider, *, limit=None):
    return execute_parallel_discovery(bundle, provider=provider, origin=None,
                                      max_new_attempts=limit, should_stop=lambda: False, tracing=None)


def _candidate(source_id, quote, *, names=('Alex', 'Dale Trust'), kind='trustee_of'):
    return dict(source_name=names[0], target_name=names[1], relationship_type=kind,
                source_id=source_id, supporting_text=quote)


def _finding(*, source_id='notice', quote=_NOTICE, kind='condition'):
    return dict(source_name='Morgan', target_name='Dale Trust', relationship_type='trustee_of',
                kind=kind, quotations=[dict(source_id=source_id, supporting_text=quote)],
                explanation='The documents give no confirmation for this subject.')


def _response(*relationships, findings=()):
    return ModelResponse(payload={'relationships': list(relationships), 'findings': list(findings)},
                         usage=TokenUsage(input_tokens=100, cached_tokens=20, output_tokens=10),
                         returned_model='deepseek-flash-retained',
                         raw_response={'response_metadata': {'system_fingerprint': 'fingerprint'}})


def _finished(response: ModelResponse) -> dict:
    return dict(status='completed', provider_seconds=0.25, response=response.model_dump(mode='json'))


def _requests(bundle: Bundle, index: int) -> dict[str, dict]:
    plan = bundle.plan
    assert isinstance(plan, RunPlan)
    slot = plan.planned_slots[index]
    assert slot.worker_attempt_ids is not None
    return {identity: worker_request(role, plan.inputs[index], plan.settings).model_dump(mode='json')
            for role, identity in slot.worker_attempt_ids.items()}


def test_worker_transport_sends_only_identical_ordered_sources_with_distinct_prompts():
    template = _template()
    sent = []
    empty = _response().payload
    frozen_prompt_digests = {
        'graph_worker': '84d4bc09afc8e1debfe077524704596a527f2280ec753b759a6f8d1e32ca2ea2',
        'evidence_worker': 'e0a507d63908f079b38dd1fd7b4e29cbf188624249364c718fba004093f3e5c6',
    }

    def respond(request):
        body = json.loads(request.content)
        sent.append(body)
        tool = body['tools'][0]['function']['name']
        return httpx.Response(200, json={
            'id': 'worker', 'model': 'deepseek-flash', 'object': 'chat.completion', 'created': 0,
            'choices': [{'index': 0, 'finish_reason': 'tool_calls', 'message': {'role': 'assistant', 'content': '',
                'tool_calls': [{'id': 'output', 'type': 'function',
                                'function': {'name': tool, 'arguments': json.dumps(empty)}}]}}],
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        for role in WORKER_ROLES:
            request = worker_request(role, template, ModelSettings())
            assert 'worker_prompt_version' not in request.model_dump(mode='json')
            result = invoke_deepseek(request, api_key='test-only', http_client=client)
            assert result.payload == empty

    assert len(sent) == 2
    for body, role in zip(sent, WORKER_ROLES, strict=True):
        system, user = body['messages']
        assert system == {'role': 'system', 'content': worker_prompt(role)}
        assert sha256(system['content'].encode()).hexdigest() == frozen_prompt_digests[role]
        assert user['role'] == 'user'
        assert json.loads(user['content']) == [source.model_dump() for source in template.sources]
        assert body['model'] == 'deepseek-flash'
        assert body['thinking'] == {'type': 'disabled'}
        assert 'temperature' not in body
    assert sent[0]['messages'][1] == sent[1]['messages'][1]
    assert sent[0]['messages'][0] != sent[1]['messages'][0]


def test_merge_pools_exact_attributed_quotes_and_retains_both_valid_directions():
    template = _template()
    slot = ObservationSlot(sample_id='sample', case_id=template.case_id, configuration='noop',
                           repetition=0, observation_id='sample-noop',
                           worker_attempt_ids={role: role for role in WORKER_ROLES})
    spouse = dict(names=('Riley', 'Alex'), kind='spouse_of')
    parent = dict(names=('Alex', 'Riley'), kind='parent_of')
    graph = _response(_candidate('deed', _DEED), _candidate('deed', _COMMON),
                      _candidate('deed', _FAMILY, **spouse), _candidate('deed', _FAMILY, **parent))
    evidence = _response(
        _candidate('deed', _DEED), _candidate('notice', _NOTICE), _candidate('notice', _DELIVERY),
        _candidate('notice', _COMMON),
        _candidate('deed', _FAMILY, names=('Alex', 'Riley'), kind='spouse_of'),
        _candidate('deed', _FAMILY, names=('Riley', 'Alex'), kind='parent_of'),
        _candidate('notice', _NOTICE, names=('Jamie', 'Dale Trust'), kind='trustee_of'),
        findings=[_finding(), _finding(kind='contradiction')])
    receipts = {role: dict(attempt_id=role, **_finished(response))
                for role, response in zip(WORKER_ROLES, (graph, evidence), strict=True)}
    receipts['graph_worker']['parallel_pair_seconds'] = 0.3
    rates = Pricing(model='deepseek-flash', input_per_million=1, cached_input_per_million=0.1,
                    output_per_million=2, source_url='fixture', retrieved_at='fixture')
    result = build_parallel_result(template, slot, receipts, pricing=rates)
    audit = result.parallel_discovery
    assert result.status == 'completed'
    assert result.evaluation is None
    assert audit.pair_seconds == 0.3
    assert audit.duplicate_candidates == 2
    assert [conflict.model_dump() for conflict in audit.directed_conflicts] == [{
        'source_name': 'Alex', 'target_name': 'Riley', 'relationship_type': 'parent_of'}]
    assert [worker.receipt_sha256 for worker in audit.workers.values()] == [
        value_digest(receipt) for receipt in receipts.values()]
    assert audit.workers['evidence_worker'].incremental_cost == 0.000102
    assert audit.workers['evidence_worker'].system_fingerprint == 'fingerprint'
    assert audit.workers['evidence_worker'].provider_seconds == 0.25
    assert len(result.sourced_extraction.relationships) == 9
    assert len(result.graph.relationships) == 5
    names = {entity.id: entity.name for entity in result.graph.entities}
    edge = next(edge for edge in result.graph.relationships
                if edge.type == 'trustee_of' and names[edge.source] == 'Alex')
    proof = {(item.source_id, item.supporting_text) for item in result.state.evidence if item.id in edge.evidence_ids}
    assert proof == {('deed', _DEED), ('notice', _NOTICE), ('notice', _DELIVERY),
                     ('deed', _COMMON), ('notice', _COMMON)}
    assert 'Morgan' not in names.values()
    assert 'Jamie' in names.values()
    assert build_parallel_result(template, slot, dict(reversed(list(receipts.items()))), pricing=rates) == result


@pytest.mark.parametrize('first_role', WORKER_ROLES)
def test_one_pair_in_flight_and_both_attempts_reserved_before_either_call(tmp_path, monkeypatch, first_role):
    bundle = _bundle(tmp_path / 'run')
    barriers = {index: Barrier(2, timeout=5) for index in range(2)}
    first_sealed = {index: Event() for index in range(2)}
    reservations = []
    finished_roles = []
    original_complete = bundle.complete

    def complete(identity, observation):
        index = int(identity.split('_')[1])
        role = identity.split('-')[-1]
        original_complete(identity, observation)
        finished_roles.append((index, role))
        if role == first_role:
            first_sealed[index].set()

    def provider(request):
        index = int(request.sources[0].title.split()[-1])
        reservations.append((index, {row['attempt_id'] for row in bundle.attempts()}))
        barriers[index].wait()
        if request.stage != first_role and not first_sealed[index].wait(5):
            raise TimeoutError('first worker was not sealed')
        return _response()

    monkeypatch.setattr(bundle, 'complete', complete)
    session = _execute(bundle, provider, limit=5)

    first = set(_requests(bundle, 0))
    second = set(_requests(bundle, 1))
    assert sorted(reservations, key=lambda row: row[0]) == [(0, first)] * 2 + [(1, first | second)] * 2
    second_role = next(role for role in WORKER_ROLES if role != first_role)
    assert finished_roles == [(0, first_role), (0, second_role), (1, first_role), (1, second_role)]
    assert session['new_attempts'] == 4 and 'checkpoint' in session['stop_reason'].lower()
    assert [row['status'] for row in bundle.results()] == ['completed', 'completed']
    for row in bundle.results():
        assert row['graph']['relationships'] == []
        audit = row['parallel_discovery']
        assert audit['pair_seconds'] >= max(worker['provider_seconds'] for worker in audit['workers'].values())


@pytest.mark.parametrize(('failure', 'status', 'error_type'), [
    ('timeout', 'provider_error', 'TimeoutError'),
    ('parse', 'parse_error', 'TestParseError'),
    ('finding', 'parse_error', 'InvalidFindingCitation'),
    ('candidate', 'graph_error', 'ValueError'),
])
def test_worker_or_construction_failure_leaves_no_partial_graph_and_next_condition_runs(
        tmp_path, failure, status, error_type):
    bundle = _bundle(tmp_path / 'run')

    def provider(request):
        if request.stage != 'evidence_worker' or request.sources[0].title != 'Notice 0':
            return _response(_candidate('deed', _DEED))
        if failure == 'timeout':
            raise TimeoutError('transport details must not be retained')
        if failure == 'parse':
            return ModelResponse(error_type='TestParseError', raw_response={'content': 'unparsed'})
        if failure == 'finding':
            # The passage occurs verbatim only in the other Source.
            return _response(findings=[_finding(source_id='deed')])
        return _response(_candidate('deed', _NOTICE))

    _execute(bundle, provider, limit=4)
    failed, successful = map(ResearchResult.model_validate, bundle.results())
    assert (failed.status, failed.error_type, failed.graph, failed.state) == (status, error_type, None, None)
    audit = failed.parallel_discovery
    receipts = {attempt['attempt_id']: attempt for attempt in bundle.attempts()}
    assert all(worker.receipt_sha256 == value_digest(receipts[worker.attempt_id])
               for worker in audit.workers.values())
    assert audit.pair_seconds is not None
    assert 'transport details' not in json.dumps(bundle.attempts())
    assert successful.graph is not None
    if failure == 'candidate':
        assert 'does not occur verbatim' in audit.graph_error_detail
        assert len(failed.sourced_extraction.relationships) == 2
    else:
        assert failed.sourced_extraction is None
    if failure == 'finding':
        assert 'attributed Source' in audit.workers['evidence_worker'].error_detail


def test_resume_replays_sealed_pair_and_keeps_uncertain_or_unreserved_siblings_unavailable(tmp_path):
    bundle = _bundle(tmp_path / 'run')
    attempts = _requests(bundle, 0)
    assert bundle.reserve_pair(attempts)
    graph, evidence = attempts
    bundle.complete(evidence, _finished(_response()))
    bundle.complete(graph, _finished(_response()) | {'parallel_pair_seconds': 0.3})

    partial_attempt, request = next(iter(_requests(bundle, 1).items()))
    bundle.reserve(partial_attempt, request)  # A crash before publishing the second reservation.

    def forbidden(_):
        pytest.fail('retained or uncertain attempts must never be reissued')

    resumed = Bundle.open(bundle.path)
    first_session = _execute(resumed, forbidden, limit=0)
    assert first_session['new_attempts'] == 0
    sealed, uncertain = map(ResearchResult.model_validate, resumed.results())
    assert sealed.status == 'completed' and sealed.parallel_discovery.pair_seconds == 0.3
    assert uncertain.status == 'uncertain' and uncertain.graph is None
    assert uncertain.parallel_discovery.workers['graph_worker'].status == 'uncertain'
    assert uncertain.parallel_discovery.workers['evidence_worker'].status == 'not_attempted'
    assert uncertain.parallel_discovery.pair_seconds is None

    second_session = _execute(resumed, lambda _: _response(), limit=2)
    assert second_session['new_attempts'] == 2
    assert len(resumed.results()) == 3


@pytest.mark.parametrize(('invocation_cap', 'task_cap', 'reason'), [
    (3, 70, 'invocation allowance'),
    (70, 3, 'Shared task allowance'),
])
def test_live_pair_reservation_preflights_both_caps_without_stranding_a_slot(
        tmp_path, invocation_cap, task_cap, reason):
    bundle = _bundle(tmp_path / 'run', invocation_cap=invocation_cap, task_cap=task_cap)
    session = _execute(bundle, lambda _: _response())
    assert reason in session['stop_reason']
    assert session['new_attempts'] == bundle.attempt_count == bundle.task_attempt_count == 2
    assert set(row['attempt_id'] for row in bundle.attempts()) == set(_requests(bundle, 0))
    assert len(bundle.results()) == 1


def test_live_recovery_keeps_a_shared_only_reservation_uncertain(tmp_path, monkeypatch):
    from private_client_graph.research import live_accounting

    bundle = _bundle(tmp_path / 'run', task_cap=70)
    slot_requests = _requests(bundle, 0)
    graph_attempt, evidence_attempt = slot_requests
    original_write = live_accounting.write_json_once

    def interrupt_after_first_shared_write(path, record):
        if path.parent.name == 'reservations' and record['attempt_id'] == evidence_attempt:
            raise OSError('interrupted task ledger write')
        original_write(path, record)

    with monkeypatch.context() as patch:
        patch.setattr(live_accounting, 'write_json_once', interrupt_after_first_shared_write)
        with pytest.raises(OSError, match='interrupted task ledger write'):
            bundle.reserve_pair(slot_requests)

    assert bundle.task_attempt_count == 1 and bundle.attempt_count == 0
    session = _execute(bundle, lambda _: pytest.fail('uncertain pair must not dispatch'), limit=0)

    assert session['attempts_total'] == 1 and session['new_attempts'] == 0
    assert bundle.attempt(graph_attempt)['status'] == 'uncertain'
    assert bundle.attempt(evidence_attempt) is None
    result, = bundle.results()
    assert result['status'] == 'uncertain'
    assert result['graph'] is None
