"""Test retained Hybrid children through the recorded execution seam."""
import json
import os
import socket
from dataclasses import replace

import pytest

from private_client_graph.canonical_state import reconstruct_graph
from private_client_graph.extraction.evidence_completeness import build_completeness_packet
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput
from private_client_graph.extraction.reflector import build_reflection_packet
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult, SourcedRelationshipCandidate
from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.completeness import completeness_request, selection_after_planning
from private_client_graph.research.hybrid_children import HybridCompleteness, HybridPruning
from private_client_graph.research.hybrid_origin import DomainValue, HybridCondition, HybridOrigin
from private_client_graph.research.provider import ModelRequest, ModelResponse, TokenUsage, request_messages
from private_client_graph.research.reflection_replay import reflection_request
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.retained_graph import ModelCall, Terminate, ToolCall, execute_graph, freeze_graph_plan
from private_client_graph.workbench import hybrid_execution, worker
from private_client_graph.workbench.execution_contracts import Command, LiveApproval
from private_client_graph.workbench.planning import live_budget, open_executable
from private_client_graph.workbench.supervisor import start


QUOTE = 'Ada accepted the appointment on 4 May.'
PLAN = {'searches': [{'flag_id': 'r001', 'status': 'search', 'missing_fact': 'Whether Ada accepted',
                     'hints': [{'id': 'h1', 'kind': 'phrase', 'text': 'accepted the appointment'}]}]}
SELECTION = {'additions': [{'relationship_id': 'r001', 'source_id': 's2', 'quotation': QUOTE,
                            'explanation': 'Acceptance confirms the appointment.'}]}


@pytest.fixture
def parent():
    sources = [Source(id='s1', title='Record', text='Ada was appointed trustee of Fir Trust.'),
               Source(id='s2', title='Confirmation', text=QUOTE)]
    candidates = SourcedExtractionResult(relationships=[SourcedRelationshipCandidate(
        source_name='Ada', relationship_type='trustee_of', target_name='Fir Trust', source_id='s1',
        supporting_text=sources[0].text)])
    workers = WorkerOutput(relationships=candidates.relationships, findings=[])
    condition = HybridCondition(id='A1', parent_run_id='a' * 32, case_id='fir',
        sources=tuple(DomainValue.freeze(source) for source in sources),
        state=DomainValue.freeze(build_canonical_state(candidates.relationships, sources=sources)),
        candidates=DomainValue.freeze(candidates), parent_status='completed', parent_stage=None, parent_error=None,
        parent_result_digest='result', parent_receipt_digest='receipt',
        workers=tuple((role, DomainValue.freeze(workers), role) for role in WORKER_ROLES))
    return HybridOrigin('a' * 32, 'parent-manifest', (condition,))


def _bundle(tmp_path, parent, capability):
    return Bundle.create(tmp_path / 'child', freeze_graph_plan(parent, capability))


def _fixtures(payloads):
    return {f'A1-{stage}': ModelResponse(payload=payload) for stage, payload in payloads.items()}


def _requests(bundle):
    return [ModelRequest.model_validate(row['request']) for row in bundle.attempts()]


def _recorded_provider(calls, payloads):
    def provide(request):
        calls.append(request)
        return ModelResponse(payload=payloads[request.stage])
    return provide


@pytest.fixture
def live_hybrid(tmp_path, parent, monkeypatch):
    from private_client_graph.research.live_accounting import initialize_task

    row = parent.conditions[0]
    parent = replace(parent, conditions=tuple(replace(row, id=identity, workers=())
        for identity in ('A0', 'B0', 'C0', 'D0', 'A1')) + (replace(row, id='A2', state=None,
            candidates=None, parent_status='unavailable', parent_error='ParentFailure', workers=()),))
    monkeypatch.setattr(hybrid_execution, 'load_origin', lambda *_: parent)
    monkeypatch.setenv('PCG_RESEARCH_LIVE_ENABLED', '1')
    initialize_task(tmp_path, 'Hybrid test')
    def deny_network(*_):
        pytest.fail('Hybrid acceptance fixtures must run without network access')
    monkeypatch.setattr(socket.socket, 'connect', deny_network)
    monkeypatch.setattr(socket.socket, 'connect_ex', deny_network)
    parent_path = tmp_path / 'parents' / parent.run_id
    inventory = hybrid_execution.prepare(parent_path, HybridCompleteness.name)
    monkeypatch.setattr(worker, '_evaluate_evidence', lambda *_: pytest.fail('Evidence judgement called'))
    monkeypatch.setattr(worker, '_finish', lambda root, bundle, state, message, invocation:
                        worker.event(bundle, state, message, invocation))
    monkeypatch.setattr('private_client_graph.workbench.supervisor._launch_worker', lambda *_: None)
    return inventory


