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


@pytest.mark.parametrize('parent_stopped', [False, True])
def test_authorized_native_run_verifies_semantic_receipts_without_dispatch_on_replay(tmp_path, parent_stopped):
    import json
    from private_client_graph.research.benchmark_v5.evaluation import (
        EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation, verify_evaluation,
    )
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.research.provider import ModelResponse, TokenUsage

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
                                                            max_usd=1, task_cap=2, judge_calls=1))
    with pytest.raises(ValueError, match='explicit authority'):
        submit_evaluation(tmp_path, plan, request_key='run')
    run = submit_evaluation(tmp_path, plan, request_key='run',
                            authority=LiveAuthority(plan_digest=plan.digest, task_cap=2, approval_reference='fixture'))

    stop_dispatch = False

    def candidate(_):
        nonlocal stop_dispatch
        stop_dispatch = parent_stopped
        return ModelResponse(payload={'relationships': [{'source_name': 'Marta Bell', 'relationship_type': 'trustee_of',
            'target_name': 'Alder Trust', 'source_id': 'deed',
            'supporting_text': 'Marta Bell holds office as trustee of Alder Trust.'}]})

    def judge(packet):
        pair, = packet.pairs
        occurrence, = packet.occurrences[pair.quotation_id]
        return ModelResponse(returned_model='deepseek-v4-pro', usage=TokenUsage(input_tokens=100, output_tokens=30),
                             raw_response={'response_metadata': {'finish_reason': 'stop'}, 'content': json.dumps({
            'decisions': [{**pair.model_dump(), 'verdict': 'Equivalent', 'reason': 'Both state current office',
                           'material_differences': [], 'occurrences': [{'id': occurrence.id, 'basis': 'standalone',
                                                                         'citations': []}]}],
            'exact_context_reviews': [],
        })})

    if parent_stopped:
        from unittest.mock import patch

        with patch('httpx.Client.send', side_effect=AssertionError('Parent stop forbids paid judging')):
            result = continue_evaluation(tmp_path, run, candidate, api_key='substituted',
                                         parent_should_stop=lambda: stop_dispatch)
        assert result.operations['attempts'] == result.operations['graph_attempts'] == 1
        assert verify_evaluation(tmp_path, run) == result
        return

    result = continue_evaluation(tmp_path, run, candidate, judge)
    assert result.proof_completion == 1.0
    assert result.operations['attempts'] == 2
    assert result.assessment['assessment'] == 'pcg-semantic-evidence-pair-v2'
    assert result.assessment['reliability_policy'] == 'semantic-evidence-reliability-v1'
    assert result.assessment['score_bounds']['proof_completion'] == {
        'lower': 1.0, 'upper': 1.0, 'determinate': True,
    }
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
        permitted_differences=[{'path': 'design', 'before': 'extractor-v1@1', 'after': 'extractor-v2@2'}]))
    with pytest.raises(ValueError, match='precommitted'):
        submit_evaluation(tmp_path, baseline, request_key='wrong', comparison=commitment)
    candidate = submit_evaluation(tmp_path, treatment, request_key='treatment', comparison=commitment)
    continue_evaluation(tmp_path, candidate, lambda _: ModelResponse(payload={'relationships': []}))
    result = compare_runs(tmp_path, incumbent, candidate)
    assert result['classification'] == 'controlled_intervention'
    assert result['deltas']['graph_f1'] == 0
    assert result['intervention'] == [{'path': 'design', 'before': 'extractor-v1@1', 'after': 'extractor-v2@2'}]
    with pytest.raises(ValueError, match='no longer matches'):
        submit_evaluation(tmp_path, treatment, request_key='treatment')


def test_untouched_population_is_invisible_until_owner_release(tmp_path):
    from private_client_graph.research.benchmark_v5.case import admitted_cases, case_result
    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.snapshot import inspect_snapshot, pin_portfolio, release_snapshot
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
    release = tmp_path / 'v5-releases' / f'{snapshot.digest}.json'
    release.parent.mkdir()
    release.write_text('{"cases": ["' + case_id + '"]}')
    with pytest.raises(ValueError, match='retained untouched Snapshot'):
        inspect_snapshot(tmp_path, snapshot.digest)
    with pytest.raises(ValueError, match='retained untouched Snapshot'):
        admitted_cases(tmp_path)
    release.unlink()

    release_snapshot(tmp_path, snapshot.digest, owner_reference=owner)
    assert [row.case_id for row in admitted_cases(tmp_path)] == [case_id]
    assert verify_snapshot(tmp_path, snapshot.digest) == snapshot
    assert not pin_portfolio(tmp_path, owner_reference=owner).admissions
    for reference in (owner, 'incorrect'):
        with pytest.raises(ValueError, match='Previously released Cases'):
            publish_snapshot(tmp_path, SnapshotSelection(case_ids=[case_id], rationale='New claim',
                                                        purpose='untouched'), owner_reference=reference)


