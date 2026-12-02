import pytest

from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot, verify_snapshot
from test_benchmark_v5_case import DocumentaryProvider, request


def test_snapshot_is_immutable_and_replays_its_case(tmp_path):
    tmp_path.chmod(0o700)
    identifier = submit_case(tmp_path, preflight_case(request()), request_key='matter')
    continue_case(tmp_path, identifier, DocumentaryProvider())
    selection = SnapshotSelection(case_ids=[identifier], rationale='Predeclared operational case')
    snapshot = publish_snapshot(tmp_path, selection)
    assert snapshot.weight.numerator == snapshot.weight.denominator == 1
    assert verify_snapshot(tmp_path, snapshot.digest) == snapshot
    assert publish_snapshot(tmp_path, selection) == snapshot

    receipt = next((tmp_path / 'v5-cases' / identifier / 'attempts').glob('*.result.json'))
    receipt.unlink()
    with pytest.raises(ValueError, match='integrity'):
        verify_snapshot(tmp_path, snapshot.digest)


def test_evaluation_uses_native_runner_and_replays_scores(tmp_path):
    from private_client_graph.research.benchmark_v5.evaluation import (
        EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation, verify_evaluation,
    )
    from private_client_graph.research.provider import ModelResponse

    tmp_path.chmod(0o700)
    identity = submit_case(tmp_path, preflight_case(request()), request_key='one')
    continue_case(tmp_path, identity, DocumentaryProvider())
    snapshot = publish_snapshot(tmp_path, SnapshotSelection(case_ids=[identity], rationale='End to end'))
    plan = preflight_evaluation(tmp_path, EvaluationRequest(snapshot=snapshot.digest))
    run = submit_evaluation(tmp_path, plan, request_key='run')

    def candidate(packet):
        assert packet.sources[0].id == 'deed'
        assert 'PRIVATE COMMISSION' not in packet.model_dump_json()
        return ModelResponse(payload={'relationships': [{'source_name': 'Marta Bell', 'relationship_type': 'trustee_of',
              'target_name': 'Alder Trust', 'source_id': 'deed',
              'supporting_text': 'Marta Bell is trustee of Alder Trust.'}]})

    result = continue_evaluation(tmp_path, run, candidate)
    assert result.graph_f1 == result.evidence_adjusted_f1 == result.proof_completion == 1.0
    assert result.multi_source_coverage is None
    assert verify_evaluation(tmp_path, run) == result


def test_authorized_native_run_verifies_semantic_receipts_without_dispatch_on_replay(tmp_path):
    import json
    from private_client_graph.research.benchmark_v5.evaluation import (
        EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation, verify_evaluation,
    )
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.research.provider import ModelResponse

    class TwoWordings(DocumentaryProvider):
        def __call__(self, packet):
            response = super().__call__(packet)
            if packet.stage != 'author':
                return response
            return response.model_copy(update={'output': {'title': 'Appointment',
                'text': 'Marta Bell is trustee of Alder Trust.\n\nMarta Bell holds office as trustee of Alder Trust.'}})

    tmp_path.chmod(0o700)
    initialize_task(tmp_path, 'recorded test of live accounting')
    case = submit_case(tmp_path, preflight_case(request()), request_key='case')
    continue_case(tmp_path, case, TwoWordings())
    snapshot = publish_snapshot(tmp_path, SnapshotSelection(case_ids=[case], rationale='Semantic receipt fixture'))
    plan = preflight_evaluation(tmp_path, EvaluationRequest(snapshot=snapshot.digest, execution_mode='live',
                                                            max_usd=1, task_cap=2))
    with pytest.raises(ValueError, match='explicit authority'):
        submit_evaluation(tmp_path, plan, request_key='run')
    run = submit_evaluation(tmp_path, plan, request_key='run',
                            authority=LiveAuthority(plan_digest=plan.digest, task_cap=2, approval_reference='fixture'))

    def candidate(_):
        return ModelResponse(payload={'relationships': [{'source_name': 'Marta Bell', 'relationship_type': 'trustee_of',
            'target_name': 'Alder Trust', 'source_id': 'deed',
            'supporting_text': 'Marta Bell holds office as trustee of Alder Trust.'}]})

    def judge(packet):
        pair, = packet.pairs
        occurrence, = packet.occurrences[pair.quotation_id]
        return ModelResponse(raw_response={'response_metadata': {'finish_reason': 'stop'}, 'content': json.dumps({
            'decisions': [{**pair.model_dump(), 'verdict': 'Equivalent', 'reason': 'Both state current office',
                           'material_differences': [], 'occurrences': [{'id': occurrence.id, 'basis': 'standalone',
                                                                         'citations': []}]}],
            'exact_context_reviews': [],
        })})

    result = continue_evaluation(tmp_path, run, candidate, judge)
    assert result.proof_completion == 1.0
    assert result.operations['attempts'] == 2
    assert verify_evaluation(tmp_path, run) == result