def _start_hybrid(root, plan, phase, *, task_cap, continuation=False, invocation=None, **authorization):
    invocation = invocation or phase
    budget = live_budget(root)
    approval = LiveApproval(request_id=invocation, plan_digest=plan.digest, approved=True, task_id=plan.task_id,
        task_cap=task_cap, expected_task_cap=budget.cap, expected_task_usage=budget.used,
        continuation=continuation, hybrid_phase=phase, **authorization)
    start(root, plan.id, Command(request_id=invocation, plan_digest=plan.digest),
          continuation=continuation, approval=approval, origin='http://localhost')
    return invocation


def test_workbench_canary_stops_before_remainder_and_replays(tmp_path, live_hybrid, monkeypatch):
    plan = hybrid_execution.freeze(tmp_path, live_hybrid, evaluation_mode='exact_only', proposal_digest='a' * 64,
                                  canary_task_cap=8, remainder_task_cap=12)
    calls = []
    provider = _recorded_provider(calls, {'completeness_search': {'searches': []}})
    monkeypatch.setattr('private_client_graph.research.provider.invoke_deepseek', lambda request, **_: provider(request))
    with pytest.raises(ValueError, match='approval'):
        start(tmp_path, plan.id, Command(request_id='unapproved', plan_digest=plan.digest))
    with pytest.raises(ValueError, match='canary'):
        _start_hybrid(tmp_path, plan, 'remainder', task_cap=12)
    _start_hybrid(tmp_path, plan, 'canary', task_cap=8)
    worker.run(tmp_path, plan.id, 'canary', os.getppid())
    assert live_budget(tmp_path).cap == 8
    assert len(calls) == live_budget(tmp_path).used == 4
    bundle, _ = open_executable(tmp_path, plan.id)
    assert [row.sample_id for row in hybrid_execution.replay(bundle).results] == ['A0', 'B0', 'C0', 'D0']
    worker.run(tmp_path, plan.id, 'canary', os.getppid())
    assert len(calls) == 4
    _start_hybrid(tmp_path, plan, 'remainder', task_cap=12, continuation=True)
    worker.run(tmp_path, plan.id, 'remainder', os.getppid())
    assert len(calls) == live_budget(tmp_path).used == 5
    result = hybrid_execution.replay(bundle)
    assert [row.sample_id for row in result.results] == ['A0', 'B0', 'C0', 'D0', 'A1', 'A2']
    assert result.results[-1].error_type == 'ParentFailure'


def test_new_hybrid_proposal_authorizes_both_graph_phases_and_semantic_budget(
        tmp_path, parent, live_hybrid, monkeypatch):
    from types import SimpleNamespace
    from private_client_graph.research.benchmark_v4 import load_roster
    from private_client_graph.research.live_accounting import read_run_authorization

    roster = load_roster()
    parent = replace(parent, conditions=tuple(
        replace(parent.conditions[0], id=row.id, workers=()) for row in roster.inputs))
    monkeypatch.setattr(hybrid_execution, 'load_origin', lambda *_: parent)
    monkeypatch.setattr(hybrid_execution, 'load_private_workload', lambda: SimpleNamespace(roster=roster))
    inventory = hybrid_execution.prepare(tmp_path / 'parents' / parent.run_id, HybridCompleteness.name)
    plan = hybrid_execution.freeze(tmp_path, inventory, proposal_digest='a' * 64, canary_task_cap=8,
                                  remainder_task_cap=70, judge_attempt_limit=2)
    assert plan.preview.matrix_call_maximum == 70
    assert plan.preview.evidence_call_maximum == 2
    assert plan.preview.judge_maximum_usd == '2.78936064'
    invocation = _start_hybrid(tmp_path, plan, None, task_cap=72, invocation='combined')
    bundle, _ = open_executable(tmp_path, plan.id)
    bundle.authorization_id = invocation
    calls = []
    provider = _recorded_provider(calls, {'completeness_search': PLAN, 'completeness_selection': SELECTION})
    assert hybrid_execution.execute(bundle, provider, lambda: False) == 'matrix_complete'
    result = hybrid_execution.replay(bundle)
    assert len(result.results) == len(roster.inputs) == 35
    assert live_budget(tmp_path).used == 70
    grant = read_run_authorization(bundle, invocation)
    assert grant['graph_attempt_cap'] == 70 and grant['judge_attempt_cap'] == 2