def test_native_run_authorization_does_not_grant_untouched_result_access(tmp_path, monkeypatch):
    from private_client_graph.research.artifacts import Bundle
    from private_client_graph.research.benchmark_v5.comparison import compare_runs
    from private_client_graph.research.benchmark_v5.evaluation import (
        EvaluationRequest, continue_evaluation, evaluation_result, preflight_evaluation,
        submit_evaluation, verify_evaluation,
    )
    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.snapshot import release_snapshot
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.cli import main as native_cli
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.research.provider import ModelResponse

    class RecordedProvider(OpenRouter):
        def __init__(self):
            pass

        __call__ = DocumentaryProvider.__call__

    tmp_path.chmod(0o700)
    initialize_task(tmp_path, 'untouched access fixture')
    owner = 'retained-owner'
    plan = preflight_case(request(visibility='untouched'))
    case = submit_case(tmp_path, plan, request_key='case',
                       authority=LiveAuthority(plan_digest=plan.digest, task_cap=25, approval_reference=owner))
    continue_case(tmp_path, case, RecordedProvider(), owner_reference=owner)
    snapshot = publish_snapshot(tmp_path, SnapshotSelection(case_ids=[case], rationale='Untouched fixture',
                                purpose='untouched'), owner_reference=owner)
    run_plan = preflight_evaluation(tmp_path, EvaluationRequest(snapshot=snapshot.digest, execution_mode='live',
                                                               max_usd=1, task_cap=25), owner_reference=owner)
    authority = LiveAuthority(plan_digest=run_plan.digest, task_cap=25, approval_reference='native-approval')
    runs = [submit_evaluation(tmp_path, run_plan, request_key=key, authority=authority, owner_reference=owner)
            for key in ('left', 'right')]
    for run in runs:
        continue_evaluation(tmp_path, run, lambda _: ModelResponse(payload={'relationships': []}),
                            owner_reference=owner)
    pending = submit_evaluation(tmp_path, run_plan, request_key='pending', authority=authority, owner_reference=owner)
    release_snapshot(tmp_path, snapshot.digest, owner_reference=owner)
    with pytest.raises(ValueError, match='Previously released Cases'):
        continue_evaluation(tmp_path, pending, lambda _: pytest.fail('Exposed material cannot dispatch'),
                            owner_reference=owner)
    assert verify_evaluation(tmp_path, pending, owner_reference=owner).operations['attempts'] == 0
    with pytest.raises(ValueError, match='Previously released Cases'):
        submit_evaluation(tmp_path, run_plan, request_key='post-release', authority=authority, owner_reference=owner)
    open_bundle = Bundle.open

    def open_authorized_bundle(path):
        bundle = open_bundle(path)
        bundle.authorization_id = 'v5-authorized'
        return bundle

    monkeypatch.setattr(Bundle, 'open', open_authorized_bundle)
    for reference in (None, 'v5-authorized', 'native-approval', 'wrong-owner'):
        with pytest.raises(ValueError, match='retained owner authority'):
            evaluation_result(tmp_path, runs[0], owner_reference=reference)
        with pytest.raises(ValueError, match='retained owner authority'):
            verify_evaluation(tmp_path, runs[0], owner_reference=reference)
        with pytest.raises(ValueError, match='retained owner authority'):
            compare_runs(tmp_path, *runs, owner_reference=reference)
    with pytest.raises(ValueError, match='v5 lifecycle and owner authorization'):
        native_cli(['summarize', str(tmp_path / runs[0])])
    assert evaluation_result(tmp_path, runs[0], owner_reference=owner) == verify_evaluation(
        tmp_path, runs[0], owner_reference=owner)
    assert compare_runs(tmp_path, *runs, owner_reference=owner)['classification'] == 'descriptive'


