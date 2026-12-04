import json

import pytest

from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation, verify_evaluation,
)
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import LiveAuthority
from private_client_graph.research.live_accounting import initialize_task
from private_client_graph.research.provider import ModelResponse, TokenUsage
from test_benchmark_v5_case import DocumentaryProvider, request

APPROVED = 'Marta Bell is trustee of Alder Trust.'
HYBRID = ('hybrid-reconciliation', 1)
REFLECTOR = ('parallel-discovery-reflector', 2)


@pytest.fixture
def benchmark(tmp_path):
    tmp_path.chmod(0o700)
    initialize_task(tmp_path, 'Substituted retained-upstream fixture')
    case = submit_case(tmp_path, preflight_case(request()), request_key='case')
    assert continue_case(tmp_path, case, DocumentaryProvider()).disposition == 'admitted'
    return publish_snapshot(tmp_path, SnapshotSelection(case_ids=[case], rationale='Retained upstream fixture'))


def plan(root, snapshot, design, **kwargs):
    return preflight_evaluation(root, EvaluationRequest(snapshot=snapshot.digest, design=design[0],
        design_version=design[1], execution_mode='live', max_usd=4, task_cap=40, **kwargs))


def submit(root, preview, key, *, comparison=None):
    return submit_evaluation(root, preview, request_key=key, comparison=comparison,
        authority=LiveAuthority(plan_digest=preview.digest, task_cap=40, approval_reference='offline fixture'))


def usage(payload):
    return ModelResponse(payload=payload, returned_model='deepseek-flash',
                         usage=TokenUsage(input_tokens=25, cached_tokens=0, output_tokens=10))


def discover(packet):
    assert packet.stage in ('graph_worker', 'evidence_worker')
    return usage({'relationships': [{'source_name': 'Marta Bell', 'relationship_type': 'trustee_of',
        'target_name': 'Alder Trust', 'source_id': 'deed', 'supporting_text': APPROVED}], 'findings': []})


def adjudicate(packet):
    if packet.stage == 'reflection':
        assert packet.reflection_version == 2
        assert len(packet.reflection.relationships) == 1
        return usage({'decisions': []})
    assert packet.stage == 'reconciliation' and packet.hybrid_reconciliation
    valid = [row for worker in packet.reconciliation.workers.values() for row in worker.candidates]
    first = valid[0].candidate
    return usage({'relationships': [{'relationship': first.model_dump(exclude={'source_id', 'supporting_text'}),
        'anchor': valid[0].reference, 'evidence_refs': sorted({row.evidence_reference for row in valid}),
        'rationale': 'The signed documentary record states the operative appointment.'}]})


@pytest.mark.parametrize('design', [HYBRID, REFLECTOR])
def test_native_retained_child_replays_only_its_review(tmp_path, benchmark, design):
    parent = submit(tmp_path, plan(tmp_path, benchmark, ('parallel-discovery', 1)), 'parent')
    assert continue_evaluation(tmp_path, parent, discover).graph_f1 == 1
    preview = plan(tmp_path, benchmark, design, upstream_run_id=parent)
    assert preview.run.maximum_attempts == 1
    assert preview.run.retained_discovery_lineage.run_id == parent
    child = submit(tmp_path, preview, 'child')
    result = continue_evaluation(tmp_path, child, adjudicate)
    assert result.graph_f1 == result.proof_completion == 1
    assert result.operations['graph_attempts'] == 1
    assert result.operations['inherited_graph_attempts'] == 2
    assert result.operations['architecture_graph_attempts'] == 3
    assert verify_evaluation(tmp_path, child) == result


def test_comparison_declares_assessment_controls_and_separates_costs(tmp_path, benchmark):
    from private_client_graph.research.benchmark_v5.comparison import (
        ComparisonPlan, compare_runs, freeze_comparison,
    )

    parent = submit(tmp_path, plan(tmp_path, benchmark, ('parallel-discovery', 1)), 'parent')
    continue_evaluation(tmp_path, parent, discover)
    child = plan(tmp_path, benchmark, REFLECTOR, upstream_run_id=parent, judge_calls=1, reuse_from=(parent,))
    comparison = dict(incumbent=parent, candidate=child, intended_treatment='Exact-edge review of the published graph',
        comparison_kind='controlled_intervention', permitted_differences=[
            {'path': 'design', 'before': 'parallel-discovery@1', 'after': 'parallel-discovery-reflector@2'},
            {'path': 'upstream_run', 'before': None, 'after': parent},
        ])
    with pytest.raises(ValueError, match='operational differences'):
        freeze_comparison(tmp_path, ComparisonPlan(**comparison))
    controls = [{'path': 'judge_calls', 'before': 0, 'after': 1},
                {'path': 'reuse_from', 'before': [], 'after': [f'{parent}@{child.donor_commitments[parent]}']}]
    comparison['operational_differences'] = controls
    commitment = freeze_comparison(tmp_path, ComparisonPlan(**comparison))
    identity = submit(tmp_path, child, 'reflect', comparison=commitment)
    continue_evaluation(tmp_path, identity, adjudicate)
    result = compare_runs(tmp_path, parent, identity)
    assert result['classification'] == 'controlled_intervention'
    assert result['evidence_classification'] == 'descriptive_unequal_assessment'
    assert result['deltas'] == {'graph_f1': 0}
    assert result['operational_differences'] == controls
    assert result['cost_deltas_usd']['incremental_evaluation'] < 0
    assert result['cost_deltas_usd']['architecture'] > 0