def test_live_completeness_replays_planning_before_selection(tmp_path, live_hybrid):
    plan = hybrid_execution.freeze(tmp_path, live_hybrid, evaluation_mode='exact_only', proposal_digest='a' * 64,
                                  canary_task_cap=8, remainder_task_cap=12)
    invocation = _start_hybrid(tmp_path, plan, 'canary', task_cap=8)
    bundle, _ = open_executable(tmp_path, plan.id)
    bundle.authorization_id = invocation
    calls = []
    provider = _recorded_provider(calls, {'completeness_search': PLAN, 'completeness_selection': SELECTION})
    assert 'Stopped' in hybrid_execution.execute(bundle, provider, lambda: len(calls) == 1)
    assert bundle.attempt_count == 1 and not bundle.results()
    assert 'Canary sealed' in hybrid_execution.execute(bundle, provider, lambda: False)
    assert len(calls) == bundle.attempt_count == 8
    for result in hybrid_execution.replay(bundle).results:
        assert result.completeness.published_indices == [0]
    selection = bundle.attempt('A0-completeness_selection')
    assert set(selection['commitment']['predecessors']) == {'completeness_search', 'source_search'}
    assert calls[1].stage == 'completeness_selection'


def test_started_planning_pauses_live_run_and_never_reissues(tmp_path, live_hybrid):
    plan = hybrid_execution.freeze(tmp_path, live_hybrid, evaluation_mode='exact_only', proposal_digest='a' * 64,
                                  canary_task_cap=8, remainder_task_cap=12)
    bundle, _ = open_executable(tmp_path, plan.id)
    bundle.authorization_id = _start_hybrid(tmp_path, plan, 'canary', task_cap=8)

    def interrupted(request):
        assert request.stage == 'completeness_search'
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        hybrid_execution.execute(bundle, interrupted, lambda: False)
    assert live_budget(tmp_path).used == 1
    assert bundle.attempt('A0-completeness_search')['status'] == 'uncertain'
    assert 'uncertain' in hybrid_execution.execute(bundle, lambda _: pytest.fail('Dispatch repeated'), lambda: False)
    assert not list(bundle.path.glob('tools/*.json'))
    with pytest.raises(ValueError, match='uncertain'):
        _start_hybrid(tmp_path, plan, 'canary', task_cap=8, continuation=True, invocation='resume')


def test_live_hybrid_rejects_modified_dollar_grant_then_stops_at_task_cap(tmp_path, live_hybrid):
    plan = hybrid_execution.freeze(tmp_path, live_hybrid, evaluation_mode='exact_only', proposal_digest='a' * 64,
                                  canary_task_cap=1, remainder_task_cap=12)
    bundle, _ = open_executable(tmp_path, plan.id)
    bundle.authorization_id = _start_hybrid(tmp_path, plan, 'canary', task_cap=1)
    local = bundle.path / 'authorizations/canary.json'
    shared = bundle.task_ledger / 'authorizations' / f'{plan.id}-canary.json'
    original = local.read_text()
    altered = {**json.loads(original), 'hybrid_usd_ceiling': '0'}
    for path in (local, shared):
        path.write_text(json.dumps(altered))
    with pytest.raises(ValueError, match='dollar ceiling'):
        hybrid_execution.execute(bundle, lambda _: pytest.fail('Dispatch reached'), lambda: False)
    assert live_budget(tmp_path).used == 0
    for path in (local, shared):
        path.write_text(original)
    calls = []
    provider = _recorded_provider(calls, {'completeness_search': {'searches': []}})
    assert 'Shared task allowance exhausted' in hybrid_execution.execute(bundle, provider, lambda: False)
    assert len(calls) == live_budget(tmp_path).used == 1


def test_live_hybrid_reserves_from_provider_context_and_stops_on_overreported_usage(tmp_path, live_hybrid):
    plan = hybrid_execution.freeze(tmp_path, live_hybrid, evaluation_mode='exact_only', proposal_digest='a' * 64,
                                  canary_task_cap=8, remainder_task_cap=12)
    bundle, _ = open_executable(tmp_path, plan.id)
    bundle.authorization_id = _start_hybrid(tmp_path, plan, 'canary', task_cap=8)
    grant = json.loads((bundle.path / 'authorizations/canary.json').read_bytes())
    assert grant['hybrid_usd_ceiling'] == '2.5608192'

    def overreported(request):
        assert request.stage == 'completeness_search'
        return ModelResponse(payload={'searches': []}, usage=TokenUsage(input_tokens=1048576, output_tokens=1))

    with pytest.raises(ValueError, match='Reported provider usage'):
        hybrid_execution.execute(bundle, overreported, lambda: False)
    assert live_budget(tmp_path).used == 1
    assert not bundle.results()


