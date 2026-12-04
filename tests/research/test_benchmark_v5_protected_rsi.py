"""Protected RSI graph fixtures consume only separately approved native judge slots."""
import json
from pathlib import Path

import pytest

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.artifacts import BudgetExceeded, Bundle
from private_client_graph.research.benchmark_v5.comparison import compare_runs
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationRequest, continue_evaluation, preflight_evaluation, run_authorized_evaluation,
    submit_evaluation, verify_evaluation,
)
from private_client_graph.research.benchmark_v5.protected_rsi import GraphPublication, publish_rsi_graph
from private_client_graph.research.benchmark_v5.snapshot import load_cases
from private_client_graph.research.benchmark_v5.storage import LiveAuthority
from private_client_graph.research.live_accounting import read_run_authorization, read_task, task_state
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.runner import execute
from private_client_graph.research.semantic_evidence.assessment import execute_for_run
from private_client_graph.rsi.execution import Observation
from test_benchmark_v5_semantic_evidence import APPROVED, INHERITED, benchmark, candidate, judgment, submit


def _publication(root, snapshot):
    case, = load_cases(root, snapshot)
    sources = value_digest([item.model_dump(mode='json') for item in case.reference.sources])
    prediction = SourcedExtractionResult.model_validate(candidate(INHERITED)(None).payload)
    observation = Observation(sources_sha256=sources, prediction=prediction, outcome='scored', exchanges=())
    return GraphPublication(admission='a' * 64, snapshot=snapshot.digest,
                            observations={case.case_id: observation})


def _request(snapshot, publication):
    return EvaluationRequest(snapshot=snapshot.digest, protected_rsi_graph=publication.digest,
                             execution_mode='live', max_usd='0.03168', task_cap=1, judge_calls=1)


def _approved(root, snapshot, publication):
    publish_rsi_graph(root, publication, approved_digest=publication.digest)
    plan = preflight_evaluation(root, _request(snapshot, publication))
    approval = LiveAuthority(plan_digest=plan.digest, task_cap=1, approval_reference='fixture judge approval')
    return plan, submit_evaluation(root, plan, request_key='protected-rsi', authority=approval)


def test_protected_graph_and_native_judge_require_independent_approval(tmp_path, benchmark):
    publication = _publication(tmp_path, benchmark)
    request = _request(benchmark, publication)
    with pytest.raises(ValueError, match='owner-approved RSI graph'):
        preflight_evaluation(tmp_path, request)
    with pytest.raises(ValueError, match='approval of the exact publication'):
        publish_rsi_graph(tmp_path, publication, approved_digest='b' * 64)
    publish_rsi_graph(tmp_path, publication, approved_digest=publication.digest)
    with pytest.raises(ValueError, match='separate judge-only allowance'):
        preflight_evaluation(tmp_path, request.model_copy(update={'judge_calls': 0}))
    with pytest.raises(ValueError, match='cover the judge-only plan'):
        preflight_evaluation(tmp_path, request.model_copy(update={'max_usd': 0}))
    plan = preflight_evaluation(tmp_path, request)
    assert plan.maximum_usd == plan.run.evidence_stage.judge_max_usd
    assert plan.run.invocation_cap == plan.run.maximum_attempts == 0
    assert plan.run.max_calls == 1
    assert all(slot.extraction_attempt_id is None for slot in plan.run.planned_slots)
    with pytest.raises(ValueError, match='explicit authority'):
        submit_evaluation(tmp_path, plan, request_key='unapproved')
    with pytest.raises(ValueError, match='explicit authority'):
        submit_evaluation(tmp_path, plan, request_key='graph-approval-only', authority=LiveAuthority(
            plan_digest=publication.digest, task_cap=1, approval_reference='graph publication approval'))
    assert task_state(Path(read_task(tmp_path)['ledger']))['used'] == 0


@pytest.mark.parametrize('alteration, message', [
    ({'sources_sha256': 'b' * 64}, 'frozen Sources'),
    ({'paid_calls': 1, 'provider_attempts': ('attempt',)}, 'fixture authority'),
    ({'outcome': 'uncertain', 'prediction': None}, 'delivered graph'),
])
def test_protected_publication_rejects_unverified_graph_receipts(tmp_path, benchmark, alteration, message):
    publication = _publication(tmp_path, benchmark)
    (case_id, observation), = publication.observations.items()
    invalid = publication.model_copy(update={'observations': {case_id: observation.model_copy(update=alteration)}})
    with pytest.raises(ValueError, match=message):
        publish_rsi_graph(tmp_path, invalid, approved_digest=invalid.digest)


