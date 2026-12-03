"""Test retained Hybrid children through the recorded execution seam."""
import json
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
from private_client_graph.research.provider import ModelRequest, ModelResponse, request_messages
from private_client_graph.research.reflection_replay import reflection_request
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.retained_graph import ModelCall, Terminate, ToolCall, execute_graph, freeze_graph_plan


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