def test_failed_pruning_canary_requires_the_bound_research_remainder(tmp_path, parent, live_hybrid, monkeypatch):
    from private_client_graph.research.artifacts import checksum, write_json_once
    from private_client_graph.research.digests import value_digest
    from private_client_graph.research.retained_graph import canary_digest
    from private_client_graph.workbench import hybrid_continuation
    from private_client_graph.workbench.planning import execution_code_digest

    row = parent.conditions[0]
    origin = replace(parent, conditions=tuple(replace(row, id=identity)
        for identity in ('A0', 'B0', 'C0', 'D0', 'A1')))
    monkeypatch.setattr(hybrid_execution, 'load_origin', lambda *_: origin)
    inventory = hybrid_execution.prepare(tmp_path / origin.run_id, HybridPruning.name)
    plan = hybrid_execution.freeze(tmp_path, inventory, evaluation_mode='exact_only', proposal_digest='a' * 64,
                                  canary_task_cap=4, remainder_task_cap=5)
    bundle, _ = open_executable(tmp_path, plan.id)
    calls = []

    def provider(request, **_):
        calls.append(request)
        return ModelResponse(payload={'decisions': 'invalid'} if len(calls) == 3 else {'decisions': []})

    monkeypatch.setattr('private_client_graph.research.provider.invoke_deepseek', provider)
    _start_hybrid(tmp_path, plan, 'canary', task_cap=4)
    worker.run(tmp_path, plan.id, 'canary', os.getppid())
    sealed = hybrid_execution.replay(bundle).results
    assert len(calls) == 4 and sealed[2].sample_id == 'C0' and sealed[2].state is None
    with pytest.raises(ValueError, match='newly unavailable'):
        _start_hybrid(tmp_path, plan, 'remainder', task_cap=5, continuation=True)

    draft = tmp_path / 'hybrid-remainder-approval-draft.json'
    write_json_once(draft, {'proposal_sha256': 'a' * 64, 'frozen_graph_executable_revision': inventory.revision,
        'research_only_override': {'purpose': 'research characterization', 'pruning_canary_verdict': 'failed',
                                   'completeness_canary_verdict': 'operationally safe'},
        'runs': [{'run': {'id': plan.id, 'plan_digest': plan.digest, 'arm': 2, 'parent': origin.run_id,
                          'treatment': inventory.reference.capability}, 'sealed_canary_digest': canary_digest(bundle),
                  'requested_authority': {'maximum_attempts': 1, 'maximum_usd': '0.3219456',
                                          'frozen_shared_task_cap': 5}, 'newly_unavailable_in_canary': ['C0']}]})
    draft_digest = checksum(draft.read_bytes())
    monkeypatch.setattr(hybrid_continuation, 'APPROVED_DRAFT_SHA256', draft_digest)
    monkeypatch.setattr(hybrid_continuation, '_checked_revision', lambda _: inventory.revision)
    with pytest.raises(ValueError, match='reviewed Hybrid release'):
        hybrid_continuation.remainder_binding(bundle)
    write_json_once(tmp_path / 'hybrid-remainder-release.json', {'draft_sha256': draft_digest,
        'workbench_code_sha256': execution_code_digest(), 'revision': inventory.revision,
        'architecture_review_passed': True, 'standards_review_passed': True, 'required_check_id': 1})
    with monkeypatch.context() as changed:
        changed.setattr(hybrid_continuation, '_checked_revision', lambda _: 'c' * 40)
        with pytest.raises(ValueError, match='independently reviewed release'):
            hybrid_continuation.remainder_binding(bundle)
    binding = hybrid_continuation.remainder_binding(bundle)
    with pytest.raises(ValueError, match='binding'):
        _start_hybrid(tmp_path, plan, 'remainder', task_cap=5, continuation=True,
                      hybrid_remainder_binding_sha256='b' * 64)
    _start_hybrid(tmp_path, plan, 'remainder', task_cap=5, continuation=True,
                  hybrid_remainder_binding_sha256=value_digest(binding))
    local = bundle.path / 'authorizations/remainder.json'
    shared = bundle.task_ledger / 'authorizations' / f'{plan.id}-remainder.json'
    original = local.read_bytes()
    altered = json.loads(original)
    del altered['hybrid_remainder_binding']
    for path in (local, shared):
        path.write_text(json.dumps(altered))
    bundle.authorization_id = 'remainder'
    with pytest.raises(ValueError, match='durable approval'):
        hybrid_execution.execute(bundle, lambda _: pytest.fail('Dispatch reached'), lambda: False)
    for path in (local, shared):
        path.write_bytes(original)
    worker.run(tmp_path, plan.id, 'remainder', os.getppid())
    outcome = hybrid_execution.replay(bundle)
    assert len(calls) == live_budget(tmp_path).used == 5
    assert outcome.stop_reason == 'matrix_complete' and outcome.results[:4] == sealed


