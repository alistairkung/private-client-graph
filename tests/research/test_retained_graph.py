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
from private_client_graph.research.completeness import _selection_request, completeness_request
from private_client_graph.research.hybrid_children import HybridCompleteness, HybridPruning
from private_client_graph.research.hybrid_origin import DomainValue, HybridCondition, HybridOrigin
from private_client_graph.research.provider import ModelResponse, request_messages
from private_client_graph.research.reflection_replay import reflection_request
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.retained_graph import ModelCall, Terminate, execute_graph, freeze_graph_plan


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


def _recorded_provider(calls, payloads):
    def provide(request):
        calls.append(request)
        return ModelResponse(payload=payloads[request.stage])
    return provide


def test_pruning_uses_actual_hybrid_graph_and_retained_worker_outputs(tmp_path, parent):
    capability = HybridPruning()
    bundle = _bundle(tmp_path, parent, capability)
    calls = []
    removal = {'relationship_id': 'r001', 'status': 'remove', 'rationale': 'Fixture removal',
               'citations': [{'source_id': 's2', 'quotation': QUOTE}],
               'edge': {'source_name': 'Ada', 'relationship_type': 'trustee_of', 'target_name': 'Fir Trust'}}
    result, = execute_graph(bundle, parent, capability,
        provider=_recorded_provider(calls, {'reflection': {'decisions': [removal]}})).results
    state = parent.conditions[0].state.read()
    workers = {role: value.read() for role, value, _ in parent.conditions[0].workers}
    expected = reflection_request(build_reflection_packet(state, workers), bundle.plan.settings, version=2)
    assert calls == [expected]
    assert request_messages(calls[0]) == request_messages(expected)
    assert result.state.relationships == []
    assert result.reflection.decisions[0].citation_origin == 'source_only'
    assert execute_graph(Bundle.open(bundle.path), parent, capability).results == (result,)


@pytest.mark.parametrize('interrupt_before', [0, 1, 2, 3, 4])
def test_completeness_continues_at_each_operation_boundary(tmp_path, parent, interrupt_before):
    parent = replace(parent, conditions=(replace(parent.conditions[0], workers=()),))
    capability = HybridCompleteness()
    bundle = _bundle(tmp_path, parent, capability)
    calls, checkpoints = [], []
    provider = _recorded_provider(calls, {'completeness_search': PLAN, 'completeness_selection': SELECTION})

    def stop():
        checkpoints.append(True)
        return len(checkpoints) > interrupt_before

    execute_graph(bundle, parent, capability, provider=provider, should_stop=stop)
    result, = execute_graph(Bundle.open(bundle.path), parent, capability, provider=provider).results
    packet = build_completeness_packet(parent.conditions[0].state.read(), [])
    expected = [completeness_request(packet, bundle.plan.settings, 'search'),
                _selection_request(packet, bundle.plan.settings, ModelResponse(payload=PLAN), version=3)]
    assert calls == expected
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
    calls = []
    query = {'searches': [{**PLAN['searches'][0], 'hints': [{'id': 'h1', 'kind': 'phrase', 'text': 'no such phrase'}]}]}
    result, = execute_graph(bundle, parent, capability,
        provider=_recorded_provider(calls, {'completeness_search': query})).results
    assert bundle.attempt_count == 1
    assert result.retained_graph.unused_model_steps == ('completeness_selection',)
    assert result.state == parent.conditions[0].state.read()
    assert result.completeness.status == 'completed'
    assert execute_graph(bundle, parent, capability).results == (result,)


def test_reservation_without_receipt_remains_uncertain(tmp_path, parent):
    capability = HybridPruning()
    bundle = _bundle(tmp_path, parent, capability)

    def interrupted(request):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        execute_graph(bundle, parent, capability, provider=interrupted)

    calls = []
    result, = execute_graph(bundle, parent, capability, provider=_recorded_provider(calls, {})).results
    assert calls == []
    assert bundle.attempt_count == 1
    assert result.status == 'uncertain'
    assert result.state is None


@pytest.mark.parametrize('tamper', ['search', 'predecessors', 'publication'])
def test_substituted_records_fail_replay(tmp_path, parent, tamper):
    capability = HybridCompleteness()
    bundle = _bundle(tmp_path, parent, capability)
    execute_graph(bundle, parent, capability,
                  provider=_recorded_provider([], {'completeness_search': PLAN, 'completeness_selection': SELECTION}))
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
        execute_graph(bundle, parent, capability, provider=_recorded_provider([], {}))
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
    calls = []
    unavailable, published = execute_graph(bundle, parent, capability, provider=_recorded_provider(calls, {})).results
    assert not calls and bundle.plan.max_calls == 0
    assert unavailable.error_type == 'ParentFailure' and unavailable.state is None
    assert published.status == 'completed' and published.state == empty
    assert execute_graph(bundle, parent, capability).results == (unavailable, published)


def test_selection_rejects_unsupported_evidence_and_preserves_parent(tmp_path, parent):
    capability = HybridCompleteness()
    bundle = _bundle(tmp_path, parent, capability)
    invalid = {'additions': [{**SELECTION['additions'][0], 'quotation': 'An invented quotation.'}]}
    result, = execute_graph(bundle, parent, capability,
        provider=_recorded_provider([], {'completeness_search': PLAN, 'completeness_selection': invalid})).results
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
    with pytest.raises(ValueError, match='Termination cannot publish'):
        execute_graph(bundle, parent, capability, provider=_recorded_provider([], {}))
    assert bundle.results() == []