def test_controlled_comparison_commits_exact_setting_changes(tmp_path):
    from private_client_graph.research.benchmark_v5.comparison import ComparisonPlan, freeze_comparison
    from private_client_graph.research.benchmark_v5.evaluation import (
        EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation,
    )
    from private_client_graph.research.provider import ModelResponse, ModelSettings

    tmp_path.chmod(0o700)
    case = submit_case(tmp_path, preflight_case(request()), request_key='case')
    continue_case(tmp_path, case, DocumentaryProvider())
    snapshot = publish_snapshot(tmp_path, SnapshotSelection(case_ids=[case], rationale='Configuration control'))

    def plan(**settings):
        return preflight_evaluation(tmp_path, EvaluationRequest(
            snapshot=snapshot.digest, settings=ModelSettings(**settings)))

    incumbent = submit_evaluation(tmp_path, plan(), request_key='baseline')
    continue_evaluation(tmp_path, incumbent, lambda _: ModelResponse(payload={'relationships': []}))
    base = dict(incumbent=incumbent, intended_treatment='Set temperature to 0.2',
                comparison_kind='controlled_intervention',
                permitted_differences=[{'path': 'settings.temperature', 'before': None, 'after': 0.2}])
    assert freeze_comparison(tmp_path, ComparisonPlan(candidate=plan(temperature=0.2), **base))
    with pytest.raises(ValueError, match='Actual configuration differences'):
        freeze_comparison(tmp_path, ComparisonPlan(candidate=plan(temperature=0.2, timeout_seconds=30), **base))
    with pytest.raises(ValueError, match='Actual configuration differences'):
        freeze_comparison(tmp_path, ComparisonPlan(candidate=plan(timeout_seconds=30), **base))
    with pytest.raises(ValueError, match='Actual configuration differences'):
        freeze_comparison(tmp_path, ComparisonPlan(candidate=plan(temperature=0.9), **base))
    with pytest.raises(ValueError, match='permitted_differences'):
        ComparisonPlan(candidate=plan(temperature=0.2), **(base | {'permitted_differences': ['settings']}))


def test_historical_case_snapshot_and_run_replay_in_original_checkout(tmp_path):
    import json
    import os
    import shutil
    import subprocess
    import sys

    from private_client_graph.research.benchmark_v5.evaluation import (
        EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation,
    )
    from private_client_graph.research.fixtures import ROOT
    from private_client_graph.research.provider import ModelResponse

    custody = tmp_path / 'custody'
    identity = submit_case(custody, preflight_case(request()), request_key='archive')
    matter = continue_case(custody, identity, DocumentaryProvider())
    snapshot = publish_snapshot(custody, SnapshotSelection(case_ids=[identity], rationale='Historical fixture'))
    plan = preflight_evaluation(custody, EvaluationRequest(snapshot=snapshot.digest))
    run = submit_evaluation(custody, plan, request_key='historical')
    report = continue_evaluation(custody, run, lambda _: ModelResponse(payload={'relationships': []}))

    def checkout(name):
        source = tmp_path / name
        for package in ('private_client_graph', 'benchmark_v3'):
            shutil.copytree(ROOT / package, source / package, ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('uv.lock', 'pyproject.toml'):
            shutil.copyfile(ROOT / name, source / name)
        return source

    def verify(source, kind, identity):
        return subprocess.run(
            [sys.executable, '-m', 'private_client_graph.research.benchmark_v5', '--root', str(custody),
             'verify', identity, '--kind', kind], cwd=source, capture_output=True, text=True,
            env={**os.environ, 'PYTHONPATH': str(source), 'OPENROUTER_API_KEY': '', 'DEEPSEEK_API_KEY': ''},
        )

    original, subsequent = checkout('original'), checkout('subsequent')
    workflow = subsequent / 'private_client_graph/research/benchmark_v5/workflow.py'
    workflow.write_text(workflow.read_text().replace('Design one entirely fictional', 'Design a new style of'))
    assert 'retained checkout and runtime' in verify(subsequent, 'case', identity).stderr
    original_workflow = original / workflow.relative_to(subsequent)
    workflow.write_bytes(original_workflow.read_bytes())
    runner = subsequent / 'private_client_graph/research/runner.py'
    runner.write_text(runner.read_text() + '\n# Later evaluation-only change.\n')
    assert verify(subsequent, 'snapshot', snapshot.digest).returncode == 0
    assert 'Code changed since manifest creation' in verify(subsequent, 'evaluation', run).stderr

    for kind, key, expected in (
        ('case', identity, matter), ('snapshot', snapshot.digest, snapshot), ('evaluation', run, report),
    ):
        replay = verify(original, kind, key)
        assert replay.returncode == 0, replay.stderr
        assert json.loads(replay.stdout) == expected.model_dump(mode='json')