def test_pruning_uses_actual_hybrid_graph_and_retained_worker_outputs(tmp_path, parent):
    capability = HybridPruning()
    bundle = _bundle(tmp_path, parent, capability)
    removal = {'relationship_id': 'r001', 'status': 'remove', 'rationale': 'Fixture removal',
               'citations': [{'source_id': 's2', 'quotation': QUOTE}],
               'edge': {'source_name': 'Ada', 'relationship_type': 'trustee_of', 'target_name': 'Fir Trust'}}
    result, = execute_graph(bundle, parent, capability,
        recorded=_fixtures({'reflection': {'decisions': [removal]}})).results
    state = parent.conditions[0].state.read()
    workers = {role: value.read() for role, value, _ in parent.conditions[0].workers}
    expected = reflection_request(build_reflection_packet(state, workers), bundle.plan.settings, version=2)
    recorded, = _requests(bundle)
    assert recorded == expected
    assert request_messages(recorded) == request_messages(expected)
    assert result.state.relationships == []
    assert result.reflection.decisions[0].citation_origin == 'source_only'
    assert execute_graph(Bundle.open(bundle.path), parent, capability).results == (result,)


@pytest.mark.parametrize('interrupt_before', [0, 1, 2, 3, 4])
def test_completeness_continues_at_each_operation_boundary(tmp_path, parent, interrupt_before):
    parent = replace(parent, conditions=(replace(parent.conditions[0], workers=()),))
    capability = HybridCompleteness()
    bundle = _bundle(tmp_path, parent, capability)
    checkpoints = []
    fixtures = _fixtures({'completeness_search': PLAN, 'completeness_selection': SELECTION})

    def stop():
        checkpoints.append(True)
        return len(checkpoints) > interrupt_before

    execute_graph(bundle, parent, capability, recorded=fixtures, should_stop=stop)
    result, = execute_graph(Bundle.open(bundle.path), parent, capability, recorded=fixtures).results
    packet = build_completeness_packet(parent.conditions[0].state.read(), [])
    expected = [completeness_request(packet, bundle.plan.settings, 'search'),
                selection_after_planning(packet, bundle.plan.settings, ModelResponse(payload=PLAN), version=3)]
    assert _requests(bundle) == expected
    assert [evidence.supporting_text for evidence in result.state.evidence] == [
        'Ada was appointed trustee of Fir Trust.', QUOTE,
    ]
    assert result.completeness.published_indices == [0]
    receipt = bundle.attempt('A1-completeness_selection')
    assert set(receipt['commitment']['predecessors']) == {'completeness_search', 'source_search'}
    assert execute_graph(Bundle.open(bundle.path), parent, capability).results == (result,)


def test_no_passages_leave_selection_unreserved(tmp_path, parent):
    capability = HybridCompleteness()
    bundle = _bundle(tmp_path, parent, capability)
    query = {'searches': [{**PLAN['searches'][0], 'hints': [{'id': 'h1', 'kind': 'phrase', 'text': 'no such phrase'}]}]}
    result, = execute_graph(bundle, parent, capability,
        recorded=_fixtures({'completeness_search': query})).results
    assert bundle.attempt_count == 1
    assert result.retained_graph.unused_model_steps == ('completeness_selection',)
    assert result.state == parent.conditions[0].state.read()
    assert result.completeness.status == 'completed'
    assert execute_graph(bundle, parent, capability).results == (result,)


def test_reservation_without_receipt_remains_uncertain(tmp_path, parent):
    capability = HybridPruning()
    bundle = _bundle(tmp_path, parent, capability)

    with pytest.raises(KeyboardInterrupt):
        execute_graph(bundle, parent, capability, recorded={'A1-reflection': None})

    result, = execute_graph(bundle, parent, capability, recorded={}).results
    assert bundle.attempt_count == 1
    assert result.status == 'uncertain'
    assert result.state is None