def test_native_judgment_replays_without_graph_dispatch(tmp_path, benchmark):
    publication = _publication(tmp_path, benchmark)
    _, identity = _approved(tmp_path, benchmark, publication)
    bundle = Bundle.open(tmp_path / identity)
    bundle.authorization_id = 'v5-authorized'
    authority = read_run_authorization(bundle, bundle.authorization_id)
    assert authority['graph_attempt_cap'] == 0
    assert authority['judge_attempt_cap'] == 1

    def unexpected(_):
        pytest.fail('This transport cannot be reached')

    with pytest.raises(ValueError, match='native v5 Evaluation entry point'):
        execute(bundle, provider=unexpected, live=True)
    with pytest.raises(BudgetExceeded, match='graph or semantic stage allowance'):
        bundle.reserve('unapproved-extraction', {'stage': 'extraction'})
    with pytest.raises(ValueError, match='only a substituted judge'):
        run_authorized_evaluation(tmp_path, identity, 'fixture-placeholder')
    with pytest.raises(ValueError, match='only a substituted judge'):
        continue_evaluation(tmp_path, identity, unexpected)

    pending = continue_evaluation(tmp_path, identity)
    assert pending.graph_f1 == 1
    assert pending.evidence_state == 'pending'
    assert pending.proof_completion is None
    assert pending.operations['attempts'] == 0
    directory = tmp_path / 'v5-evidence' / identity
    with pytest.raises(ValueError, match='only a substituted judge'):
        execute_for_run(bundle, directory, api_key='fixture-placeholder', should_stop=lambda: False)
    with pytest.raises(ValueError, match='independently committed assessment'):
        bundle.reserve('evidence-unapproved', {'stage': 'evidence_equivalence'})

    def assess(packet):
        assert [quote.text for quote in packet.quotations] == [INHERITED]
        return judgment(packet)

    result = continue_evaluation(tmp_path, identity, judge=assess)
    assert result.evidence_state == 'complete'
    assert result.proof_completion == result.evidence_adjusted_f1 == 1
    assert result.assessment['evaluator']['observation_origin'] == 'offline_fixture'
    assert result.operations['protected_rsi_graph'] == publication.digest
    assert result.operations['judgment_transport'] == 'substituted'
    assert result.operations['graph_attempts'] == 0
    assert result.operations['attempts'] == result.operations['evidence']['reserved_attempts'] == 1
    assert task_state(bundle.task_ledger)['used'] == 1
    assert verify_evaluation(tmp_path, identity) == result
    assert continue_evaluation(tmp_path, identity, judge=unexpected) == result

    receipt, = (directory / 'receipts').glob('*.json')
    receipt.write_text(receipt.read_text() + '\n')
    with pytest.raises(ValueError, match='receipt|completion'):
        verify_evaluation(tmp_path, identity)


def test_replay_rejects_changed_protected_graph_publication(tmp_path, benchmark):
    publication = _publication(tmp_path, benchmark)
    _, identity = _approved(tmp_path, benchmark, publication)
    continue_evaluation(tmp_path, identity, judge=judgment)
    native = submit(tmp_path, benchmark, 'native-control', calls=0)
    continue_evaluation(tmp_path, native, candidate(APPROVED))
    comparison = compare_runs(tmp_path, native, identity)
    assert comparison['classification'] == 'descriptive'
    assert {'path': 'protected_rsi_graph', 'before': None, 'after': publication.digest} in comparison['intervention']
    assert comparison['deltas'] == {'graph_f1': 0}
    assert comparison['cost_deltas_usd'] == {}
    assert comparison['withheld'] == ['Semantic Evidence requires the same observation origin']

    path = tmp_path / 'v5-rsi-graphs' / f'{publication.digest}.json'
    content = json.loads(path.read_text())
    content['admission'] = 'b' * 64
    path.write_text(json.dumps(content))
    with pytest.raises(ValueError, match='approved digest'):
        verify_evaluation(tmp_path, identity)
