from private_client_graph.research.benchmark_v5.batch import (
    BatchGoal, BatchRequest, continue_batch, preflight_batch, submit_batch, verify_batch,
)
from test_benchmark_v5_case import DocumentaryProvider, request


def test_cli_batch_uses_counted_case_outcomes_and_stops_at_limit(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_batch(BatchRequest(template=request(), max_cases=2,
                                        goals=[BatchGoal(unit='matters', minimum=2)]))
    identity = submit_batch(tmp_path, plan, request_key='batch')
    report = continue_batch(tmp_path, identity, DocumentaryProvider())
    assert len(report.case_ids) == 2
    assert report.state == 'limits_reached'
    assert report.goals[0].actual == 1
    assert verify_batch(tmp_path, identity) == report