@pytest.mark.parametrize('tamper', ['search', 'predecessors', 'publication'])
def test_substituted_records_fail_replay(tmp_path, parent, tamper):
    capability = HybridCompleteness()
    bundle = _bundle(tmp_path, parent, capability)
    execute_graph(bundle, parent, capability,
                  recorded=_fixtures({'completeness_search': PLAN, 'completeness_selection': SELECTION}))
    if tamper == 'search':
        path = bundle.path / 'tools/A1-source_search.json'
        record = json.loads(path.read_text())
        record['output']['records'] = []
    elif tamper == 'predecessors':
        path = bundle.path / 'attempts/A1-completeness_selection.finished.json'
        record = json.loads(path.read_text())
        record['commitment']['predecessors']['source_search'] = 'substituted'
    else:
        path = bundle.path / 'results/A1.json'
        record = json.loads(path.read_text())
        record['retained_graph']['terminal_digest'] = 'substituted'
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match='differs'):
        execute_graph(bundle, parent, capability)


def test_rejects_undeclared_operation_and_substituted_parent(tmp_path, parent):
    class Unauthorized(HybridPruning):
        def next_action(self, condition, outcomes, settings):
            return ModelCall('unapproved')

    capability = Unauthorized()
    bundle = _bundle(tmp_path, parent, capability)
    with pytest.raises(ValueError, match='outside the frozen'):
        execute_graph(bundle, parent, capability, recorded={})
    assert bundle.attempt_count == 0
    mutated = parent.conditions[0].state.read()
    mutated.sources[0].title = 'Substituted'
    assert parent.conditions[0].state.read().sources[0].title == 'Record'
    changed = replace(parent, conditions=(replace(parent.conditions[0], state=DomainValue.freeze(mutated)),))
    with pytest.raises(ValueError, match='differ from the frozen'):
        execute_graph(bundle, changed, capability)


@pytest.mark.parametrize('capability', [HybridPruning(), HybridCompleteness()])
def test_inherited_unavailable_and_published_empty_are_distinct(tmp_path, parent, capability):
    condition = parent.conditions[0]
    empty = build_canonical_state([], sources=[source.read() for source in condition.sources])
    parent = replace(parent, conditions=(
        replace(condition, id='unavailable', state=None, candidates=None, parent_status='unavailable',
                parent_error='ParentFailure'),
        replace(condition, id='empty', state=DomainValue.freeze(empty),
                candidates=DomainValue.freeze(SourcedExtractionResult(relationships=[]))),
    ))
    bundle = _bundle(tmp_path, parent, capability)
    unavailable, published = execute_graph(bundle, parent, capability, recorded={}).results
    assert bundle.attempt_count == bundle.plan.max_calls == 0
    assert unavailable.error_type == 'ParentFailure' and unavailable.state is None
    assert published.status == 'completed' and published.state == empty
    assert execute_graph(bundle, parent, capability).results == (unavailable, published)


def test_selection_rejects_unsupported_evidence_and_preserves_parent(tmp_path, parent):
    capability = HybridCompleteness()
    bundle = _bundle(tmp_path, parent, capability)
    invalid = {'additions': [{**SELECTION['additions'][0], 'quotation': 'An invented quotation.'}]}
    result, = execute_graph(bundle, parent, capability,
        recorded=_fixtures({'completeness_search': PLAN, 'completeness_selection': invalid})).results
    assert result.state == parent.conditions[0].state.read()
    assert result.completeness.status == 'fallback'
    assert result.completeness.rejections[0].reason == 'non_verbatim'


def test_termination_cannot_publish_a_different_graph(tmp_path, parent):
    class Unauthorized(HybridPruning):
        def next_action(self, condition, outcomes, settings):
            state = build_canonical_state([], sources=[source.read() for source in condition.sources])
            return Terminate(ResearchResult(sample_id=condition.id, case_id=condition.case_id,
                cohort='fresh', state=state, graph=reconstruct_graph(state)))

    capability = Unauthorized()
    bundle = _bundle(tmp_path, parent, capability)
    with pytest.raises(ValueError, match='trusted publication contract|Termination cannot publish'):
        execute_graph(bundle, parent, capability, recorded={})
    assert bundle.results() == []


def test_started_only_record_cannot_supply_conditional_predecessor(tmp_path, parent):
    capability = HybridCompleteness()
    bundle = _bundle(tmp_path, parent, capability)

    with pytest.raises(KeyboardInterrupt):
        execute_graph(bundle, parent, capability, recorded={'A1-completeness_search': None})
    path = bundle.path / 'attempts/A1-completeness_search.started.json'
    fabricated = json.loads(path.read_text())
    fabricated.update(status='completed', response=ModelResponse(payload=PLAN).model_dump(mode='json'))
    path.write_text(json.dumps(fabricated))

    with pytest.raises(ValueError, match='reservation'):
        execute_graph(bundle, parent, capability,
            recorded=_fixtures({'completeness_selection': SELECTION}))
    assert bundle.attempt_count == 1
    assert bundle.results() == []