def test_unfinished_wrong_snapshot_and_tampered_parent_are_rejected(tmp_path, benchmark):
    parent = submit(tmp_path, plan(tmp_path, benchmark, ('parallel-discovery', 1)), 'parent')
    with pytest.raises(ValueError, match='completed Parallel Discovery'):
        plan(tmp_path, benchmark, HYBRID, upstream_run_id=parent)
    continue_evaluation(tmp_path, parent, discover)
    other = publish_snapshot(tmp_path, SnapshotSelection(case_ids=[benchmark.roster[0][0]], rationale='Different scope'))
    with pytest.raises(ValueError, match='same v5 snapshot'):
        plan(tmp_path, other, HYBRID, upstream_run_id=parent)

    receipt = next((tmp_path / parent / 'attempts').glob('*.finished.json'))
    body = json.loads(receipt.read_text())
    body['response']['usage']['output_tokens'] += 1
    receipt.write_text(json.dumps(body))
    with pytest.raises(ValueError, match='publication differs'):
        plan(tmp_path, benchmark, REFLECTOR, upstream_run_id=parent)


def test_unavailable_parent_has_no_child_dispatch_and_preserves_missing_graph_penalty(tmp_path, benchmark):
    parent = submit(tmp_path, plan(tmp_path, benchmark, ('parallel-discovery', 1)), 'parent')

    def provider(_packet):
        raise TimeoutError('Substituted isolated worker failure')

    assert continue_evaluation(tmp_path, parent, provider).false_negative == 1
    preview = plan(tmp_path, benchmark, HYBRID, upstream_run_id=parent)
    assert preview.run.maximum_attempts == preview.maximum_usd == 0
    child = submit(tmp_path, preview, 'ineligible')
    result = continue_evaluation(tmp_path, child, lambda _: pytest.fail('Ineligible child dispatched'))
    assert result.graph_state == 'complete'
    assert result.false_negative == 1 and result.graph_f1 == result.proof_completion == 0
    assert result.operations['inherited_graph_attempts'] == 2
    assert result.operations['architecture_usd'] is None
    assert result.operations['estimated_usd'] == 0


def test_checkpoint_and_sealed_response_recovery_do_not_redispatch(tmp_path, benchmark, monkeypatch):
    from private_client_graph.research.artifacts import Bundle

    parent = submit(tmp_path, plan(tmp_path, benchmark, ('parallel-discovery', 1)), 'parent')
    continue_evaluation(tmp_path, parent, discover)
    child = submit(tmp_path, plan(tmp_path, benchmark, REFLECTOR, upstream_run_id=parent), 'child')

    def forbidden(_):
        pytest.fail('Checkpoint or sealed response dispatched a provider')

    paused = continue_evaluation(tmp_path, child, forbidden, max_new_graph_attempts=0)
    assert paused.graph_state == 'partial' and paused.execution_stop is None
    assert not (tmp_path / child / 'v5-report.json').exists()

    save = Bundle.save_result

    def interrupted(self, observation, result):
        if self.path.name == child:
            raise KeyboardInterrupt
        return save(self, observation, result)

    with monkeypatch.context() as stopped:
        stopped.setattr(Bundle, 'save_result', interrupted)
        with pytest.raises(KeyboardInterrupt):
            continue_evaluation(tmp_path, child, adjudicate)
    assert len(list((tmp_path / child / 'attempts').glob('*.finished.json'))) == 1
    resumed = continue_evaluation(tmp_path, child, forbidden, max_new_graph_attempts=0)
    assert resumed.graph_f1 == 1 and resumed.operations['graph_attempts'] == 1
    assert verify_evaluation(tmp_path, child) == resumed