def test_precommitted_comparison_requires_matching_candidate_plan(tmp_path):
    from private_client_graph.research.benchmark_v5.comparison import ComparisonPlan, compare_runs, freeze_comparison
    from private_client_graph.research.benchmark_v5.evaluation import (
        EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation,
    )
    from private_client_graph.research.provider import ModelResponse

    tmp_path.chmod(0o700)
    case = submit_case(tmp_path, preflight_case(request()), request_key='case')
    continue_case(tmp_path, case, DocumentaryProvider())
    snapshot = publish_snapshot(tmp_path, SnapshotSelection(case_ids=[case], rationale='Matched experimental scope'))
    baseline = preflight_evaluation(tmp_path, EvaluationRequest(snapshot=snapshot.digest))
    treatment = preflight_evaluation(tmp_path, EvaluationRequest(snapshot=snapshot.digest, design='extractor-v2',
                                                                 design_version=2))
    incumbent = submit_evaluation(tmp_path, baseline, request_key='baseline')
    continue_evaluation(tmp_path, incumbent, lambda _: ModelResponse(payload={'relationships': []}))
    commitment = freeze_comparison(tmp_path, ComparisonPlan(incumbent=incumbent, candidate=treatment,
        intended_treatment='Use Evidence-Focused Extraction', comparison_kind='controlled_intervention',
        permitted_differences=['design']))
    with pytest.raises(ValueError, match='precommitted'):
        submit_evaluation(tmp_path, baseline, request_key='wrong', comparison=commitment)
    candidate = submit_evaluation(tmp_path, treatment, request_key='treatment', comparison=commitment)
    continue_evaluation(tmp_path, candidate, lambda _: ModelResponse(payload={'relationships': []}))
    result = compare_runs(tmp_path, incumbent, candidate)
    assert result['classification'] == 'controlled_intervention'
    assert result['deltas']['graph_f1'] == 0
    with pytest.raises(ValueError, match='no longer matches'):
        submit_evaluation(tmp_path, treatment, request_key='treatment')


def test_untouched_population_is_invisible_until_owner_release(tmp_path):
    from private_client_graph.research.benchmark_v5.case import admitted_cases, case_result
    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.snapshot import inspect_snapshot, release_snapshot
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task

    class RecordedAuthorizedProvider(OpenRouter):
        def __init__(self):
            pass

        def __call__(self, packet):
            return DocumentaryProvider()(packet)

    tmp_path.chmod(0o700)
    initialize_task(tmp_path, 'private fixture')
    plan = preflight_case(request(visibility='untouched'))
    owner = 'owner-reference-fixture'
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=25, approval_reference=owner)
    case_id = submit_case(tmp_path, plan, request_key='untouched', authority=authority)
    with pytest.raises(ValueError, match='owner authorization'):
        continue_case(tmp_path, case_id, RecordedAuthorizedProvider())
    case = continue_case(tmp_path, case_id, RecordedAuthorizedProvider(), owner_reference=owner)
    assert case.disposition == 'admitted'
    assert not admitted_cases(tmp_path)
    with pytest.raises(ValueError, match='owner authorization'):
        case_result(tmp_path, case_id)
    snapshot = publish_snapshot(tmp_path, SnapshotSelection(case_ids=[case_id], rationale='Owner frozen', purpose='untouched'),
                                owner_reference=owner)
    with pytest.raises(ValueError, match='owner authorization'):
        inspect_snapshot(tmp_path, snapshot.digest)
    with pytest.raises(ValueError, match='owner authorization'):
        inspect_snapshot(tmp_path, snapshot.digest, owner_reference='incorrect')
    with pytest.raises(ValueError, match='owner authorization'):
        release_snapshot(tmp_path, snapshot.digest, owner_reference='incorrect')
    release_snapshot(tmp_path, snapshot.digest, owner_reference=owner)
    assert [row.case_id for row in admitted_cases(tmp_path)] == [case_id]
    assert verify_snapshot(tmp_path, snapshot.digest) == snapshot