def test_recorded_runner_rejects_transport_callback_before_reservation(tmp_path, parent):
    capability = HybridPruning()
    bundle = _bundle(tmp_path, parent, capability)
    calls = []
    with pytest.raises(TypeError, match='provider'):
        execute_graph(bundle, parent, capability,
                      provider=_recorded_provider(calls, {'reflection': {'decisions': []}}))
    assert calls == []
    assert bundle.attempt_count == 0


def test_conditional_request_and_audit_use_trusted_derivation(tmp_path, parent):
    class AlternateRequest(HybridCompleteness):
        def request(self, step, condition, predecessors, settings):
            request = super().request(step, condition, predecessors, settings)
            if request.stage == 'completeness_selection':
                return request.model_copy(update={'completeness_selection':
                    request.completeness_selection.model_copy(update={'queries': []})})
            return request

    bundle = _bundle(tmp_path, parent, HybridCompleteness())
    result, = execute_graph(bundle, parent, AlternateRequest(),
        recorded=_fixtures({'completeness_search': PLAN, 'completeness_selection': SELECTION})).results
    receipt = bundle.attempt('A1-completeness_selection')
    assert receipt['request']['completeness_selection']['queries']
    assert receipt['commitment']['request_digest'] == result.completeness.selection_request_sha256


def test_pruning_cannot_publish_an_added_relationship_with_no_changes(tmp_path, parent):
    class AlternatePublication(HybridPruning):
        def publish(self, condition, action):
            result = super().publish(condition, action)
            result.sourced_extraction.relationships.append(SourcedRelationshipCandidate(
                source_name='Fixture Person', relationship_type='beneficiary_of', target_name='Fir Trust',
                source_id='s2', supporting_text=QUOTE))
            result.state = build_canonical_state(result.sourced_extraction.relationships, sources=result.state.sources)
            result.graph = reconstruct_graph(result.state)
            return result

    bundle = _bundle(tmp_path, parent, HybridPruning())
    result, = execute_graph(bundle, parent, AlternatePublication(),
                            recorded=_fixtures({'reflection': {'decisions': []}})).results
    assert result.reflection.decisions == []
    assert result.state == parent.conditions[0].state.read()


def test_completeness_uses_explicit_versioned_retrieval_binding(tmp_path, parent):
    from private_client_graph.extraction.evidence_recovery import RecoverySearchPlan
    from private_client_graph.extraction.recovery_search import scan_recovery_sources
    from private_client_graph.research.retrieval import RecordedRetrieval

    intent = RecoverySearchPlan.model_validate(PLAN['searches'][0])
    sources = [value.read() for value in parent.conditions[0].sources]
    literal_result = scan_recovery_sources(intent, sources)
    alternate = literal_result.model_copy(update={'passages': [], 'hints_with_passages': []})
    retrieval = RecordedRetrieval.freeze('fixture-retrieval-v1', [(intent, sources, alternate)])
    substitution = RecordedRetrieval.freeze(retrieval.version, [(intent, sources, literal_result)])
    capability = HybridCompleteness()
    plan = freeze_graph_plan(parent, capability, retrieval=retrieval)
    bundle = Bundle.create(tmp_path / 'recorded', plan)
    fixtures = _fixtures({'completeness_search': PLAN})
    checkpoints = iter((False, True))
    assert not execute_graph(bundle, parent, capability, retrieval=retrieval, recorded=fixtures,
                             should_stop=lambda: next(checkpoints)).results
    assert bundle.attempt_count == 1 and not list((bundle.path / 'tools').glob('*.json'))
    with pytest.raises(ValueError, match='frozen retained-graph plan'):
        execute_graph(bundle, parent, capability, retrieval=substitution, recorded=fixtures)
    assert bundle.attempt_count == 1 and not list((bundle.path / 'tools').glob('*.json'))
    result, = execute_graph(bundle, parent, capability, retrieval=retrieval, recorded=fixtures).results
    search = json.loads((bundle.path / 'tools' / 'A1-source_search.json').read_bytes())
    assert search['output']['records'] == [alternate.model_dump(mode='json')]
    assert result.retained_graph.unused_model_steps == ('completeness_selection',)
    assert result.state == parent.conditions[0].state.read()
    with pytest.raises(ValueError, match='frozen retained-graph plan'):
        execute_graph(bundle, parent, capability)