def test_deadline_and_cancel_remain_terminal(tmp_path, benchmark, monkeypatch):
    from private_client_graph.research.benchmark_v5 import evaluation

    parent = submit(tmp_path, plan(tmp_path, benchmark, ('parallel-discovery', 1)), 'parent')
    continue_evaluation(tmp_path, parent, discover)
    deadline = submit(tmp_path, plan(tmp_path, benchmark, REFLECTOR, upstream_run_id=parent, seconds=1), 'deadline')
    cancelled = submit(tmp_path, plan(tmp_path, benchmark, REFLECTOR, upstream_run_id=parent), 'cancel')

    def forbidden(_):
        pytest.fail('A terminal Run dispatched')

    monkeypatch.setattr(evaluation, 'time', lambda: 100)
    assert continue_evaluation(tmp_path, deadline, forbidden, max_new_graph_attempts=0).execution_stop is None
    monkeypatch.setattr(evaluation, 'time', lambda: 102)
    result = continue_evaluation(tmp_path, deadline, forbidden)
    assert result.execution_stop == 'Evaluation execution deadline reached'
    # Simulate interruption between writing the terminal stop and publishing its derived report.
    (tmp_path / deadline / 'v5-report.json').unlink()
    assert continue_evaluation(tmp_path, deadline, forbidden) == result
    evaluation.cancel_evaluation(tmp_path, cancelled)
    outcome = continue_evaluation(tmp_path, cancelled, forbidden)
    assert outcome.state == 'cancelled' and outcome.operations['graph_attempts'] == 0
    assert continue_evaluation(tmp_path, cancelled, forbidden) == outcome


def test_discovery_identifies_exact_review_input_and_rejects_archived_versions(tmp_path, benchmark):
    from private_client_graph.research.benchmark_v5.evaluation import discover_designs

    designs = {row['design']['id']: row for row in discover_designs()}
    for identity, version in (HYBRID, REFLECTOR):
        discovered = designs[identity]
        assert discovered['supported_on_v5'] and discovered['design']['version'] == version
        assert discovered['input_mode'] == 'saved'
        assert discovered['upstream']['same_snapshot'] and discovered['upstream']['design'] == 'parallel-discovery'
        assert discovered['response_schema_sha256']
        assert discovered['execution_modes'] == ('live',)
    with pytest.raises(ValueError, match='unavailable'):
        plan(tmp_path, benchmark, ('parallel-discovery-reflector', 3))


def test_parent_owner_authority_is_required_for_child_preview(tmp_path, benchmark):
    preview = plan(tmp_path, benchmark, ('parallel-discovery', 1))
    authority = LiveAuthority(plan_digest=preview.digest, task_cap=40, approval_reference='offline fixture')
    parent = submit_evaluation(tmp_path, preview, request_key='owned', authority=authority, owner_reference='owner')
    continue_evaluation(tmp_path, parent, discover, owner_reference='owner')
    child = EvaluationRequest(snapshot=benchmark.digest, design=HYBRID[0], design_version=HYBRID[1],
        execution_mode='live', upstream_run_id=parent, max_usd=4, task_cap=40)
    with pytest.raises(ValueError, match='retained owner authority'):
        preflight_evaluation(tmp_path, child)
    assert preflight_evaluation(tmp_path, child, owner_reference='owner').run.maximum_attempts == 1


def test_shared_budget_exhaustion_is_terminal_for_retained_child(tmp_path, benchmark):
    parent = submit(tmp_path, plan(tmp_path, benchmark, ('parallel-discovery', 1)), 'parent')
    continue_evaluation(tmp_path, parent, discover)
    preview = preflight_evaluation(tmp_path, EvaluationRequest(snapshot=benchmark.digest, design=HYBRID[0],
        upstream_run_id=parent, execution_mode='live', max_usd=4, task_cap=3))
    child = submit_evaluation(tmp_path, preview, request_key='budgeted', authority=LiveAuthority(
        plan_digest=preview.digest, task_cap=3, approval_reference='Bounded before shared expenditure'))
    other = submit(tmp_path, plan(tmp_path, benchmark, ('extractor-v1', 1)), 'competing')
    continue_evaluation(tmp_path, other, lambda _: usage({'relationships': []}))

    def forbidden(_):
        pytest.fail('An exhausted task dispatched')

    result = continue_evaluation(tmp_path, child, forbidden)
    assert result.execution_stop and 'Shared task allowance exhausted' in result.execution_stop
    assert result.operations['graph_attempts'] == 0
    assert continue_evaluation(tmp_path, child, forbidden) == result