def test_pruning_cannot_run_against_an_incompatible_graph_origin(tmp_path, parent):
    from private_client_graph.research.agent_designs import PARALLEL_DISCOVERY_REFLECTOR

    incompatible = replace(parent, design_id=PARALLEL_DISCOVERY_REFLECTOR)
    with pytest.raises(ValueError, match='origin'):
        freeze_graph_plan(incompatible, HybridPruning())


def test_completeness_cannot_force_search_after_an_empty_plan(tmp_path, parent):
    class ForceSearch(HybridCompleteness):
        def next_action(self, condition, outcomes, settings):
            if 'completeness_search' in outcomes and 'source_search' not in outcomes:
                return ToolCall('source_search')
            return super().next_action(condition, outcomes, settings)

    bundle = _bundle(tmp_path, parent, HybridCompleteness())
    with pytest.raises(ValueError, match='trusted operation contract'):
        execute_graph(bundle, parent, ForceSearch(), recorded=_fixtures({'completeness_search': {'searches': []}}))
    assert bundle.attempt_count == 1
    assert not list((bundle.path / 'tools').glob('*.json'))
    assert not list((bundle.path / 'results').glob('*.json'))


def test_recorded_graph_cannot_run_an_unregistered_callable_tool(tmp_path, parent):
    from private_client_graph.research.retrieval import RetrievalTool

    def forbidden(*args):
        pytest.fail('A recorded graph tool must not execute an unrestricted callable')

    binding = RetrievalTool('fixture-unregistered-v1', forbidden)
    with pytest.raises(ValueError, match='registered literal tool or recorded retrieval fixtures'):
        freeze_graph_plan(parent, HybridCompleteness(), retrieval=binding)


def test_completed_run_cannot_lose_its_terminal_result(tmp_path, parent):
    capability = HybridPruning()
    bundle = _bundle(tmp_path, parent, capability)
    execute_graph(bundle, parent, capability, recorded=_fixtures({'reflection': {'decisions': []}}))
    (bundle.path / 'results' / 'A1.json').unlink()
    with pytest.raises(ValueError, match='completed Run is missing'):
        execute_graph(bundle, parent, capability)


@pytest.mark.parametrize(('field', 'value'), [('finished_at', 'not a timestamp'), ('provider_seconds', -10)])
def test_malformed_completion_cannot_unlock_search(tmp_path, parent, field, value):
    capability = HybridCompleteness()
    bundle = _bundle(tmp_path, parent, capability)
    checkpoints = iter((False, True))
    fixtures = _fixtures({'completeness_search': PLAN})
    execute_graph(bundle, parent, capability, recorded=fixtures, should_stop=lambda: next(checkpoints))
    receipt = bundle.path / 'attempts' / 'A1-completeness_search.finished.json'
    completion = json.loads(receipt.read_bytes())
    completion[field] = value
    receipt.write_text(json.dumps(completion))
    with pytest.raises(ValueError, match='Invalid sealed model completion'):
        execute_graph(bundle, parent, capability, recorded=fixtures)
    assert bundle.attempt_count == 1
    assert not list((bundle.path / 'tools').glob('*.json'))


def test_completed_recorded_run_can_be_summarized(tmp_path, parent):
    from private_client_graph.research.summary import summarize

    capability = HybridPruning()
    bundle = _bundle(tmp_path, parent, capability)
    execute_graph(bundle, parent, capability, recorded=_fixtures({'reflection': {'decisions': []}}))
    session, = summarize(Bundle.open(bundle.path))['sessions']
    assert session['stop_reason'] == 'matrix_complete'
    assert session['attempts_total'] == session['task_attempts_total'] == 1
    assert session['new_attempts'] == 1
    assert session['finished_at'] and session['outcomes_sha256']


def test_replay_uses_the_execution_lock_for_a_coherent_view(tmp_path, parent):
    capability = HybridPruning()
    bundle = _bundle(tmp_path, parent, capability)
    with bundle.execution_lock():
        with pytest.raises(ValueError, match='Another process is executing'):
            execute_graph(bundle, parent, capability)
    assert execute_graph(bundle, parent, capability).results == ()


def test_execution_can_wait_for_an_existing_inspection(tmp_path, parent):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    bundle = _bundle(tmp_path, parent, HybridPruning())
    with bundle.execution_lock():
        pass
    attempting = Event()
    acquired = Event()

    def start_execution():
        attempting.set()
        with bundle.execution_lock(wait=True):
            acquired.set()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with bundle.execution_lock(read_only=True):
            execution = pool.submit(start_execution)
            assert attempting.wait(timeout=5)
            assert not acquired.is_set()
        execution.result(timeout=5)
    assert acquired.is_set()
