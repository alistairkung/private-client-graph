"""Provider-free regressions for the operational mixed-reference benchmark."""
import json
import os
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from benchmark_v3.commissioning import trusted_bytes
from benchmark_v3.evaluation_protocol import GraphCounts, PlannedCondition, UnavailablePrediction
from benchmark_v3.replay_manifest import SavedIdeal, VerifiedCondition, VerifiedFamily
from benchmark_v3.retained_evaluation import verify_first_live_baseline
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.source import Source
from private_client_graph.models.sourced_extraction import SourcedRelationshipCandidate
from private_client_graph.research import benchmark_v4
from private_client_graph.research.agent_designs import get_agent_design
from private_client_graph.research.artifacts import (
    Bundle, benchmark_v4_scoring_digest, benchmark_v4_scoring_identity, checksum, write_json_once,
)
from private_client_graph.research.benchmark_v4 import BenchmarkWorkload, load_roster, load_workload
from private_client_graph.research.benchmark_v4_run import evaluate_retained_run, require_frozen_plan
from private_client_graph.research.benchmark_v4_scoring import evaluate_benchmark_v4
from private_client_graph.research.evidence_quality import report_evidence_quality
from private_client_graph.research.evidence_stage import (
    JUDGE_CALL_LIMIT, LEGACY_EVIDENCE_CONTRACT, PAIR_EVIDENCE_CONTRACT, PAIR_JUDGE_CALL_LIMIT,
)
from private_client_graph.research.exploratory_reference import ConsensusReference
from private_client_graph.research.inputs import ResearchInput
from private_client_graph.research.parallel_discovery_replay import worker_request
from private_client_graph.research.provider import ModelRequest, ModelResponse, TokenUsage, invoke_deepseek, request_messages
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.runner import execute
from private_client_graph.workbench import benchmark_v4 as workbench
from private_client_graph.workbench.api import create_app
from private_client_graph.workbench.benchmark_v4_comparison import compare_benchmark_v4_runs
from private_client_graph.workbench.execution_contracts import TaskBudget
from private_client_graph.workbench.run_inspection import read_run
from private_client_graph.workbench.parallel_discovery_inspection import project_parallel_discovery
from private_client_graph.workbench.run_planning import freeze_run, preview_run
from private_client_graph.workbench.supervisor import event
from private_client_graph.workbench.workspace_contracts import CreateExperiment, FreezeRun, RunConfiguration, RunDraft
from private_client_graph.workbench.workspaces import create_experiment

DIGEST = 'a' * 64
LEGACY_SCORING_DIGEST = '348fb75728cfbf2375bb2c69c5196da101288908d68867b4a1c553ca85d77efd'
FIRST = {'source_id': 'terms', 'supporting_text': 'The office is defined here.'}
SECOND = {'source_id': 'register', 'supporting_text': 'The steward is assigned here.'}


@pytest.fixture
def workload():
    roster = load_roster()
    records = defaultdict(dict)
    planned = []
    inputs = []
    for item in roster.inputs[:-1]:
        saved = SavedIdeal.model_validate({
            'condition': item.id,
            'truth': {
                'entities': [{'id': 'person', 'name': 'Tess', 'type': 'person'},
                             {'id': 'trust', 'name': 'Dale Trust', 'type': 'trust'}],
                'relationships': [{'source': 'person', 'type': 'trustee_of', 'target': 'trust',
                                   'approved_evidence': []}],
            },
            'source_approval': {'relationships': []},
            'ideal': {'relationships': []},
            'sufficient_evidence': [
                {'edge': ['Tess', 'trustee_of', 'Dale Trust'], 'joint_only': True,
                 'alternatives': [[FIRST, SECOND]]},
            ],
        })
        sources = [Source(id=part['source_id'], title=part['source_id'], text=part['supporting_text'])
                   for part in (FIRST, SECOND)]
        frozen = VerifiedCondition(saved, sources, DIGEST, DIGEST, {})
        planned.append(PlannedCondition(item.matter, frozen))
        records[item.matter][item.id] = frozen
        inputs.append(_template(item, sources, saved.truth.model_dump()))
    families = {matter: VerifiedFamily(matter, DIGEST, DIGEST, dict(conditions), {}, {}, set(), set())
                for matter, conditions in records.items()}

    u8_sources = [Source(id=f'doc_{index}', title=f'Test document {index}', text=f'Body {index}.')
                  for index in range(65)]
    accepted = [_candidate(f'Reference marker {index}', f'Person {index}', 'spouse_of',
                           source_id=f'doc_{index}', supporting_text=f'Body {index}.')
                for index in range(6)]
    state = build_canonical_state(accepted, sources=u8_sources)
    truth = {'entities': [item.model_dump() for item in state.entities], 'relationships': [
        {'source': item.source, 'type': item.type, 'target': item.target, 'approved_evidence': []}
        for item in state.relationships
    ]}
    inputs.append(_template(roster.inputs[-1], u8_sources, truth))
    reference = ConsensusReference(schema_version=1, kind='exploratory_ai_consensus', workload_id='test',
        source_file_sha256=DIGEST, cutoff='fixture', reviewer_count=10, majority=6,
        official_benchmark_eligible=False, limitations=[], reviewer_open_questions=[], relationships=[])
    return BenchmarkWorkload(roster, families, tuple(planned), reference, state, tuple(inputs))


def _template(item, sources, truth):
    return ResearchInput.model_validate({
        'sample_id': item.sample_id, 'case_id': item.matter, 'cohort': 'authored',
        'source': sources[0].text, 'sources': sources, 'truth': truth,
        'extraction': {'relationships': []}, 'sourced_extraction': {'relationships': []},
        'origin_hashes': {'sources': DIGEST, 'reference': DIGEST},
    })


def _candidate(source, target, predicate, *, source_id, supporting_text):
    return SourcedRelationshipCandidate.model_validate(dict(source_name=source, target_name=target,
        relationship_type=predicate, source_id=source_id, supporting_text=supporting_text))


def _qualified(*members):
    return SourcedExtractionResult(relationships=[
        _candidate('Tess', 'Dale Trust', 'trustee_of', **part) for part in members
    ])


def _consensus():
    return SourcedExtractionResult(relationships=[
        _candidate('Person 0', 'Reference marker 0', 'spouse_of', source_id='doc_0', supporting_text='Body 0.'),
        _candidate('Wrong', 'Pair', 'sibling_of', source_id='doc_0', supporting_text='Body 0.'),
    ])


def test_manifest_references_all_original_conditions_and_single_u8_input():
    roster = load_roster()
    public = json.loads(trusted_bytes('admissions/2026-11-24.json'))
    assert len(roster.inputs) == 35
    assert len({item.matter for item in roster.inputs}) == 20
    original = [(row['family'], condition) for row in public['families'] for condition in row['conditions']]
    assert [(item.matter, item.id) for item in roster.inputs[:-1]] == original
    assert {item.reference_methodology for item in roster.inputs[:-1]} == {'original_qualification'}
    u8 = roster.inputs[-1]
    assert (u8.matter, u8.id, u8.source_count, u8.reference_methodology) == (
        'U', 'u8', 65, 'consensus_adjudication',
    )
    assert roster.definition.consensus.source_file_sha256 == '6897368841e4ac84484783e109e3dd54ea587286322c382c15030465b977f6e1'
    assert roster.definition.consensus.reference_sha256 == 'eb5320f5627128472a5cae90337f22d3f8c88dc408164f0cf0ac03f0f46befca'


def test_bundled_workload_reads_all_frozen_inputs_without_custody():
    workload = load_workload(benchmark_v4.BUNDLED_WORKLOAD_PATH)
    assert [item.sample_id for item in workload.inputs] == [item.sample_id for item in workload.roster.inputs]
    assert [len(item.sources) for item in workload.inputs] == [item.source_count for item in workload.roster.inputs]
    assert len(workload.consensus_state.relationships) == 6
    assert benchmark_v4_scoring_identity(benchmark_v4_scoring_digest()) == LEGACY_SCORING_DIGEST


def test_bundled_workload_rejects_a_changed_qualified_manifest(tmp_path, monkeypatch):
    bundled = tmp_path / 'benchmark_v4_data'
    shutil.copytree(benchmark_v4.BUNDLED_WORKLOAD_PATH, bundled)
    monkeypatch.setattr(benchmark_v4, 'BUNDLED_WORKLOAD_PATH', bundled)
    manifest = bundled / 'families' / 'A' / 'manifest.json'
    manifest.write_bytes(manifest.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='A: bundled manifest differs from admission'):
        load_workload(bundled)


def test_graph_pool_uses_expected_edges_for_every_unavailable_input(workload):
    predictions = {'A0': _qualified(FIRST, SECOND),
                   'A1': _qualified(FIRST | {'source_id': 'unknown'}),
                   'A2': UnavailablePrediction('provider_failure'),
                   'B0': UnavailablePrediction('parse_failure'),
                   'B1': UnavailablePrediction('uncertain'),
                   'u8': _consensus()}
    result = evaluate_benchmark_v4(workload, predictions, observation_origin='offline_fixture', complete=True)
    assert result.summary.state == 'provisional'
    assert result.summary.combined.counts == GraphCounts(2, 1, 38)
    assert result.summary.combined.f1 == 4 / 43
    assert result.summary.combined.precision == 2 / 3
    assert result.summary.combined.recall == 2 / 40
    assert result.summary.combined.valid_graphs == 2
    assert result.summary.combined.without_graph == 33
    assert result.summary.combined.exact_graphs == 1
    assert result.summary.combined.outcomes == {'scored': 2, 'validation_failure': 1, 'provider_failure': 1,
        'parse_failure': 1, 'uncertain': 1, 'not_attempted': 29}
    assert result.summary.by_matter['U'].counts == GraphCounts(1, 1, 5)
    assert result.summary.qualified.counts == result.qualified.cohort.all_conditions == GraphCounts(1, 0, 33)
    assert result.qualified.cohort.complete_proofs == result.qualified.cohort.complete_joint_proofs == 1
    assert result.qualified.cohort.planned_proofs == result.qualified.cohort.planned_joint_proofs == 34
    assert result.consensus.planned_proofs == result.consensus.planned_joint_proofs == 0
    assert result.summary.consensus_evidence.matched_citations == 1
    assert result.summary.consensus_evidence.reference_citations == 6
    assert evaluate_benchmark_v4(workload, dict(reversed(list(predictions.items()))),
                                 observation_origin='offline_fixture').summary == result.summary


def test_missing_invalid_and_empty_u8_have_distinct_construction_outcomes(workload):
    result = evaluate_benchmark_v4(workload, {}, observation_origin='offline_fixture')
    assert result.summary.state == 'unmeasured' and result.summary.combined is None
    bad = _consensus().model_copy(deep=True)
    bad.relationships[0].supporting_text = 'Absent.'
    for prediction, expected in [
        (bad, 'validation_failure'), (UnavailablePrediction('provider_failure'), 'provider_failure'),
        (SourcedExtractionResult(relationships=[]), 'scored'),
    ]:
        result = evaluate_benchmark_v4(workload, {'u8': prediction}, observation_origin='offline_fixture')
        assert result.consensus.outcome == expected
        assert result.summary.consensus.counts == GraphCounts(0, 0, 6)
        assert result.summary.consensus_evidence.assessed is (expected == 'scored')
        assert result.summary.consensus.valid_graphs == int(expected == 'scored')


def test_u8_only_observation_keeps_formal_metrics_unmeasured(workload):
    mixed = evaluate_benchmark_v4(workload, {'u8': _consensus()}, observation_origin='offline_fixture')
    quality = report_evidence_quality(mixed.qualified, workload.qualified, {}, mixed=mixed.summary).quality
    assert (quality.planned_inputs, quality.observed_inputs) == (35, 1)
    assert (quality.qualified_inputs, quality.observed_qualified_inputs) == (34, 0)
    assert quality.state == 'provisional' and quality.combined_graph.f1 == 2 / 42
    assert quality.qualified_graph is None
    assert quality.complete_proof.targets == quality.joint_only_coverage.targets == 34
    assert quality.observed_proof_targets == quality.observed_joint_targets == 0
    assert quality.complete_proof.rate is None and quality.joint_only_coverage.mean is None
    assert mixed.summary.consensus_evidence.assessed


def test_v4_local_catalog_and_default_frozen_workbench_plan(tmp_path, monkeypatch, workload):
    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.setenv('PCG_RESEARCH_ARTIFACTS', str(tmp_path))
    monkeypatch.setattr(workbench, 'load_workload', lambda _: workload)
    monkeypatch.setattr('private_client_graph.workbench.run_planning.require_live',
        lambda _: TaskBudget(task_id='fake-task', label='Fixture', used=0, cap=35, remaining=35))
    app = create_app()
    client = TestClient(app, client=('127.0.0.1', 54321))
    url = '/api/research/v2/benchmark-v4'
    remote = TestClient(app, client=('192.0.2.2', 54321))
    assert remote.get(url).status_code == 403
    assert client.get(url).raise_for_status().headers['cache-control'] == 'no-store'
    for identity, quantity in [('A0', 1), ('u8', 6)]:
        response = client.get(f'{url}/inputs/{identity}')
        assert response.status_code == 200
        inspection = response.json()
        assert inspection['result'] is None
        assert len(inspection['benchmark']['expected']['relationships']) == quantity
    assert client.get(f'{url}/inputs/unknown').status_code == 404

    from private_client_graph.workbench.execution_api import create_execution_app
    execution = TestClient(create_execution_app(), client=('127.0.0.1', 54321))
    catalogue = execution.get('/api/research/v1/capabilities').raise_for_status().json()['agent_designs']
    assert [(row['id'], row['name']) for row in catalogue] == [
        ('extractor-v1', 'Hackathon Baseline'),
        ('extractor-v2', 'Evidence-Focused Extraction'),
        ('extractor-v1-generative-resolver', 'Extraction + Name Resolution'),
        ('parallel-discovery', 'Parallel Discovery'),
        ('reasoned-reconciliation', 'Reasoned Reconciliation'),
        ('hybrid-reconciliation', 'Hybrid Reconciliation'),
        ('bm25-hybrid-reconciliation', 'BM25 Hybrid Reconciliation'),
        ('dense-hybrid-reconciliation', 'Dense Hybrid Reconciliation'),
        ('lexical-dense-hybrid-reconciliation', 'Lexical–Dense Hybrid Reconciliation'),
        ('parallel-discovery-reflector', 'Parallel Discovery + Reflector'),
        ('parallel-discovery-reflector-evidence-recovery', 'Parallel Discovery + Reflector + Evidence Recovery'),
        ('parallel-discovery-reflector-evidence-completeness', 'Parallel Discovery + Reflector + Evidence Completeness'),
    ]
    assert all(row['description'] for row in catalogue)
    draft = workbench.default_benchmark_draft(tmp_path)
    configuration = draft.configuration.model_dump()
    for unavailable in ('collaborative-v1', 'extractor-v2-generative-resolver', ''):
        with pytest.raises(ValueError, match='Agent Design is unavailable'):
            RunConfiguration.model_validate({**configuration, 'agent_design_id': unavailable})
    with pytest.raises(ValueError, match='compatible verified extraction origin'):
        RunConfiguration.model_validate({
            **configuration, 'agent_design_id': 'extractor-v1-generative-resolver',
        })
    v2 = preview_run(RunConfiguration.model_validate({
        **configuration, 'agent_design_id': 'extractor-v2',
    }), tmp_path)
    assert v2.agent_design.name == 'Evidence-Focused Extraction' and v2.proposal.extractor_version == 'v2'
    parallel = preview_run(RunConfiguration.model_validate({
        **configuration, 'agent_design_id': 'parallel-discovery',
    }), tmp_path)
    assert parallel.agent_design.name == 'Parallel Discovery'
    assert parallel.planned_observations == 35
    assert parallel.invocation_cap == parallel.extraction_call_maximum == 70
    assert parallel.total_call_maximum == 70 + PAIR_JUDGE_CALL_LIMIT
    assert parallel.resolution_call_maximum == 0
    preview = preview_run(draft.configuration, tmp_path)
    assert preview.extraction_call_maximum == preview.planned_observations == 35
    assert preview.resolution_call_maximum == 0
    assert preview.evidence_call_maximum == PAIR_JUDGE_CALL_LIMIT
    assert preview.total_call_maximum == 35 + PAIR_JUDGE_CALL_LIMIT
    assert preview.maximum_cost_usd > 0
    with pytest.raises(ValueError, match='all 35'):
        preview_run(draft.configuration.model_copy(update={'input_ids': draft.configuration.input_ids[:-1]}), tmp_path)
    workspace = create_experiment(tmp_path, CreateExperiment(request_id='create', name='Test'), initial_draft=draft)
    cmd = FreezeRun(request_id='freeze', expected_revision=0)
    frozen = freeze_run(tmp_path, workspace.id, cmd)
    assert freeze_run(tmp_path, workspace.id, cmd) == frozen
    retained = read_run(tmp_path, workspace.id, frozen.id)
    assert retained.benchmark_v4.combined is None
    assert retained.benchmark_v4.state == 'unmeasured'
    assert retained.benchmark.cohort.planned_conditions == 34
    assert len(retained.observations[-1].sources) == 65
    assert retained.attempts == []
    assert retained.agent_design.id == 'extractor-v1'
    assert retained.agent_design.version == 1
    commitment = Bundle.open(tmp_path / frozen.id).plan.agent_design
    assert commitment.id == 'extractor-v1'
    assert commitment.prompt_hashes['sourced_extraction'] == (
        'd67afaeb19c26448a6779d9576800cc50ca399c634ad81a1a02b847be0a9dfae')


def test_parallel_discovery_replays_two_workers_into_one_scored_graph(tmp_path, monkeypatch, workload):
    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.setattr(benchmark_v4, 'load_workload', lambda _: workload)
    plan = RunPlan(benchmark_v4_sha256=workload.roster.sha256, inputs=list(workload.inputs),
        agent_design=get_agent_design('parallel-discovery').commit(), execution_mode='recorded',
        input_mode='fresh', fresh_extractions=1, max_calls=70, invocation_cap=70)
    bundle = Bundle.create(tmp_path / 'parallel', plan, task_ledger=tmp_path / 'ledger')

    assert execute(bundle, provider=_parallel_response)['stop_reason'] == 'matrix_complete'
    attempts = bundle.attempts()
    reopened = Bundle.open(bundle.path)
    verified = evaluate_retained_run(reopened, workload, attempts=attempts)

    assert len(attempts) == 70 and len(verified.results) == 35
    assert verified.evaluation.qualified.cohort.complete_proofs == 34
    assert verified.evaluation.qualified.cohort.complete_joint_proofs == 34
    assert verified.evaluation.summary.qualified.counts == GraphCounts(34, 0, 0)
    assert verified.predictions['A0'] == _qualified(SECOND, FIRST)
    slot = plan.planned_slots[0]
    inspection = project_parallel_discovery(
        slot.worker_attempt_ids, {row['attempt_id']: row for row in attempts},
        workload.inputs[0].sources, verified.results['A0'])
    assert [worker.role for worker in inspection.workers] == ['graph_worker', 'evidence_worker']
    assert [len(worker.payload.relationships) for worker in inspection.workers] == [1, 2]
    assert inspection.merge.duplicates_removed == 1
    assert inspection.merge.pair_seconds >= 0
    assert inspection.merge.attempt_ids == list(slot.worker_attempt_ids.values())
    assert {row.source_id for row in inspection.merge.retained_candidates} == {'terms', 'register'}

    tampered = next(row for row in attempts if row['attempt_id'] == slot.worker_attempt_ids['evidence_worker'])
    tampered['response']['payload']['relationships'].pop()
    with pytest.raises(ValueError, match='differs from its worker receipts'):
        evaluate_retained_run(reopened, workload, attempts=attempts)


    reopened.plan.agent_design.prompt_hashes['graph_worker'] = DIGEST
    with pytest.raises(ValueError, match='worker prompt differs'):
        require_frozen_plan(reopened, workload)


def _parallel_response(request: ModelRequest, **_) -> ModelResponse:
    assert request.stage in ('graph_worker', 'evidence_worker')
    if len(request.sources) == 65:
        parts = _consensus() if request.stage == 'graph_worker' else _qualified()
    else:
        parts = _qualified(FIRST) if request.stage == 'graph_worker' else _qualified(FIRST, SECOND)
    return ModelResponse(payload={**parts.model_dump(), 'findings': []},
        usage=TokenUsage(input_tokens=25, cached_tokens=5, output_tokens=10), returned_model='test-provider')


@pytest.mark.parametrize(('sealed_error', 'outcome', 'worker_status'), [
    ({'status': 'provider_error', 'error_type': 'TimeoutError'}, 'provider_failure', 'provider_error'),
    ({'status': 'completed', 'response': {'payload': {'relationships': []}}}, 'parse_failure', 'parse_error'),
    ({'status': 'completed', 'response': {'payload': {'relationships': [], 'findings': [{
        'source_name': 'Tess', 'relationship_type': 'trustee_of', 'target_name': 'Dale Trust',
        'kind': 'condition', 'explanation': 'The quotation is from a different Source.',
        'quotations': [{**FIRST, 'source_id': SECOND['source_id']}],
    }]}}}, 'parse_failure', 'parse_error'),
])
def test_parallel_retained_failures_visible_before_merge_publication(
        tmp_path, workload, sealed_error, outcome, worker_status):
    plan = RunPlan(benchmark_v4_sha256=workload.roster.sha256, inputs=list(workload.inputs),
        agent_design=get_agent_design('parallel-discovery').commit(), execution_mode='recorded',
        input_mode='fresh', fresh_extractions=1, max_calls=70, invocation_cap=70)
    bundle = Bundle.create(tmp_path / 'parallel', plan, task_ledger=tmp_path / 'ledger')
    slot = plan.planned_slots[0]
    requests = {identity: worker_request(role, workload.inputs[0], plan.settings).model_dump(mode='json')
                for role, identity in slot.worker_attempt_ids.items()}
    assert bundle.reserve_pair(requests)
    bundle.complete(slot.worker_attempt_ids['graph_worker'], {'status': 'completed',
        'response': {'payload': {'relationships': [], 'findings': []}}})
    bundle.complete(slot.worker_attempt_ids['evidence_worker'], sealed_error)
    retained = evaluate_retained_run(bundle, workload, attempts=bundle.attempts())
    assert retained.results == {}
    assert retained.evaluation.qualified.conditions['A0'].outcome == outcome
    inspection = project_parallel_discovery(slot.worker_attempt_ids,
        {row['attempt_id']: row for row in bundle.attempts()}, workload.inputs[0].sources, None)
    assert inspection.merge is None
    graph, evidence = inspection.workers
    assert graph.status == 'completed' and evidence.status == worker_status and evidence.failure_detail
    if evidence.payload is not None:
        assert evidence.payload.findings and 'verbatim quotation' in evidence.failure_detail


@pytest.mark.parametrize('extractor_version', ['v1', 'v2'])
def test_shared_runner_substitution_keeps_reference_out_of_requests(tmp_path, monkeypatch, workload, extractor_version):
    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    monkeypatch.setattr(benchmark_v4, 'load_workload', lambda _: workload)
    plan = RunPlan(benchmark_v4_sha256=workload.roster.sha256, inputs=list(workload.inputs),
        execution_mode='recorded', input_mode='fresh', fresh_extractions=1, max_calls=35, invocation_cap=35,
        extractor_version=extractor_version)
    bundle = Bundle.create(tmp_path / 'recorded', plan, task_ledger=tmp_path / 'ledger')
    requests: list[ModelRequest] = []

    def substitute(request: ModelRequest) -> ModelResponse:
        requests.append(request)
        extraction = _consensus() if len(request.sources or []) == 65 else _qualified(FIRST, SECOND)
        return ModelResponse(payload=extraction.model_dump())

    execute(bundle, provider=substitute)
    assert len(requests) == bundle.attempt_count == len(bundle.results()) == 35
    for request, sample in zip(requests, workload.inputs, strict=True):
        assert request == ModelRequest(stage='extraction', source=sample.source, sources=sample.sources,
                                       settings=plan.settings, extractor_version=extractor_version)
    reopened = Bundle.open(bundle.path)
    assert reopened.plan.extractor_version == extractor_version
    assert reopened.plan.agent_design.id == f'extractor-{extractor_version}'
    assert reopened.plan.agent_design.stages == ('extraction', 'canonical_graph')
    invalid = reopened.plan.model_dump(mode='json')
    invalid['agent_design']['implementation'] = 'changed-implementation'
    with pytest.raises(ValueError, match='Agent Design commitment'):
        RunPlan.model_validate(invalid)
    provenance = reopened.manifest['provenance']
    system_prompt = request_messages(requests[0])[0][1]
    assert provenance['prompts']['sourced_extraction'] == system_prompt
    assert provenance['prompt_hashes']['sourced_extraction'] == checksum(system_prompt.encode())
    assert provenance['benchmark_v4_scoring_sha256'] == benchmark_v4_scoring_digest() != LEGACY_SCORING_DIGEST
    assert provenance['extractor_version'] == extractor_version
    retained_attempts = reopened.attempts()
    retained = evaluate_retained_run(reopened, workload, attempts=retained_attempts)
    assert retained.evaluation.summary.scoring_sha256 == LEGACY_SCORING_DIGEST
    assert retained.evaluation.qualified.cohort.complete_proofs == 34
    assert retained.evaluation.summary.combined.counts.tp == 35
    assert retained.evaluation.summary.combined.counts.fp == 1
    first_receipt = retained_attempts[0]['request']
    if extractor_version == 'v1':
        assert 'extractor_version' not in first_receipt
        first_receipt['extractor_version'] = 'v2'
    else:
        assert first_receipt.pop('extractor_version') == 'v2'
    with pytest.raises(ValueError, match='request differs from its frozen inputs'):
        evaluate_retained_run(reopened, workload, attempts=retained_attempts)
    original_prompt_hash = provenance['prompt_hashes']['sourced_extraction']
    provenance['prompt_hashes']['sourced_extraction'] = '0' * 64
    with pytest.raises(ValueError, match='extraction prompt differs'):
        evaluate_retained_run(reopened, workload, attempts=reopened.attempts())
    provenance['prompt_hashes']['sourced_extraction'] = original_prompt_hash
    provenance['benchmark_v4_scoring_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='scorer differs'):
        evaluate_retained_run(reopened, workload, attempts=reopened.attempts())
    u8_wire_messages = json.dumps(request_messages(requests[-1]))
    assert 'Reference marker' not in u8_wire_messages
    assert 'reference_sha256' not in u8_wire_messages
    assert len(requests[-1].sources) == 65
    execute(bundle, provider=lambda _: pytest.fail('Completed attempts must be replayed without a provider'))
    assert len(bundle.results()) == 35


def test_frozen_private_inputs_reference_and_baseline_reproduction():
    location = os.getenv('PCG_V3_PRIVATE_BASELINE_CUSTODY')
    if not location:
        pytest.skip('Set PCG_V3_PRIVATE_BASELINE_CUSTODY for exact custody replay')
    custody = Path(location).resolve()
    loaded = load_workload(custody)
    u8 = loaded.roster.definition.consensus
    assert len(loaded.inputs[-1].sources) == 65
    assert len(loaded.consensus_state.relationships) == 6
    old = verify_first_live_baseline(custody / 'live-baseline-2026-11-24',
                                     custody / 'admissions-2026-11-24' / 'ADMISSIONS.json')
    assert loaded.qualified == old.planned
    for template in loaded.inputs:
        assert ResearchInput.model_validate_json(template.model_dump_json()) == template
    replay = evaluate_benchmark_v4(loaded, old.predictions, observation_origin='live')
    assert replay.qualified.cohort == old.protocol.cohort
    assert replay.qualified.cohort.all_condition_micro_f1 == 182 / 214
    assert replay.qualified.cohort.exact_graphs == 20
    assert replay.qualified.cohort.complete_proofs == 18
    assert replay.qualified.cohort.complete_joint_proofs == 0
    assert replay.summary.state == 'provisional' and replay.summary.consensus is None
    assert loaded.inputs[-1].origin_hashes == {'sources': u8.source_file_sha256, 'reference': u8.reference_sha256}
    assert checksum((custody / u8.release_id / 'sources.json').read_bytes()) == u8.source_file_sha256


def test_git_tracks_only_the_released_custody_files():
    tracked = map(Path, subprocess.check_output(['git', 'ls-files', '-z']).decode().split('\0'))
    custody_names = {'ADMISSIONS.json', 'REFERENCE-FREEZE.json', 'WORKBENCH-REFERENCE.json',
        'AGREEMENT-MATRIX.json', 'BLIND-COMMITMENTS.json', 'EVIDENCE-ADJUDICATED.json', 'MAJORITY-GRAPH.json'}
    release = load_roster().definition.consensus.release_id
    reference = '2026-11-27-u8-consensus'
    bundle = benchmark_v4.BUNDLED_WORKLOAD_PATH.relative_to(Path.cwd().resolve())
    custody_files = {path for path in tracked
                     if path.name in custody_names or release in path.parts or reference in path.parts}
    assert custody_files == {bundle / release / 'manifest.json', bundle / release / 'sources.json',
                             bundle / reference / 'REFERENCE-FREEZE.json',
                             bundle / reference / 'WORKBENCH-REFERENCE.json'}


def test_substituted_live_v4_run_replays_the_same_workbench_and_cli_summary(tmp_path, monkeypatch, workload, capsys):
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.research.summary import summarize
    from private_client_graph.workbench.execution_contracts import LiveApproval
    from private_client_graph.workbench.planning import live_budget, open_executable
    from private_client_graph.workbench.retained_inputs import load_retained_inputs
    from private_client_graph.workbench.approval import authorize

    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.setenv('PCG_RESEARCH_LIVE_ENABLED', '1')
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    monkeypatch.setattr(benchmark_v4, 'load_workload', lambda _: workload)
    monkeypatch.setattr(workbench, 'load_workload', lambda _: workload)
    monkeypatch.setattr('private_client_graph.research.semantic_evidence.reporting.load_workload', lambda _: workload)
    initialize_task(tmp_path, 'Substituted boundary test')
    draft = workbench.default_benchmark_draft(tmp_path)
    experiment = create_experiment(tmp_path, CreateExperiment(request_id='new', name='Tests'), initial_draft=draft)
    identity = experiment.id
    first = freeze_run(tmp_path, identity, FreezeRun(request_id='freeze', expected_revision=0))
    second = freeze_run(tmp_path, identity, FreezeRun(request_id='another', expected_revision=0))
    bundle, _ = open_executable(tmp_path, first.id)
    calls = []
    with pytest.raises(ValueError, match='approval'):
        execute(bundle, live=True, provider=lambda request: calls.append(request))
    assert calls == []

    authorize(bundle, first, LiveApproval(request_id='approve', plan_digest=first.digest,
        approved=True, task_id=first.task_id, expected_task_usage=0, expected_task_cap=0,
        task_cap=first.preview.proposal.task_call_cap),
        'http://localhost')
    bundle.authorization_id = 'approve'

    def stub(request):
        calls.append(request)
        index = len(calls)
        if index == 2:
            return ModelResponse(error_type='TestParseError')
        if index == 3:
            raise RuntimeError('Test provider failure')
        extraction = (_consensus() if len(request.sources) == 65 else _qualified(FIRST, SECOND))
        if index == 4:
            extraction.relationships[0].supporting_text = 'Absent.'
        return ModelResponse(payload=extraction.model_dump())

    execute(bundle, live=True, provider=stub)
    event(bundle, 'complete', 'Test outcome', 'approve')
    assert len(calls) == live_budget(tmp_path).used == 35
    retained = read_run(tmp_path, identity, first.id)
    assert retained.benchmark_v4.state == 'complete'
    assert retained.benchmark_v4.combined.counts == GraphCounts(32, 1, 8)
    assert retained.benchmark_v4.combined.without_graph == 3
    assert retained.benchmark.cohort.complete_proofs == 31
    assert retained.benchmark_v4.consensus_evidence.matched_citations == 1
    assert all(row['evaluation'] is None for row in bundle.results())
    assert [row.status for row in retained.observations[1:4]] == [
        'parse_failure', 'provider_failure', 'validation_failure',
    ]
    assert [len(row.sources) for row in retained.observations[1:4]] == [2, 2, 2]
    assert retained.benchmark_v4.model_dump(mode='json') == summarize(bundle)['benchmark_v4']
    from private_client_graph.research.cli import main as research_cli

    assert retained.quality.complete_proof.rate == 31 / 34
    assert retained.quality.joint_only_coverage.mean == 31 / 34
    assert retained.quality.expected_relationships == 34
    assert len(retained.benchmark.observations[0].proof_targets) == 1
    assert retained.benchmark.observations[0].proof_targets[0].best_alternative_coverage == 1
    research_cli(['inspect', str(bundle.path)])
    cli_json = json.loads(capsys.readouterr().out)
    assert cli_json['quality'] == retained.quality.model_dump(mode='json')
    assert cli_json['canonical_evaluation']['state'] == 'pending'
    assert 'joint_only_targets' not in cli_json
    research_cli(['inspect', str(bundle.path), '--include-proof-members'])
    private_json = json.loads(capsys.readouterr().out)
    assert private_json['quality'] == cli_json['quality']
    assert private_json['joint_only_targets'][0]['alternatives'][0]['matched'] == 2
    assert private_json['joint_only_targets'][1]['status'] == 'without_graph'
    assert not (bundle.path / 'summary.json').exists()
    research_cli(['summarize', str(bundle.path)])
    assert json.loads(capsys.readouterr().out) == cli_json
    assert not (bundle.path / 'summary.json').exists()

    research_cli(['benchmark-cost-result', str(bundle.path), '--substituted-provider'])
    cost_result = json.loads(capsys.readouterr().out)
    assert cost_result['run_id'] == first.id
    assert cost_result['provider'] == 'substituted'
    assert cost_result['qualified_f1'] == retained.benchmark_v4.qualified.f1
    assert cost_result['cost']['estimated_cost'] is None
    assert cost_result['cost']['unpriced_attempts'] == 35
    assert 'configuration' not in cost_result
    assert 'observations' not in cost_result

    from private_client_graph.research.artifacts import write_json_once
    from private_client_graph.workbench.benchmark_cost import read_ci_cost_results

    handoff = tmp_path / 'ci-benchmark-cost'
    handoff.mkdir(mode=0o700)
    path = handoff / f'{first.id}.json'
    write_json_once(path, cost_result)
    assert [result.model_dump(mode='json') for result in read_ci_cost_results(tmp_path)] == [cost_result]
    path.rename(handoff / f'{second.id}.json')
    with pytest.raises(ValueError, match='filename differs from its Run ID'):
        read_ci_cost_results(tmp_path)

    assert 'attempts' not in summarize(bundle)['operations']
    assert read_run(tmp_path, identity, first.id).benchmark_v4 == retained.benchmark_v4

    comparison = compare_benchmark_v4_runs(retained, read_run(tmp_path, identity, second.id))
    assert comparison.comparable_scope and comparison.matched_inputs == 35
    assert not comparison.unqualified_improvement_allowed
    assert comparison.benchmark_v4.left_quality == retained.quality
    assert comparison.benchmark_v4.quality_delta is None
    with pytest.raises(ValueError, match='stay in the private'):
        load_retained_inputs(tmp_path, identity, first.id)

    reservation = next((bundle.task_ledger / 'reservations').glob('*.json'))
    original = reservation.read_bytes()
    reservation.unlink()
    with pytest.raises(OSError):
        read_run(tmp_path, identity, first.id)
    reservation.write_bytes(original)
    assert read_run(tmp_path, identity, first.id).benchmark_v4 == retained.benchmark_v4

    with monkeypatch.context() as changed:
        changed.setattr('private_client_graph.research.benchmark_v4_run.benchmark_v4_scoring_digest',
                        lambda: 'b' * 64)
        with pytest.raises(ValueError, match='scorer differs'):
            read_run(tmp_path, identity, first.id)
    monkeypatch.delenv('PCG_BENCHMARK_V4_CUSTODY')
    with pytest.raises(ValueError, match='Benchmark v4 workload is unavailable'):
        read_run(tmp_path, identity, first.id)


@pytest.mark.parametrize('extractor_version', ['v1', 'v2'])
def test_paired_resolver_retains_input_lineage_and_resumes_without_repeating_attempts(
        tmp_path, monkeypatch, workload, extractor_version):
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.research.summary import summarize
    from private_client_graph.workbench.execution_contracts import LiveApproval
    from private_client_graph.workbench.planning import live_budget, open_executable
    from private_client_graph.workbench.workspace_contracts import CopyRunDraft, DraftUpdate
    from private_client_graph.workbench.run_planning import copy_run_draft
    from private_client_graph.workbench.workspaces import update_draft
    from private_client_graph.workbench.approval import authorize

    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.setenv('PCG_RESEARCH_LIVE_ENABLED', '1')
    monkeypatch.setattr(benchmark_v4, 'load_workload', lambda _: workload)
    monkeypatch.setattr(workbench, 'load_workload', lambda _: workload)
    initialize_task(tmp_path, 'Substituted pair')
    draft = workbench.default_benchmark_draft(tmp_path)
    draft.configuration = RunConfiguration.model_validate(
        dict(draft.configuration.model_dump(), agent_design_id=f'extractor-{extractor_version}'))
    workspace = create_experiment(tmp_path, CreateExperiment(request_id='new', name='Pair'), initial_draft=draft)
    identity = workspace.id
    first = freeze_run(tmp_path, identity, FreezeRun(request_id='first', expected_revision=0))
    second_config = dict(draft.configuration.model_dump(), input_mode='saved', resolver='generative',
                         retained_run_id=first.id, retained_experiment_id=identity, task_call_cap=70,
                         agent_design_id='extractor-v1-generative-resolver' if extractor_version == 'v1' else None)
    paired = RunConfiguration.model_validate(second_config)
    with pytest.raises(ValueError, match='completed Run'):
        preview_run(paired, tmp_path)

    def open_authorized(frozen, invocation, continuation=False):
        budget = live_budget(tmp_path)
        bundle, _ = open_executable(tmp_path, frozen.id)
        authorize(bundle, frozen, LiveApproval(request_id=invocation, plan_digest=frozen.digest,
            approved=True, task_id=frozen.task_id, expected_task_usage=budget.used, expected_task_cap=budget.cap,
            task_cap=frozen.preview.proposal.task_call_cap, continuation=continuation), 'http://localhost')
        bundle.authorization_id = invocation
        return bundle

    first_bundle = open_authorized(first, 'extract')
    if extractor_version == 'v2':
        from private_client_graph.research.cli import main
        from private_client_graph.workbench.supervisor import status
        monkeypatch.setenv('DEEPSEEK_API_KEY', 'substituted-test-key')

        def command_start(root, run_id, command, *, continuation, origin):
            assert (root, run_id, command.request_id, command.plan_digest) == (
                tmp_path, first.id, 'extract', first.digest)
            assert not continuation and origin == 'http://localhost'
            current = status(root, run_id)
            assert current.plan.preview.agent_design.id == 'extractor-v2'
            return current

        monkeypatch.setattr('private_client_graph.workbench.workspace_execution.start_run', command_start)
        with pytest.raises(ValueError, match='authorized --invocation'):
            main(['run', str(first_bundle.path), '--live'])
        main(['run', str(first_bundle.path), '--live', '--invocation', 'extract'])
    expected_requests, resolution_calls = [], []
    alias_input = _qualified(FIRST, SECOND)
    alias_input.relationships[0].source_name = 'T.'

    def extract(request):
        assert request.stage == 'extraction'
        expected_requests.append(request)
        index = len(expected_requests)
        if index == 2:
            return ModelResponse(error_type='SubstituteParseError')
        if index == 3:
            raise RuntimeError('Substitute provider error')
        if index == 4:
            prediction = SourcedExtractionResult(relationships=[])
        elif index == 1:
            prediction = alias_input
        else:
            prediction = _consensus() if len(request.sources) == 65 else _qualified(FIRST, SECOND)
        if index in (5, 6):
            prediction.relationships[0].source_id = 'unavailable-source'
        return ModelResponse(payload=prediction.model_dump())

    execute(first_bundle, live=True, provider=extract)
    event(first_bundle, 'complete', 'Substituted extraction finished', 'extract')
    assert len(expected_requests) == 35
    copied = copy_run_draft(tmp_path, identity, CopyRunDraft(request_id='copy', expected_revision=0, run_id=first.id))
    assert copied.configuration.resolver == 'none'
    assert copied.configuration.extractor_version == extractor_version
    opposite_version = 'v2' if extractor_version == 'v1' else 'v1'
    incompatible_id = 'extractor-v1-generative-resolver' if extractor_version == 'v2' else None
    with pytest.raises(ValueError, match='extractor version'):
        preview_run(RunConfiguration.model_validate(dict(second_config, extractor_version=opposite_version,
            agent_design_id=incompatible_id)), tmp_path)
    with pytest.raises(ValueError, match='matching live Extractor-only'):
        preview_run(RunConfiguration.model_validate(dict(second_config, temperature=0.4)), tmp_path)
    other = create_experiment(tmp_path, CreateExperiment(request_id='other', name='Other'), initial_draft=draft)
    with pytest.raises(ValueError, match='belong to this Experiment'):
        preview_run(RunConfiguration.model_validate(dict(second_config, retained_experiment_id=other.id)), tmp_path)
    with pytest.raises(ValueError, match='all 35'):
        preview_run(RunConfiguration.model_validate(dict(second_config, input_ids=list(reversed(paired.input_ids)))), tmp_path)

    updated = update_draft(tmp_path, identity, DraftUpdate(request_id='pair', expected_revision=1, configuration=paired))
    second = freeze_run(tmp_path, identity, FreezeRun(request_id='second', expected_revision=updated.revision))
    assert (second.preview.planned_observations, second.preview.extraction_call_maximum,
            second.preview.resolution_call_maximum) == (35, 0, 35)
    assert second.preview.eligible_resolution_inputs == 33
    assert read_run(tmp_path, identity, second.id).benchmark_v4.state == 'unmeasured'
    second_bundle = open_authorized(second, 'resolve')
    assert second_bundle.plan.inputs == first_bundle.plan.inputs
    lineage = second_bundle.plan.retained_input_lineage
    assert len(lineage.samples) == 33 and lineage.run_id == first.id
    assert lineage.samples[first_bundle.plan.planned_slots[0].sample_id].extraction_attempt_id.endswith('-extraction')

    first_snapshot = first_bundle.path / 'fresh_inputs' / f'{first_bundle.plan.planned_slots[0].sample_id}.json'
    original = first_snapshot.read_bytes()
    first_snapshot.write_bytes(original + b' ')
    with pytest.raises(ValueError, match='frozen lineage'):
        execute(second_bundle, live=True, provider=lambda _: pytest.fail('Candidate origin changed before dispatch'))
    first_snapshot.write_bytes(original)

    def resolve(request):
        assert request.stage == 'resolution'
        wire = request_messages(request)[1][1]
        assert 'Reference marker 5' not in wire and 'truth' not in json.loads(wire)
        resolution_calls.append(request)
        if len(resolution_calls) == 2:
            assert request.extraction.relationships == []
            raise KeyboardInterrupt
        if len(resolution_calls) == 1:
            edits = [{'candidate_index': 0, 'endpoint': 'source_name', 'name': 'Tess'}]
        elif len(resolution_calls) == 3:
            edits = [{'candidate_index': 99, 'endpoint': 'source_name', 'name': 'Tess'}]
        else:
            edits = []
        return ModelResponse(payload={'edits': edits})

    event(second_bundle, 'running', 'Substituted first invocation', 'resolve')
    with pytest.raises(KeyboardInterrupt):
        execute(second_bundle, live=True, provider=resolve)
    event(second_bundle, 'interrupted', 'Substituted worker interrupted', 'resolve')
    partial = read_run(tmp_path, identity, second.id)
    assert partial.benchmark_v4.state == 'provisional'
    assert partial.observations[3].status == 'uncertain'

    second_bundle, _ = open_executable(tmp_path, second.id)
    second_bundle.authorization_id = 'resolve'
    execute(second_bundle, live=True, provider=resolve)
    event(second_bundle, 'complete', 'Substituted resolution finished', 'continue')
    assert len(resolution_calls) == second_bundle.attempt_count == 33
    assert live_budget(tmp_path).used == 68
    assert len({attempt['attempt_id'] for attempt in second_bundle.attempts()}) == 33
    treatment = read_run(tmp_path, identity, second.id)
    control = read_run(tmp_path, identity, first.id)
    assert treatment.benchmark_v4.state == 'complete'
    assert [row.status for row in treatment.observations[:4]] == ['scored', 'parse_failure', 'provider_failure', 'uncertain']
    assert treatment.observations[0].result.sourced_extraction == _qualified(FIRST, SECOND)
    assert treatment.observations[4].status == 'parse_failure'
    assert treatment.observations[4].reason == 'Invalid resolver endpoint edits'
    assert treatment.observations[5].status == 'validation_failure'
    assert control.observations[3].status == 'scored' and control.observations[3].result.sourced_extraction.relationships == []
    assert treatment.benchmark.cohort.complete_proofs == control.benchmark.cohort.complete_proofs + 1
    assert treatment.benchmark_v4.consensus_evidence == control.benchmark_v4.consensus_evidence
    assert treatment.benchmark_v4.scoring_sha256 == control.benchmark_v4.scoring_sha256
    assert control.plan.preview.proposal.extractor_version == treatment.plan.preview.proposal.extractor_version == extractor_version
    assert control.provenance['prompt_hashes']['sourced_extraction'] == treatment.provenance['prompt_hashes']['sourced_extraction']
    assert treatment.pipeline_usage.incremental.attempts == 33
    assert treatment.pipeline_usage.inherited_extraction.attempts == 35
    assert treatment.pipeline_usage.full_pipeline.attempts == 68
    assert treatment.pipeline_usage.full_pipeline.provider_seconds is None
    comparison = compare_benchmark_v4_runs(control, treatment)
    assert comparison.matched_inputs == 35 and comparison.benchmark_v4.shared_extraction_run_id == first.id
    assert comparison.benchmark_v4.left_design.id == f'extractor-{extractor_version}'
    assert comparison.benchmark_v4.right_design.id == f'extractor-{extractor_version}-generative-resolver'
    assert treatment.agent_design.reuse_extraction_from == control.agent_design.id
    assert second_bundle.plan.agent_design.stages == ('extraction', 'resolution', 'canonical_graph')
    assert second_bundle.plan.agent_design.execution_modes == ('live',)
    assert summarize(second_bundle)['pipeline_usage'] == treatment.pipeline_usage.model_dump(mode='json')
    assert summarize(second_bundle)['benchmark_v4'] == treatment.benchmark_v4.model_dump(mode='json')
    assert all(result['evaluation'] is None for result in second_bundle.results())
    with pytest.raises(ValueError, match='matching live Extractor-only'):
        preview_run(RunConfiguration.model_validate(dict(second_config, retained_run_id=second.id)), tmp_path)


def test_retained_live_pair_evidence_quality_replays_exact_members(monkeypatch):
    from private_client_graph.research.summary import summarize

    custody = os.getenv('PCG_V3_PRIVATE_BASELINE_CUSTODY')
    extractor = os.getenv('PCG_V4_RETAINED_EXTRACTOR')
    resolver = os.getenv('PCG_V4_RETAINED_RESOLVER')
    if not (custody and extractor and resolver):
        pytest.skip('Set the private custody and both retained Run paths for exact replay')
    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', custody)
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)

    first, second = (summarize(Bundle.open(Path(path)), include_proof_members=True) for path in (extractor, resolver))
    assert second['pipeline_usage']['origin_run_id'] == first['run_id']
    coverages = []
    for report, false_positives in ((first, 10), (second, 12)):
        quality = report['quality']
        assert quality['version'] == 'deterministic_evidence_quality_v1'
        assert quality['state'] == 'complete' and quality['scoring_sha256']
        assert quality['combined_graph']['counts'] == {'tp': 111, 'fp': false_positives, 'fn': 8}
        assert quality['qualified_graph']['counts'] == {'tp': 105, 'fp': false_positives, 'fn': 8}
        assert quality['expected_relationships'] == 113
        assert quality['complete_proof'] == {'complete': 11, 'targets': 71, 'rate': 11 / 71}
        assert quality['joint_only_complete_proof'] == {'complete': 0, 'targets': 30, 'rate': 0.0}
        assert quality['joint_only_coverage'] == {'targets': 30, 'mean': 13 / 300}
        by_target = {(target['condition'], tuple(target['edge'])): target['coverage']
                     for target in report['joint_only_targets']}
        assert Counter(by_target.values()) == {0.0: 25, 0.5: 1, 0.2: 4}
        coverages.append(by_target)
        assert report['benchmark_v4']['consensus_evidence']['matched_citations'] == 4
        assert report['pipeline_usage']['full_pipeline']['estimated_cost'] is None
    assert coverages[0] == coverages[1]


def _full_evidence_fixture(template):
    """Build public substitutes with the production formal-target counts."""
    from dataclasses import replace

    qualified, inputs, predictions = [], [], {}
    target_number = 0
    for index, condition in enumerate(template.qualified):
        saved = condition.frozen.saved.model_dump(mode='json')
        truth = {'entities': [], 'relationships': []}
        proofs, approvals, sources, exact, semantic = [], [], [], [], []
        for _ in range(3 if index < 3 else 2):
            n = target_number
            target_number += 1
            parent, child = f'Parent {n}', f'Child {n}'
            truth['entities'].extend([{'id': name, 'name': name, 'type': 'person'} for name in (parent, child)])
            truth['relationships'].append({'source': parent, 'target': child, 'type': 'parent_of',
                                           'approved_evidence': []})
            joint = 1 <= n <= 30
            route = []
            for suffix, text in [
                ('note', f'{parent} is the parent of {child}.'),
                *([('register', f'The register lists {parent} as parent of {child}.')] if joint else []),
            ]:
                identifier = f'{n}-{suffix}'
                short = text.rstrip('.')
                sources.append(Source(id=identifier, title=identifier, text=text))
                route.append({'source_id': identifier, 'supporting_text': text})
                exact.append(_candidate(parent, child, 'parent_of', source_id=identifier, supporting_text=text))
                semantic.append(_candidate(parent, child, 'parent_of', source_id=identifier,
                    supporting_text=short if n < 2 and suffix == 'note' else text))
            if not joint:
                truth['relationships'][-1]['approved_evidence'] = [route[0]['supporting_text']]
                approvals.append({'source': parent, 'target': child, 'type': 'parent_of', 'approved_evidence': route})
            proofs.append({'edge': [parent, 'parent_of', child], 'joint_only': joint, 'alternatives': [route]})
        saved.update(truth=truth, source_approval={'relationships': approvals}, sufficient_evidence=proofs)
        qualified.append(PlannedCondition(condition.family, replace(condition.frozen,
            saved=SavedIdeal.model_validate(saved), sources=sources)))
        inputs.append(_template(template.roster.inputs[index], sources, truth))
        predictions[saved['condition']] = (SourcedExtractionResult(relationships=exact),
                                           SourcedExtractionResult(relationships=semantic))
    return replace(template, qualified=tuple(qualified), inputs=(*inputs, template.inputs[-1])), predictions


@pytest.mark.parametrize('judge_mode', ['exact', 'equivalent', 'invalid', 'legacy_limit', 'failed', 'interrupt', 'over_limit',
                                      'parallel', 'budget', 'rolling', 'rolling_stops', 'rolling_unpriced',
                                      'dense', 'lexical_dense'])
def test_workbench_authorization_runs_the_final_graph_and_evidence_pipeline(
        tmp_path, monkeypatch, workload, judge_mode, capsys):
    from private_client_graph.research import benchmark_v4_operations, provider
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.research.semantic_evidence import assessment
    from private_client_graph.research.semantic_evidence.reporting import report_run
    from private_client_graph.workbench import supervisor, worker
    from private_client_graph.workbench.execution_contracts import Command, LiveApproval
    from private_client_graph.workbench.planning import live_budget

    dense = judge_mode in ('dense', 'lexical_dense')
    parallel = judge_mode == 'parallel' or dense
    discovery_attempts = 70 if parallel else 35
    workload, predictions = _full_evidence_fixture(workload)
    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.setenv('PCG_RESEARCH_LIVE_ENABLED', '1')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'provider-free-fixture')
    monkeypatch.setattr(benchmark_v4, 'load_workload', lambda _: workload)
    monkeypatch.setattr(workbench, 'load_workload', lambda _: workload)
    monkeypatch.setattr(assessment, 'load_workload', lambda _: workload)
    monkeypatch.setattr('private_client_graph.research.semantic_evidence.reporting.load_workload', lambda _: workload)
    previous_prompt_digest = '8543833a9a172737e2d18800588b831efbf72b102cca56b60b62e0601e35ba47'
    if judge_mode in ('legacy_limit', 'interrupt'):
        # Simulate a Run frozen before the judge contract changed.
        from private_client_graph.workbench import run_planning
        evidence_stage = run_planning._evidence_stage
        legacy = {'derivation_version': None, 'judge_context_tokens': None}
        if judge_mode == 'legacy_limit':
            legacy.update(scorer=LEGACY_EVIDENCE_CONTRACT, judge_calls=JUDGE_CALL_LIMIT,
                          prompt_sha256=previous_prompt_digest, reliability_policy=None)
        monkeypatch.setattr(run_planning, '_evidence_stage',
                            lambda *args: evidence_stage(*args).model_copy(update=legacy))
    if judge_mode == 'over_limit':
        envelope = assessment._input_envelope
        monkeypatch.setattr(assessment, '_input_envelope',
            lambda prompt, item: 12_001 if item.packet.relationship[0] == 'Parent 0' else envelope(prompt, item))
    initialize_task(tmp_path, 'Unified evaluation on substituted providers')
    draft = workbench.default_benchmark_draft(tmp_path)
    if judge_mode == 'budget':
        draft = RunDraft(configuration=RunConfiguration.model_validate({
            **draft.configuration.model_dump(), 'judge_attempt_limit': 1,
        }))
    if parallel:
        configuration = RunConfiguration.model_validate({
            **draft.configuration.model_dump(), 'agent_design_id': 'parallel-discovery',
            **({'evaluation_mode': 'exact_only'} if dense else {}),
        })
        draft = RunDraft(configuration=configuration)
    workspace = create_experiment(tmp_path, CreateExperiment(request_id='new', name='Unified'), initial_draft=draft)
    if judge_mode.startswith('rolling'):
        from private_client_graph.research.rolling_funding import Funding

        funding = Funding(experiment_id=workspace.id, task_id=live_budget(tmp_path).task_id,
            observed_balance_usd='14', protected_usd='12',
            maximum_usd='0.40' if judge_mode == 'rolling_stops' else '2')
        (tmp_path / 'experiments' / workspace.id / 'rolling-funding.json').write_text(funding.model_dump_json())
    events, launches, extraction_calls, judge_calls = [], [], [], []

    def capture_launch(root, bundle, identity, invocation, lock):
        (root / '.active.json').write_text(json.dumps({'plan_id': identity}))
        launches.append((identity, invocation, os.dup(lock.fileno())))

    def capture_event(bundle, state, message, invocation):
        events.append((state, message, invocation))
        event(bundle, state, message, invocation)

    reconciliations = []

    def extract(request, **_):
        if dense and request.stage == 'reconciliation':
            from collections import defaultdict

            packet = request.retrieved_reconciliation
            assert packet is not None and packet.documentary_context.kind == 'retrieved_excerpts'
            reconciliations.append(request)
            claims = defaultdict(list)
            for rows in packet.workers.values():
                for item in rows.candidates:
                    candidate = item.candidate
                    claims[(candidate.source_name, candidate.relationship_type, candidate.target_name)].append(item)
            relationships = [{'relationship': {'source_name': source, 'relationship_type': kind,
                              'target_name': target}, 'anchor': rows[0].reference,
                              'evidence_refs': sorted({row.evidence_reference for row in rows if row.evidence_reference}),
                              'rationale': 'The verified documentary statements support this relationship.'}
                             for (source, kind, target), rows in claims.items()]
            return ModelResponse(payload={'relationships': relationships}, returned_model=request.settings.model,
                                 usage=TokenUsage(input_tokens=100, cached_tokens=0, output_tokens=20))
        extraction_calls.append(request)
        if len(request.sources) == 65:
            result = _consensus()
        else:
            index = next(i for i, sample in enumerate(workload.inputs) if sample.sources == request.sources)
            result = predictions[workload.roster.inputs[index].id][judge_mode != 'exact']
        if parallel:
            assert request.stage in ('graph_worker', 'evidence_worker')
            offset = 0 if request.stage == 'graph_worker' else 1
            payload = {'relationships': [row.model_dump() for row in result.relationships[offset::2]], 'findings': []}
        else:
            payload = result.model_dump()
        usage = (provider.TokenUsage() if judge_mode == 'rolling_unpriced' and len(extraction_calls) == 1
                else provider.TokenUsage(input_tokens=100, cached_tokens=0, output_tokens=20))
        return ModelResponse(payload=payload, returned_model=request.settings.model, usage=usage)

    def judge(_system, user, **_):
        packet = json.loads(user)
        judge_calls.append(packet)
        if judge_mode == 'failed' and len(judge_calls) == 1:
            raise ConnectionError('Substituted isolated provider failure')
        if judge_mode == 'interrupt' and len(judge_calls) == 1:
            raise KeyboardInterrupt
        pairs = packet['pairs']
        exact_pairs = packet['exact_context_pairs']
        occurrences = packet['occurrences']
        if 'context' in packet:
            pairs = [dict(zip(('member_id', 'quotation_id'), row)) for row in pairs]
            exact_pairs = [dict(zip(('member_id', 'quotation_id'), row)) for row in exact_pairs]
            occurrences = {quote: [{'id': row[0]} for row in rows] for quote, rows in occurrences.items()}
        judgment = {
            'decisions': [{**pair, 'verdict': 'Equivalent', 'reason': 'The same claim.',
                'material_differences': [], 'occurrences': [
                    {'id': occurrence['id'], 'basis': 'standalone', 'citations': []}
                    for occurrence in occurrences[pair['quotation_id']]]}
                for pair in pairs],
            'exact_context_reviews': [{**pair, 'flags': []} for pair in exact_pairs],
        }
        if judge_mode == 'legacy_limit':
            assert '1,000 characters' not in _system
        if judge_mode in ('invalid', 'legacy_limit') and packet['relationship'][0] == 'Parent 0':
            judgment['decisions'][0]['reason'] = 'x' * (401 if judge_mode == 'legacy_limit' else 1_001)
        if dense and len(judge_calls) == 1:
            decision = judgment['decisions'][0]
            decision.update(verdict='Not Equivalent', reason='The excerpt omits the material event.',
                material_differences=['The material event is missing.'])
            for occurrence in decision['occurrences']:
                occurrence['basis'] = 'insufficient'
        return ModelResponse(returned_model='deepseek-v4-pro',
            raw_response={'content': json.dumps(judgment), 'response_metadata': {'finish_reason': 'stop'}},
            usage=provider.TokenUsage(input_tokens=200, cached_tokens=0, output_tokens=40))

    monkeypatch.setattr(supervisor, '_launch_worker', capture_launch)
    monkeypatch.setattr(supervisor, 'event', capture_event)
    monkeypatch.setattr(worker, 'event', capture_event)
    monkeypatch.setattr('private_client_graph.workbench.index.rebuild_index', lambda *_: None)
    monkeypatch.setattr('private_client_graph.persistence.database.database_engine', lambda: None)
    monkeypatch.setattr(provider, 'invoke_deepseek', extract)
    monkeypatch.setattr(assessment, 'invoke_deepseek_json', judge)

    def create_and_approve(key, revision=0):
        frozen = freeze_run(tmp_path, workspace.id, FreezeRun(request_id=key, expected_revision=revision))
        budget = live_budget(tmp_path)
        command = Command(request_id=f'approve-{key}', plan_digest=frozen.digest)
        approval = LiveApproval(**command.model_dump(), approved=True, continuation=False,
            task_id=budget.task_id, expected_task_usage=budget.used, expected_task_cap=budget.cap,
            task_cap=frozen.preview.proposal.task_call_cap)
        if judge_mode == 'exact':
            from private_client_graph.workbench.approval import authorize
            from private_client_graph.workbench.planning import open_executable
            bundle, _ = open_executable(tmp_path, frozen.id)
            authorize(bundle, frozen, approval, 'http://localhost')
            # Simulate a fresh browser after grant publication and before command publication.
            command = command.model_copy(update={'request_id': 'recovered'})
            approval = approval.model_copy(update={
                'request_id': 'recovered', 'expected_task_cap': frozen.preview.proposal.task_call_cap,
            })
        assert supervisor.start(tmp_path, frozen.id, command, approval=approval,
                                origin='http://localhost').state == 'running'
        assert supervisor.start(tmp_path, frozen.id, command, approval=approval,
                                origin='http://localhost').state == 'running'
        return frozen

    def run_launched():
        identity, invocation, fd = launches.pop()
        try:
            monkeypatch.setattr(worker.os, 'getppid', lambda: 12345)
            worker.run(tmp_path, identity, invocation, 12345)
        finally:
            os.close(fd)

    if judge_mode == 'equivalent':
        evaluate_evidence = worker._evaluate_evidence

        def check_pending_bounds(root, bundle, invocation, should_stop):
            if not (root / 'semantic-evidence' / bundle.path.name / 'plan.json').exists():
                from private_client_graph.research.semantic_evidence.__main__ import main

                pending = report_run(root, bundle.path.name)
                assert pending['state'] == 'pending'
                assert pending['warnings'] == []
                assert pending['score_bounds']['proof_completion'] == {
                    'lower': 69 / 71, 'upper': 1.0, 'determinate': False}
                with monkeypatch.context() as scoped:
                    scoped.setattr('sys.argv', ['semantic-evidence', 'report', str(root), '--run-id', bundle.path.name])
                    main()
                assert json.loads(capsys.readouterr().out)['score_bounds'] == pending['score_bounds']
            return evaluate_evidence(root, bundle, invocation, should_stop)

        monkeypatch.setattr(worker, '_evaluate_evidence', check_pending_bounds)

    if judge_mode == 'budget':
        from private_client_graph.research.cli import main
        main(['plan-benchmark', str(tmp_path), workspace.id, '--request-id', 'first', '--expected-revision', '0'])
        cli_result = json.loads(capsys.readouterr().out)
        assert cli_result['preview']['proposal']['evaluation_mode'] == 'semantic'
        assert cli_result['preview']['judge_maximum_usd'] == '1.39468032'
    first = create_and_approve('first')
    if dense:
        import numpy as np
        from private_client_graph.research import dense_execution, dense_run, dense_verification
        from private_client_graph.research.benchmark_v4_discovery_origin import verify_discovery_origin
        from private_client_graph.research.dense_encoder import EncodedRows, EncoderStartup
        from private_client_graph.research.live_accounting import read_run_authorization
        from private_client_graph.workbench.workspace_contracts import DraftUpdate
        from private_client_graph.workbench.workspaces import save_draft

        class FixtureEncoder:
            environment = {'fixture': 'substituted-local-encoder'}
            startup = EncoderStartup(0, 0, 0)

            def token_lengths(self, texts):
                return tuple(len(text.split()) + 2 for text in texts)

            def encode(self, texts):
                rows = np.zeros((len(texts), 384), dtype=np.float32)
                rows[:, 0] = 1
                return EncodedRows(rows, 0, 0)

        encoder = FixtureEncoder()
        if judge_mode == 'lexical_dense':
            from private_client_graph.research import lexical_dense_execution, lexical_dense_run, lexical_dense_verification

            design_id = 'lexical-dense-hybrid-reconciliation'
            retrieval_run = lexical_dense_run
            verify_condition = lexical_dense_run.verify_lexical_dense_condition
            execution_module = lexical_dense_execution
            verification = lexical_dense_verification
            replay = verification.replay_lexical_dense_run
            fresh = 'require_fresh_lexical_dense_replay'
        else:
            design_id = 'dense-hybrid-reconciliation'
            retrieval_run = dense_run
            verify_condition = dense_run.verify_dense_condition
            execution_module = dense_execution
            verification = dense_verification
            replay = verification.replay_dense_run
            fresh = 'require_fresh_dense_replay'
        monkeypatch.setattr(retrieval_run, 'trusted_encoder', lambda: encoder)
        monkeypatch.setattr(execution_module, 'trusted_encoder', lambda: encoder)
        # Substitute process isolation, retaining the complete exact replay and approval checks.
        monkeypatch.setattr(verification, 'load_workload', lambda _: workload)
        monkeypatch.setattr(verification, fresh, replay)
        run_launched()
        assert len(extraction_calls) == 70 and not judge_calls
        par = read_run(tmp_path, workspace.id, first.id)
        assert par.lifecycle == 'complete'
        proposal = draft.configuration.model_dump()
        revision = 0
        for arm in ('A', 'B'):
            if arm == 'B':
                saved = save_draft(tmp_path, workspace.id, DraftUpdate(request_id='new-parent-B',
                    expected_revision=revision, configuration=RunConfiguration.model_validate(proposal)))
                revision = saved.revision
                first = create_and_approve('parent-B', revision)
                run_launched()
            configuration = RunConfiguration.model_validate({**proposal, 'agent_design_id': design_id,
                'input_mode': 'saved', 'retained_experiment_id': workspace.id, 'retained_run_id': first.id,
                'evaluation_mode': 'semantic', 'judge_attempt_limit': 3 if arm == 'A' else 0})
            saved = save_draft(tmp_path, workspace.id, DraftUpdate(request_id=f'dense-draft-{arm}',
                expected_revision=revision, configuration=configuration))
            revision = saved.revision
            if judge_mode == 'lexical_dense' and arm == 'A':
                from private_client_graph.workbench.run_planning import preview_run

                preview_timing = {}
                default = configuration.model_copy(update={'judge_attempt_limit': None})
                assert preview_run(default, tmp_path, retrieval_profile=preview_timing).evidence_call_maximum == 192
                assert preview_timing['phase'] == 'preview' and preview_timing['matrix_builds'] == 35
            frozen = create_and_approve(f'dense-{arm}', revision)
            bundle = Bundle.open(tmp_path / frozen.id)
            assert len(bundle.plan.retrieval.conditions) == 35
            assert bundle.plan.maximum_attempts == frozen.preview.reconciliation_call_maximum == 35
            manifest = json.loads((bundle.path / 'manifest.json').read_text())
            assert manifest['plan']['retrieval']['conditions']['v4_u8']['receipt']['embeddings_sha256']
            grant = read_run_authorization(bundle, f'approve-dense-{arm}')
            assert grant['graph_attempt_cap'] == 35
            assert grant['judge_attempt_cap'] == (3 if arm == 'A' else 0)
            assert grant['replay_gate_digest'] == verification.replay_commitment(bundle, bundle.plan.retrieval)
            if arm == 'A':
                assert not reconciliations
                retrieval = bundle.plan.retrieval
                origin = verify_discovery_origin(bundle, workload)
                condition = 'v4_u8'
                row = retrieval.conditions[condition]
                receipt = row.receipt.model_copy(update={'embeddings_sha256': '0' * 64})
                forged = row.model_copy(update={'receipt': receipt, 'receipt_sha256': receipt.digest})
                altered = retrieval.model_copy(update={'conditions': {**retrieval.conditions, condition: forged}})
                with pytest.raises(ValueError, match='differs from independent derivation'):
                    verify_condition(altered, bundle.path.name, condition,
                        origin.lineage.conditions[condition], origin.packets[f'{condition}_fresh_01'], bundle.plan.settings)
            run_launched()
            report = report_run(tmp_path, frozen.id)
            assert report['state'] == 'complete'
            assert report['operations']['reserved_attempts'] == (3 if arm == 'A' else 0)
            assert len(judge_calls) == 3
            detail = read_run(tmp_path, workspace.id, frozen.id)
            assert len(detail.observations) == 35 and detail.lifecycle == 'complete'
            assert detail.benchmark_v4.consensus.inputs == 1
            if judge_mode == 'lexical_dense' and arm == 'A':
                from private_client_graph.research.digests import value_digest
                from private_client_graph.research.retrieval_diagnostics import diagnose_condition

                report = diagnose_condition(bundle, workload, 'v4_u8')
                assert report['rankings']
                ranks = [(row['query_id'], [(hit['interval'], hit['score']) for hit in row['hits']])
                         for row in report['rankings']]
                assert value_digest(ranks) == report['receipt']['rankings_sha256']
        assert len(extraction_calls) == 140 and len(reconciliations) == 70
        if judge_mode == 'lexical_dense':
            from private_client_graph.research.live_accounting import task_state

            tampered = create_and_approve('tampered-after-approval', revision)
            bundle = Bundle.open(tmp_path / tampered.id)
            task_before = task_state(bundle.task_ledger)
            encode = encoder.encode

            def changed_rows(texts):
                rows = encode(texts)
                rows.vectors[:, 0] = 0
                rows.vectors[:, 1] = 1
                return rows

            # Preserve agent, package and runtime identity. Replace native results at worker dispatch.
            with monkeypatch.context() as scoped:
                scoped.setattr(encoder, 'encode', changed_rows)
                run_launched()
            assert events[-1][0] == 'failed'
            assert bundle.attempt_count == 0 and task_state(bundle.task_ledger) == task_before
            assert len(extraction_calls) == 140 and len(reconciliations) == 70 and len(judge_calls) == 3
        if judge_mode == 'dense':
            import shlex
            import sys
            from private_client_graph.workbench.run_inspection import read_available_runs

            monkeypatch.setattr(encoder, 'environment', {'fixture': 'different-runtime'})
            monkeypatch.delenv('PCG_HISTORICAL_RETRIEVAL_CHECKOUT', raising=False)
            monkeypatch.delenv('PCG_HISTORICAL_RETRIEVAL_PYTHON', raising=False)
            with pytest.raises(ValueError, match='Exact historical retrieval replay is unavailable'):
                read_run(tmp_path, workspace.id, frozen.id)
            assert first.id in {run.id for run in read_available_runs(tmp_path, workspace.id)}

            # Substitute only the external archived verifier process.
            legacy_detail = tmp_path / 'legacy-detail.json'
            legacy_detail.write_text(detail.model_dump_json())
            interpreter = tmp_path / 'legacy-python'
            probe = 'import os; assert "DEEPSEEK_API_KEY" not in os.environ'
            interpreter.write_text(
                f'#!/bin/sh\n{shlex.quote(sys.executable)} -c {shlex.quote(probe)} || exit 2\n'
                f'exec cat {shlex.quote(str(legacy_detail))}\n')
            interpreter.chmod(0o700)
            monkeypatch.setenv('PCG_HISTORICAL_RETRIEVAL_CHECKOUT', str(tmp_path))
            monkeypatch.setenv('PCG_HISTORICAL_RETRIEVAL_PYTHON', str(interpreter))
            legacy = read_run(tmp_path, workspace.id, frozen.id)
            assert legacy.id == frozen.id
            assert legacy.benchmark_v4 == detail.benchmark_v4
            assert legacy.artifact_digest == detail.artifact_digest
        return
    if judge_mode == 'interrupt':
        with pytest.raises(KeyboardInterrupt):
            run_launched()
        assert supervisor.status(tmp_path, first.id).state == 'interrupted'
        pending_report = report_run(tmp_path, first.id)
        assert pending_report['state'] == 'pending'
        assert pending_report['operations']['reserved_attempts'] == 1
        assert pending_report['operations']['completed_attempts'] == 0
        from private_client_graph.workbench.workspace_execution import start_run
        command = Command(request_id='resume', plan_digest=first.digest)
        with pytest.raises(ValueError, match='uses the original approval'):
            supervisor.start(tmp_path, first.id, command, continuation=True, origin='http://localhost')
        assert start_run(tmp_path, first.id, command, continuation=True, origin='http://localhost').state == 'running'
    run_launched()
    result = report_run(tmp_path, first.id)
    detail = read_run(tmp_path, workspace.id, first.id)
    assert len(extraction_calls) == len(detail.attempts) == discovery_attempts
    if judge_mode.startswith('rolling'):
        from decimal import Decimal

        from private_client_graph.research.rolling_funding import _retained_charge

        assert first.preview.maximum_cost_usd > 200
        bundle = Bundle.open(tmp_path / first.id)
        settlements = list((bundle.task_ledger / 'rolling-settlements').glob('*.json'))
        if judge_mode == 'rolling_stops':
            assert detail.lifecycle == 'stopped'
            assert 'Rolling USD ceiling' in detail.execution_message
            assert len(settlements) == 35
            assert not judge_calls
            return
        if judge_mode == 'rolling_unpriced':
            assert len(settlements) == 37
            unpriced = next(row for row in bundle.attempts() if row['request'].get('stage') != 'evidence_equivalence')
            shared = bundle.task_ledger / 'reservations' / f"{bundle.manifest['experiment_id']}-{unpriced['attempt_id']}.json"
            reservation = json.loads(shared.read_text())
            assert _retained_charge(bundle, reservation) == Decimal(reservation['funding_maximum_usd'])
        else:
            assert len(settlements) == 38
    if judge_mode == 'budget':
        assert first.preview.evidence_call_maximum == 1
        assert result['evaluator']['prompt_sha256'] == 'cc36c5937a6a77dfe17d7b28e4f05771998e25f69bd4733e407e72959c1a5f1b'
        assert first.preview.judge_maximum_usd == '1.39468032'
        assert first.preview.graph_maximum_usd == '11.268096'
        assert not judge_calls
        assert detail.benchmark_v4.state == 'complete'
        assert result['state'] == 'pending'
        assert 'requires 3' in result['evaluation_hold']['reason']
        assert result['score_bounds']['proof_completion']['determinate'] is False
        assert live_budget(tmp_path).used == discovery_attempts
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from private_client_graph.workbench import judging_recovery
        monkeypatch.setenv('PCG_RESEARCH_ARTIFACTS', str(tmp_path))
        from private_client_graph.workbench.execution_api import mount_execution
        from private_client_graph.workbench.workspace_execution import mount_workspace_commands

        monkeypatch.setattr(judging_recovery, '_launch_worker', capture_launch)
        app = FastAPI()
        mount_execution(app, tmp_path)
        mount_workspace_commands(app, tmp_path)
        client = TestClient(app, base_url='http://localhost')
        path = f'/api/research/v2/experiments/{workspace.id}/runs/{first.id}/additional-judging'
        headers = {'origin': 'http://localhost'}
        reviewed = client.post(f'{path}/review', json={}, headers=headers)
        assert reviewed.status_code == 200, reviewed.text
        review = reviewed.json()
        assert review['remaining_attempts'] == 3
        assert review['maximum_usd'] == '4.18404096'
        assert not judge_calls and not launches
        approval = {'approved': True, 'request_id': 'reviewed-additional', 'plan_digest': review['plan_digest']}
        assert client.post(f'{path}/authorize-and-start', json=approval).status_code == 403
        assert client.post(f'{path}/authorize-and-start',
                           json={**approval, 'plan_digest': '0' * 64}, headers=headers).status_code == 409
        assert not launches
        for _ in range(2):
            response = client.post(f'{path}/authorize-and-start', json=approval, headers=headers)
            assert response.status_code == 200, response.text
        assert len(launches) == 1
        stopped = client.post(f'{path.removesuffix("/additional-judging")}/stop',
                              json={'request_id': 'pause-judging', 'plan_digest': first.digest}, headers=headers)
        assert stopped.status_code == 200, stopped.text
        run_launched()
        assert not judge_calls
        resumed = client.post(f'{path}/authorize-and-start',
                              json={**approval, 'request_id': 'resume-judging'}, headers=headers)
        assert resumed.status_code == 200, resumed.text
        run_launched()
        assert len(extraction_calls) == discovery_attempts and len(judge_calls) == 3
        assert live_budget(tmp_path).used == discovery_attempts
        assert report_run(tmp_path, first.id)['state'] == 'complete'
        assert read_run(tmp_path, workspace.id, first.id).lifecycle == 'complete'
        return
    assert len(judge_calls) == {'exact': 0, 'over_limit': 2, 'legacy_limit': 2}.get(judge_mode, 3)
    assert live_budget(tmp_path).used == discovery_attempts + len(judge_calls)
    assert len(list((tmp_path / first.id / 'authorizations').glob('*.json'))) == 1
    assert detail.pipeline_usage.full_pipeline.attempts == discovery_attempts + len(judge_calls)
    assert detail.pipeline_usage.evidence_assessment.attempts == len(judge_calls)
    assert result['operations']['completed_attempts'] == len(judge_calls) - (judge_mode == 'interrupt')
    assert any('Assessing evidence equivalence' in message for _, message, _ in events)
    if judge_mode == 'interrupt':
        assert result['state'] == 'complete_with_failures'
        assert detail.lifecycle == 'complete'
        assert 'evaluation warnings' in detail.execution_message
        assert any(warning['status'] == 'interrupted' for warning in result['warnings'])
        assert detail.pipeline_usage.full_pipeline.unpriced_attempts == 1
    elif judge_mode == 'over_limit':
        assert result['state'] == 'complete_with_failures'
        assert detail.lifecycle == 'complete'
        assert any(target['status'] == 'request_over_limit' for target in result['targets'])
        assert result['target_summary']['proof_completion']['count'] == 70
    elif judge_mode in ('failed', 'invalid', 'legacy_limit'):
        assert result['state'] == 'complete_with_failures'
        assert detail.lifecycle == 'complete'
        assert 'evaluation warnings' in detail.execution_message
        if judge_mode in ('invalid', 'legacy_limit'):
            if judge_mode == 'legacy_limit':
                assert result['evaluator']['prompt_sha256'] == previous_prompt_digest
            target = next(target for target in result['targets'] if target['edge'][0] == 'Parent 0')
            assert target['status'] == 'invalid_judgment'
            assert target['semantic_members'] == []
            assert result['target_summary']['proof_completion']['count'] == 70
        else:
            assert detail.pipeline_usage.full_pipeline.unpriced_attempts == 1
            assert result['target_summary']['proof_completion']['count'] == 70
            assert any(warning['status'] == 'provider_failed' for warning in result['warnings'])
    else:
        assert detail.lifecycle == result['state'] == 'complete'
        assert result['target_summary']['proof_completion']['count'] == 71
        assert result['target_summary']['multi_source_evidence_coverage']['mean'] == 1
        assert result['target_summary']['evidence_support']['count'] == 71
        assert result['graph_f1']['f1'] == result['evidence_adjusted_f1']['f1'] == 1
        expected_judge_cost = len(judge_calls) * (200 * 1.32 + 40 * 3.96) / 1_000_000
        expected_agent_cost = discovery_attempts * (100 * .30 + 20 * 1.20) / 1_000_000
        from private_client_graph.research.summary import summarize
        operations = summarize(Bundle.open(tmp_path / first.id))['operations']
        assert operations['valid_attempts'] == operations['paid_attempts'] == discovery_attempts + len(judge_calls)
        if judge_mode == 'rolling_unpriced':
            assert detail.pipeline_usage.full_pipeline.estimated_cost is None
            assert detail.pipeline_usage.full_pipeline.unpriced_attempts == 1
            assert operations['estimated_spend'] is None
        else:
            assert detail.pipeline_usage.full_pipeline.estimated_cost == pytest.approx(expected_agent_cost + expected_judge_cost)
            assert operations['estimated_spend'] == pytest.approx(expected_agent_cost + expected_judge_cost)
    if parallel:
        usage = detail.pipeline_usage
        assert len(detail.observations) == 35
        assert all(observation.parallel_discovery.merge for observation in detail.observations)
        assert usage.discovery.attempts == 70 and usage.discovery.tokens.input_tokens == 70 * 100
        assert usage.parallel_pair_seconds == pytest.approx(
            sum(item.parallel_discovery.pair_seconds for item in detail.observations))
        assert usage.discovery.provider_seconds == pytest.approx(sum(row['provider_seconds'] for row in detail.attempts))

        # Unknown judge usage affects combined totals while discovery remains fully measured.
        unknown_judge = {'attempt_id': 'evidence-unknown', 'request': {'stage': 'evidence_equivalence'}}
        monkeypatch.setattr(benchmark_v4_operations, 'accounted_run_attempts',
            lambda _: ([*detail.attempts, unknown_judge], ['Unverified judge usage']))
        bundle = Bundle.open(tmp_path / first.id)
        verified = evaluate_retained_run(bundle, workload, attempts=detail.attempts)
        separate = benchmark_v4_operations.benchmark_v4_operations(
            verified, detail.attempts, bundle.plan.pricing, live=True, bundle=bundle)
        assert separate.discovery.estimated_cost is not None and separate.discovery.tokens.input_tokens == 70 * 100
        assert separate.evidence_assessment.attempts == 1
        assert separate.full_pipeline.tokens.input_tokens is None

    if judge_mode == 'equivalent':
        from private_client_graph.workbench.workspace_contracts import DraftUpdate
        from private_client_graph.workbench.workspaces import update_draft
        configuration = workspace.draft.configuration.model_copy(update={
            'agent_design_id': 'extractor-v2', 'extractor_version': 'v2'})
        draft = update_draft(tmp_path, workspace.id, DraftUpdate(request_id='v2', expected_revision=0,
                                                               configuration=configuration))
        second = create_and_approve('second', draft.revision)
        run_launched()
        summary = report_run(tmp_path, second.id)
        assert summary['state'] == 'complete'
        assert summary['target_summary'] == result['target_summary']
        assert len(judge_calls) == 3
        assert live_budget(tmp_path).used == 73
        assert result['evaluator']['version'] == PAIR_EVIDENCE_CONTRACT
        _check_supplementary_cli(tmp_path, first.id, result, monkeypatch, capsys)
    elif judge_mode == 'legacy_limit':
        _check_supplementary_cli(tmp_path, first.id, result, monkeypatch, capsys, historical=True)


def _check_supplementary_cli(root, run_id, original, monkeypatch, capsys, *, historical=False):
    import sys
    from private_client_graph.research.semantic_evidence.__main__ import main

    def cli(*args):
        capsys.readouterr()
        monkeypatch.setattr(sys, 'argv', ['semantic_evidence', *args])
        main()
        return capsys.readouterr().out

    cli('initialize-task', str(root))
    plan_args = ('plan', str(root), run_id, '--peak-rates', '1.32', '3.96', '--task-call-ceiling', '3')
    if historical:
        with pytest.raises(ValueError, match='committed v1 assessment'):
            cli(*plan_args, '--historical-plan-sha256', '0' * 64)
        plan_args += ('--historical-plan-sha256', original['plan_sha256'])
    approval = json.loads(cli(*plan_args))
    assert approval['maximum_paid_attempts'] == 3
    if not historical:
        cli('run', approval['directory'], '--approve-plan-sha256', approval['plan_sha256'],
            '--approval-reference', 'provider-free fixture', '--verified-peak-rates', '1.32', '3.96')
    supplemental = json.loads(cli('report', str(root), '--run-id', run_id, '--supplementary'))
    assert supplemental['evaluator'] == {**original['evaluator'], 'version': PAIR_EVIDENCE_CONTRACT}
    assert supplemental['deterministic_baseline'] == original['deterministic_baseline']
    if historical:
        assert supplemental['state'] == 'pending' and supplemental['operations']['reserved_attempts'] == 0
    else:
        assert supplemental['target_summary'] == original['target_summary']
        assert supplemental['operations']['completed_attempts'] == 3
    assert json.loads(cli('report', str(root), '--run-id', run_id)) == json.loads(json.dumps(original))


@pytest.mark.parametrize(('design_id', 'version'), [
    ('reasoned-reconciliation', 1), ('hybrid-reconciliation', 1), ('parallel-discovery-reflector', 2),
])
def test_review_designs_are_retained_only_and_selectable(workload, design_id, version):
    from private_client_graph.research.agent_designs import agent_design_catalogue

    design = next(label for label in agent_design_catalogue() if label.id == design_id)
    assert (design.version, design.reuse_extraction_from) == (version, 'parallel-discovery')
    data = {
        'agent_design_id': design.id,
        'benchmark_v4_sha256': workload.roster.sha256,
        'input_ids': [item.sample_id for item in workload.inputs],
    }
    with pytest.raises(ValueError, match='verified'):
        RunConfiguration.model_validate(data)
    config = RunConfiguration.model_validate({
        **data, 'retained_run_id': '1' * 32, 'retained_experiment_id': '2' * 32,
    })
    assert (config.input_mode, config.execution_mode, config.resolver) == ('saved', 'live', 'none')


def test_hybrid_registry_pins_the_refined_contract_and_has_its_own_entry_point():
    from private_client_graph.extraction.final_supported_relationships import (
        FINAL_SUPPORTED_PROMPT, FinalSupportedResponse, final_supported_prompt_for_commitment,
    )
    from private_client_graph.research.agent_designs import get_agent_design
    from private_client_graph.research.retained_inputs import value_digest

    discovery, reasoned, hybrid = [get_agent_design(identity, selectable_only=True) for identity in (
        'parallel-discovery', 'reasoned-reconciliation', 'hybrid-reconciliation')]
    assert len({item.entry_point for item in (discovery, reasoned, hybrid)}) == 3
    assert hybrid.label.description == ('Independent Graph and Evidence Workers followed by '
        'LLM-supported relationship selection and deterministic candidate accounting.')
    current = hybrid.commit()
    assert final_supported_prompt_for_commitment(current.prompt_hashes['reconciliation']) == FINAL_SUPPORTED_PROMPT
    original = 'b911e681b8f109534079ca60eb25a65684f4aa4775105f2d025e4ce953b726bd'
    historic = current.model_copy(update={'prompt_hashes': {**current.prompt_hashes, 'reconciliation': original}})
    assert hybrid.matches_commitment(historic)
    assert not hybrid.matches_commitment(historic.model_copy(update={'implementation': 'unexpected'}))
    assert not hybrid.matches_commitment(current.model_copy(update={
        'prompt_hashes': {**current.prompt_hashes, 'reconciliation': 'f' * 64},
    }))
    assert 'Check the exact relationship of every unresolved anchor individually' in FINAL_SUPPORTED_PROMPT
    assert 'pool its supporting references' in FINAL_SUPPORTED_PROMPT
    assert hybrid.response_schema_sha256 == value_digest(FinalSupportedResponse.model_json_schema())
    assert reasoned.response_schema_sha256 is None


@pytest.mark.parametrize('design_id', [
    'reasoned-reconciliation', 'hybrid-reconciliation', 'parallel-discovery-reflector', 'bm25-hybrid-reconciliation',
])
def test_retained_review_replays_parent_and_publishes_only_verified_decisions(tmp_path, monkeypatch, workload,
                                                                           design_id):
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.workbench.approval import authorize
    from private_client_graph.workbench.execution_contracts import LiveApproval
    from private_client_graph.workbench.planning import live_budget, open_executable
    from private_client_graph.workbench.workspace_contracts import DraftUpdate
    from private_client_graph.workbench.workspaces import save_draft

    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.setenv('PCG_RESEARCH_LIVE_ENABLED', '1')
    monkeypatch.setattr(benchmark_v4, 'load_workload', lambda _: workload)
    monkeypatch.setattr(workbench, 'load_workload', lambda _: workload)
    initialize_task(tmp_path, 'Reasoned Reconciliation test')
    settings = workbench.default_benchmark_draft(tmp_path).configuration.model_dump()
    config = RunConfiguration.model_validate({**settings, 'agent_design_id': 'parallel-discovery'})
    workspace = create_experiment(tmp_path, CreateExperiment(request_id='new', name='Repeated inputs'),
                                  initial_draft=RunDraft(configuration=config))
    parent = freeze_run(tmp_path, workspace.id, FreezeRun(request_id='parent', expected_revision=0))

    def approved(plan, invocation):
        budget = live_budget(tmp_path)
        bundle, _ = open_executable(tmp_path, plan.id)
        authorize(bundle, plan, LiveApproval(request_id=invocation, plan_digest=plan.digest,
            approved=True, task_id=plan.task_id, expected_task_usage=budget.used,
            expected_task_cap=budget.cap, task_cap=plan.preview.proposal.task_call_cap), 'http://localhost')
        bundle.authorization_id = invocation
        return bundle

    parent_bundle = approved(parent, 'approve-parent')
    parent_calls = Counter()

    def discover(request):
        index = parent_calls[request.stage]
        parent_calls[request.stage] += 1
        response = _parallel_response(request)
        if request.stage == 'graph_worker' and index == 0:
            return ModelResponse(error_type='FixtureWorkerParseError')
        if request.stage == 'graph_worker' and index == 1:
            response.payload['relationships'].append(
                _candidate('Tess', 'Tess', 'parent_of', **FIRST).model_dump())
        if (design_id == 'parallel-discovery-reflector' and request.stage == 'graph_worker'
                and index in (2, 3)):
            response.payload['relationships'].extend(
                _candidate(name, 'Dale Trust', 'trustee_of', **FIRST).model_dump()
                for name in ('Earlier Trustee', 'Uncertain Trustee'))
        return response

    assert execute(parent_bundle, live=True, provider=discover)['stop_reason'] == 'matrix_complete'
    event(parent_bundle, 'complete', 'Fixture parent complete', 'approve-parent')
    parent_detail = read_run(tmp_path, workspace.id, parent.id)
    assert [row.status for row in parent_detail.observations[:2]] == ['parse_failure', 'validation_failure']
    assert parent_calls == {'graph_worker': 35, 'evidence_worker': 35}

    child_configuration = RunConfiguration.model_validate({
        **settings, 'agent_design_id': design_id,
        'retained_run_id': parent.id, 'retained_experiment_id': workspace.id,
    })
    if design_id == 'parallel-discovery-reflector':
        from private_client_graph.workbench.run_planning import preview_run

        archived_configuration = RunConfiguration.model_validate({
            **child_configuration.model_dump(), 'agent_design_version': 3,
        })
        with pytest.raises(ValueError, match='New Reflector Runs require the current contract'):
            preview_run(archived_configuration, tmp_path)
    draft = save_draft(tmp_path, workspace.id, DraftUpdate(request_id='child-draft',
        expected_revision=0, configuration=child_configuration))
    child = freeze_run(tmp_path, workspace.id, FreezeRun(request_id='child', expected_revision=draft.revision))
    if design_id == 'parallel-discovery-reflector':
        _check_reflection_workflow(tmp_path, workspace.id, parent_detail, child, approved(child, 'approve-child'),
                                   workload, 2)
        return
    if design_id == 'bm25-hybrid-reconciliation':
        _check_bm25_workbench_run(tmp_path, workspace.id, child, approved, workload)
        return
    assert child.preview.reconciliation_call_maximum == 34
    assert child.preview.extraction_call_maximum == child.preview.resolution_call_maximum == 0
    assert child.preview.total_call_maximum == 34 + PAIR_JUDGE_CALL_LIMIT
    child_bundle = approved(child, 'approve-child')
    calls = []
    hybrid = design_id == 'hybrid-reconciliation'
    if hybrid:
        from copy import deepcopy

        manifest = deepcopy(child_bundle.manifest)
        provenance = manifest['provenance']
        assert provenance.pop('response_schema_sha256') == '43bd6eaf6397184279bbd7d2635f7c5e1c4c02cc500ef02b778046a5ed846cef'
        assert Bundle(child_bundle.path, manifest).plan == child_bundle.plan
        provenance['response_schema_sha256'] = '0' * 64
        with pytest.raises(ValueError, match='Hybrid response schema'):
            Bundle(child_bundle.path, manifest)

        from private_client_graph.extraction.final_supported_relationships import final_supported_prompt_for_commitment
        from private_client_graph.research.benchmark_v4_discovery_origin import verify_discovery_origin
        from dataclasses import replace
        from private_client_graph.research.reasoned_reconciliation import (
            HYBRID, ReconciliationBehaviour, ReconciliationContextStrategy, execute_reconciliation,
            execute_retained_reconciliation,
        )

        custom = replace(HYBRID, request=lambda packet, settings: HYBRID.request(
            packet, settings.model_copy(update={'temperature': 0.5})))
        before = child_bundle.attempt_count
        with pytest.raises(ValueError, match='frozen reconciliation request'):
            execute_reconciliation(child_bundle, behaviour=custom, origin=verify_discovery_origin(child_bundle, workload),
                provider=lambda _: pytest.fail('An altered request must never reach the provider'),
                max_new_attempts=None, should_stop=lambda: False, tracing=None)
        assert child_bundle.attempt_count == before

        class MutatesVerifiedPacket(ReconciliationBehaviour):
            def prepare(self, packet, settings, **kwargs):
                packet.sources[0].title = 'Substituted Source title'
                return super().prepare(packet, settings, **kwargs)

        origin = verify_discovery_origin(child_bundle, workload)
        source_titles = {name: packet.sources[0].title for name, packet in origin.packets.items()}
        with pytest.raises(ValueError, match='frozen reconciliation request'):
            execute_reconciliation(child_bundle, behaviour=MutatesVerifiedPacket(HYBRID.design_id, HYBRID.request),
                origin=origin, provider=lambda _: pytest.fail('A mutable packet must never reach the provider'),
                max_new_attempts=None, should_stop=lambda: False, tracing=None)
        assert child_bundle.attempt_count == before
        assert {name: packet.sources[0].title for name, packet in origin.packets.items()} == source_titles

        context = ReconciliationContextStrategy('fixture-retrieved-v1', lambda packet: packet.sources[:1])
        with pytest.raises(ValueError, match='frozen full-Source strategy'):
            execute_reconciliation(child_bundle, behaviour=HYBRID, context=context, origin=origin,
                provider=lambda _: pytest.fail('An unapproved context must never reach the provider'),
                max_new_attempts=None, should_stop=lambda: False, tracing=None)
        assert child_bundle.attempt_count == before

        original = 'b911e681b8f109534079ca60eb25a65684f4aa4775105f2d025e4ce953b726bd'
        provenance['response_schema_sha256'] = child_bundle.plan.benchmark_design().response_schema_sha256
        provenance['prompt_hashes']['reconciliation'] = original
        provenance['prompts']['reconciliation'] = final_supported_prompt_for_commitment(original)
        manifest['plan']['agent_design']['prompt_hashes']['reconciliation'] = original
        historic = Bundle(child_bundle.path, manifest)
        with pytest.raises(ValueError, match='New Hybrid Runs require the current prompt'):
            Bundle.create(tmp_path / 'unexpected', historic.plan)
        assert not (tmp_path / 'unexpected').exists()
        origin = verify_discovery_origin(child_bundle, workload)
        with pytest.raises(ValueError, match='Live Hybrid execution requires the current prompt'):
            execute_retained_reconciliation(historic, hybrid=True, origin=origin, provider=lambda _: pytest.fail(
                'An archived prompt must never dispatch a call'), max_new_attempts=None, should_stop=lambda: False,
                tracing=None)
        class AllowsHistoricalPrompt(ReconciliationBehaviour):
            require_current_commitment = False

        with pytest.raises(ValueError, match='Live Hybrid execution requires the current prompt'):
            execute_reconciliation(historic, behaviour=AllowsHistoricalPrompt(HYBRID.design_id, HYBRID.request),
                origin=origin, provider=lambda _: pytest.fail('An archived prompt must never dispatch a call'),
                max_new_attempts=None, should_stop=lambda: False, tracing=None)
        assert child_bundle.attempt_count == before


    def reconcile(request):
        assert request.stage == 'reconciliation'
        packet = request.reconciliation
        calls.append(packet)
        rows = [row for worker in packet.workers.values() for row in worker.candidates]
        valid = [row for row in rows if row.candidate.source_name != row.candidate.target_name]
        if not valid:
            return ModelResponse(payload={'relationships' if hybrid else 'decisions': []},
                                 returned_model='deepseek-flash')
        first = valid[0].candidate
        attachments = sorted({row.evidence_reference for row in valid})
        if len(calls) == 2:
            attachments = ['unverified']
        relationship = first.model_dump(exclude={'source_id', 'supporting_text'})
        rationale = 'Both eligible worker passages support this trusteeship.'
        usage = TokenUsage(input_tokens=25, cached_tokens=0, output_tokens=10)
        if hybrid:
            return ModelResponse(payload={'relationships': [{'relationship': relationship,
                'anchor': valid[0].reference, 'evidence_refs': attachments, 'rationale': rationale}]},
                returned_model='deepseek-flash', usage=usage)
        decisions = [{
            'inputs': [row.reference for row in valid], 'disposition': 'retain',
            'relationship': relationship, 'attachments': attachments, 'rationale': rationale,
        }]
        decisions += [{'inputs': [row.reference], 'disposition': 'remove',
                       'rationale': 'The terms do not establish this parentage.'}
                      for row in rows if row not in valid]
        return ModelResponse(payload={'decisions': decisions}, returned_model='deepseek-flash',
                             usage=usage)

    execute(child_bundle, live=True, provider=reconcile, max_new_attempts=2)
    first_reconciled = child_bundle.path / 'results' / f'{child_bundle.plan.planned_slots[1].observation_id}.json'
    first_reconciled.unlink()
    execute(child_bundle, live=True, provider=reconcile, max_new_attempts=0)
    assert first_reconciled.is_file()
    assert len(calls) == 2

    detail = read_run(tmp_path, workspace.id, child.id)
    assert len(detail.observations) == 35
    assert detail.benchmark_v4.qualified.inputs == 34
    assert [row.status for row in detail.observations[:3]] == ['parse_failure', 'scored', 'parse_failure']
    assert [row.reconciliation.status for row in detail.observations[:3]] == [
        'worker_admission_failure', 'completed', 'decision_error',
    ]
    assert detail.observations[1].parallel_discovery.merge is None
    assert len(detail.observations[1].reconciliation.evidence[0].occurrences) >= 2
    if hybrid:
        assert detail.observations[1].reconciliation.final_supported.relationships[0].evidence_refs
        assert detail.observations[1].reconciliation.decisions is None
        processing = detail.observations[1].reconciliation.deterministic_processing
        assert processing is not None and processing.status == 'constructed'
        assert len(processing.retained) == 1 and processing.omitted == [('Tess', 'parent_of', 'Tess')]
        rejected = detail.observations[2].reconciliation.deterministic_processing
        assert rejected is not None and rejected.status == 'validation_failed'
        assert 'Unknown verified quotation' in rejected.failure_detail
        assert detail.observations[0].reconciliation.deterministic_processing.status == 'not_run'
    else:
        assert detail.observations[1].reconciliation.deterministic_processing is None
    assert detail.pipeline_usage.inherited_extraction.attempts == 70
    assert detail.pipeline_usage.reconciliation.attempts == 2
    assert detail.pipeline_usage.parallel_pair_seconds == parent_detail.pipeline_usage.parallel_pair_seconds
    expected_elapsed = (detail.pipeline_usage.parallel_pair_seconds
                        + detail.pipeline_usage.reconciliation.provider_seconds
                        + detail.observations[1].result.graph_seconds)
    assert detail.pipeline_usage.full_pipeline_seconds == pytest.approx(expected_elapsed)
    assert detail.pipeline_usage.origin_run_id == parent.id

    from private_client_graph.research.benchmark_v4_discovery_origin import verify_discovery_origin
    from private_client_graph.research.reconciliation_replay import reconciliation_request

    origin = verify_discovery_origin(child_bundle, workload)
    reserved = child_bundle.plan.planned_slots[3]
    request = reconciliation_request(origin.packets[reserved.sample_id], child_bundle.plan.settings, hybrid=hybrid)
    assert child_bundle.reserve(reserved.reconciliation_attempt_id, request.model_dump(mode='json'))
    execute(child_bundle, live=True, provider=reconcile, max_new_attempts=0)
    recovered = read_run(tmp_path, workspace.id, child.id)
    assert recovered.observations[3].reconciliation.status == 'uncertain'
    assert len(calls) == 2

    # A changed worker receipt cannot start further paid attempts, even when its parsed meaning is unchanged.
    parent_slot = parent_bundle.plan.planned_slots[1]
    receipt_path = parent_bundle.path / 'attempts' / f"{parent_slot.worker_attempt_ids['graph_worker']}.finished.json"
    original_worker_receipt = receipt_path.read_bytes()
    receipt = json.loads(original_worker_receipt)
    receipt['response']['raw_response'] = {'content': 'another retained response'}
    receipt_path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match='worker receipts|frozen worker lineage'):
        execute(child_bundle, live=True, provider=reconcile)
    assert len(calls) == 2

    receipt_path.write_bytes(original_worker_receipt)
    assert execute(child_bundle, live=True, provider=reconcile)['stop_reason'] == 'matrix_complete'
    write_json_once(child_bundle.path / 'graph-complete.json', checksum((child_bundle.path / 'manifest.json').read_bytes()))
    event(child_bundle, 'complete', 'Provider-free fixture complete', 'approve-child')
    assert read_run(tmp_path, workspace.id, child.id).benchmark_v4.state == 'complete'
    if hybrid:
        from private_client_graph.research.hybrid_children import HybridCompleteness, HybridPruning

        pruning = HybridPruning()
        _check_recorded_child(tmp_path, parent_bundle, workload, pruning, 'reflection', {'decisions': []})
        _check_recorded_child(tmp_path, child_bundle, workload, pruning, 'reflection', {'decisions': []})
        _check_recorded_child(tmp_path, child_bundle, workload, HybridCompleteness(),
                              'completeness_search', {'searches': []})


def _check_recorded_child(root, parent, workload, capability, stage, response):
    from private_client_graph.research.hybrid_children import freeze_hybrid_child, run_hybrid_child
    from private_client_graph.research.hybrid_origin import load_graph_origin

    path = root / f'recorded-{parent.path.name}-{stage}'
    origin = load_graph_origin(parent.path, workload, workers=stage == 'reflection')
    bundle = freeze_hybrid_child(path, parent.path, workload, capability)
    recorded = {f'{row.id}-{stage}': ModelResponse(payload=response) for row in bundle.plan.conditions if row.steps}
    assert recorded
    run = run_hybrid_child(path, parent.path, workload, capability, recorded=recorded)
    assert run.stop_reason == 'matrix_complete'
    assert run.results == run_hybrid_child(path, parent.path, workload, capability).results
    assert len(run.results) == len(origin.conditions) == 35
    for result, projection in zip(run.results, origin.conditions, strict=True):
        assert result.state == (projection.state.read() if projection.state is not None else None)
        assert result.retained_graph.projection_digest == projection.commitment
        if result.completeness is not None:
            assert result.completeness.unresolved == [value.read() for value in projection.reflection_decisions
                                                      if value.read().status == 'unresolved']


def _check_reflection_workflow(root, experiment_id, parent, child, bundle, workload, version):
    from copy import deepcopy
    from private_client_graph.research import agent_designs
    from private_client_graph.research.benchmark_v4_discovery_origin import verify_discovery_origin, ReflectionOrigin
    from private_client_graph.research.reflection_replay import reflection_request
    from private_client_graph.research.provider import request_messages
    from private_client_graph.workbench.planning import open_executable

    assert child.preview.reflection_call_maximum == child.preview.eligible_reflection_inputs == 33
    assert child.preview.agent_design.version == version
    assert child.preview.reconciliation_call_maximum is None
    assert child.preview.extraction_call_maximum == child.preview.resolution_call_maximum == 0
    assert child.preview.total_call_maximum == 33 + PAIR_JUDGE_CALL_LIMIT
    assert len(bundle.plan.planned_slots) == 35
    assert not any(slot.reflection_attempt_id for slot in bundle.plan.planned_slots[:2])
    from private_client_graph.research.agent_designs import PARALLEL_DISCOVERY_REFLECTOR, get_agent_design
    for archived_version in (1, 3):
        archived_design = get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, version=archived_version)
        destination = root / (str(archived_version) * 32)
        archived_plan = bundle.plan.model_copy(update={'agent_design': archived_design.commit()})
        with pytest.raises(ValueError, match='New Reflector Runs require the current contract'):
            Bundle.create(destination, archived_plan)
        assert not destination.exists()
        with pytest.MonkeyPatch.context() as previous:
            previous.setattr(agent_designs, 'executable_reflector_contract', lambda _: True)
            Bundle.create(destination, archived_plan)
        assert Bundle.open(destination).plan.agent_design == archived_design.commit()
        with pytest.raises(ValueError, match='Live Reflector execution requires the current contract'):
            open_executable(root, destination.name)
    manifest = deepcopy(bundle.manifest)
    del manifest['provenance']['response_schema_sha256']
    with pytest.raises(ValueError, match='Reflection response schema'):
        Bundle(bundle.path, manifest)
    calls = []

    def reflect(request):
        assert request.stage == 'reflection'
        assert request.reflection_version == version
        assert request.reflection is not None
        packet = json.loads(request_messages(request)[1][1])
        assert set(packet) == {'sources', 'entities', 'relationships', 'evidence', 'workers'}
        assert all('truth' not in item for item in packet['sources'])
        calls.append(request)
        decisions = []
        if len(calls) == 1:
            names = {entity.id: entity.name for entity in request.reflection.entities}
            ids = {names[edge.source]: edge.id for edge in request.reflection.relationships}
            decisions = [{'relationship_id': ids['Earlier Trustee'], 'status': 'remove',
                          'rationale': 'The earlier appointment was superseded.',
                          'edge': {'source_name': 'Earlier Trustee', 'relationship_type': 'trustee_of',
                                   'target_name': 'Dale Trust'},
                          'citations': [{'source_id': SECOND['source_id'], 'quotation': SECOND['supporting_text']}]}]
            decisions.extend({'relationship_id': ids[name], 'status': 'unresolved',
                              'rationale': 'The operative record is disputed.'}
                             for name in ('Tess', 'Uncertain Trustee'))
        elif len(calls) == 2:
            edge = request.reflection.relationships[0]
            names = {entity.id: entity.name for entity in request.reflection.entities}
            decisions = [{'relationship_id': edge.id,
                          'status': 'remove', 'rationale': 'A proposed rejection.',
                          'edge': {'source_name': names[edge.source], 'relationship_type': edge.type,
                                   'target_name': names[edge.target]},
                          'citations': [{'source_id': FIRST['source_id'], 'quotation': 'Invented quote'}]}]
        return ModelResponse(payload={'decisions': decisions}, raw_response={'content': 'fixture response'})

    execute(bundle, live=True, provider=reflect, max_new_attempts=2)
    slot = bundle.plan.planned_slots[2]
    first = bundle.path / 'results' / f'{slot.observation_id}.json'
    first.unlink()
    pending = read_run(root, experiment_id, child.id).observations[2]
    assert pending.result is None
    assert pending.reflection.status == 'awaiting_publication'
    assert pending.reflection.attempt_id == slot.reflection_attempt_id
    assert pending.reflection.decisions[0].status == 'remove'
    execute(bundle, live=True, provider=lambda _: pytest.fail('Sealed response was dispatched again'),
            max_new_attempts=0)
    assert first.is_file()
    origin = verify_discovery_origin(bundle, workload)
    assert isinstance(origin, ReflectionOrigin)
    slot = bundle.plan.planned_slots[4]
    request = reflection_request(origin.packets[slot.sample_id], bundle.plan.settings, version=version)
    assert bundle.reserve(slot.reflection_attempt_id, request.model_dump(mode='json'))
    execute(bundle, live=True, provider=lambda _: pytest.fail('Uncertain response was dispatched again'),
            max_new_attempts=0)
    detail = read_run(root, experiment_id, child.id)
    assert [row.status for row in detail.observations[:5]] == [
        'parse_failure', 'validation_failure', 'scored', 'parse_failure', 'uncertain',
    ]
    assert [row.reflection.status for row in detail.observations[:5]] == [
        'inherited_unavailable', 'inherited_unavailable', 'completed', 'decision_error', 'uncertain',
    ]
    assert detail.benchmark_v4.qualified.inputs == 34
    published = detail.observations[2]
    expected = parent.observations[2].result.sourced_extraction.relationships
    assert published.result.state == build_canonical_state(
        [row for row in expected if row.source_name != 'Earlier Trustee'], sources=published.sources)
    assert published.reflection.decisions[0].citation_origin == 'worker_recovered'
    assert [decision.status for decision in published.reflection.decisions] == ['remove', 'unresolved', 'unresolved']
    assert detail.observations[2].parallel_discovery.merge is not None
    assert detail.observations[3].result.graph is None
    assert detail.observations[3].reflection.raw_response == {'content': 'fixture response'}
    assert detail.pipeline_usage.reflection.attempts == 3
    assert detail.pipeline_usage.inherited_extraction.attempts == 70
    assert detail.pipeline_usage.origin_run_id == parent.id
    assert len(calls) == 2
    comparison = compare_benchmark_v4_runs(parent, detail).benchmark_v4.reflection
    assert comparison.removed_incorrect_relationships == 1
    assert comparison.pruned_correct_relationships == 0
    assert comparison.unresolved_correct == comparison.unresolved_incorrect == 1
    assert comparison.lost_graphs == 2
    assert comparison.conditions[3].removed_incorrect_relationships == []
    assert comparison.shared_graph_attachments.preserved == 3

    _check_recovery_workflow(root, experiment_id, child, bundle, workload, reflect)
    _check_completeness_workflow(root, experiment_id, child, workload)
    from private_client_graph.research.hybrid_children import HybridCompleteness

    _check_recorded_child(root, bundle, workload, HybridCompleteness(), 'completeness_search', {'searches': []})

    saved = json.loads(first.read_text())
    saved['reflection']['decisions'][0]['rationale'] = 'Tampered documentary rationale.'
    first.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match='Retained reflection result differs'):
        evaluate_retained_run(bundle, workload, attempts=bundle.attempts())


def _check_recovery_workflow(root, experiment_id, reflector, reflected_bundle, workload, reflect):
    from dataclasses import replace

    from private_client_graph.research.agent_designs import EVIDENCE_RECOVERY
    from private_client_graph.research.artifacts import checksum, write_json_once
    from private_client_graph.research.recovery_origin import load_recovery_origin
    from private_client_graph.workbench.approval import authorize
    from private_client_graph.workbench.execution_contracts import LiveApproval
    from private_client_graph.workbench.planning import live_budget, open_executable
    from private_client_graph.workbench.workspace_contracts import DraftUpdate
    from private_client_graph.workbench.workspaces import read_experiment, save_draft

    execute(reflected_bundle, live=True, provider=reflect)
    write_json_once(reflected_bundle.path / 'graph-complete.json',
                    checksum((reflected_bundle.path / 'manifest.json').read_bytes()))
    event(reflected_bundle, 'complete', 'Fixture Exact-Edge complete', 'approve-child')
    control = read_run(root, experiment_id, reflector.id)
    retained_result = control.observations[2].result.model_dump(mode='json')
    verified_origin = load_recovery_origin(root, experiment_id, reflector.id, workload)
    planned = workload.qualified[2]
    saved = planned.frozen.saved.model_dump(mode='json')
    saved['truth']['entities'].append({'id': 'isolated', 'name': 'private-evaluation-marker', 'type': 'person'})
    saved['sufficient_evidence'][0]['alternatives'][0].reverse()
    alternate = replace(planned, frozen=replace(planned.frozen, saved=SavedIdeal.model_validate(saved)))
    changed_evaluation = replace(workload, qualified=(*workload.qualified[:2], alternate, *workload.qualified[3:]))
    assert load_recovery_origin(root, experiment_id, reflector.id, changed_evaluation) == verified_origin
    workspace = read_experiment(root, experiment_id)
    proposal = RunConfiguration.model_validate({**reflector.preview.proposal.model_dump(),
        'agent_design_id': EVIDENCE_RECOVERY, 'agent_design_version': None,
        'retained_run_id': reflector.id, 'retained_experiment_id': experiment_id})
    draft = save_draft(root, experiment_id, DraftUpdate(request_id='recovery-draft',
        expected_revision=workspace.draft.revision, configuration=proposal))
    run = freeze_run(root, experiment_id, FreezeRun(request_id='recovery', expected_revision=draft.revision))
    assert run.preview.total_call_maximum == 4 + PAIR_JUDGE_CALL_LIMIT
    assert run.preview.evidence_call_maximum == PAIR_JUDGE_CALL_LIMIT
    bundle, _ = open_executable(root, run.id)
    assert bundle.plan.benchmark_design().label.version == 3
    for field, tampered in (('prompts', {'recovery_reassessment': 'Changed prompt'}),
                            ('response_schema_sha256', 'f' * 64)):
        with pytest.raises(ValueError, match='frozen prompts, schema or execution'):
            Bundle(bundle.path, {**bundle.manifest, 'provenance': {**bundle.manifest['provenance'], field: tampered}})
    budget = live_budget(root)
    authorize(bundle, run, LiveApproval(request_id='approve-recovery', plan_digest=run.digest,
        approved=True, task_id=run.task_id, expected_task_usage=budget.used, expected_task_cap=budget.cap,
        task_cap=run.preview.proposal.task_call_cap), 'http://localhost')
    bundle.authorization_id = 'approve-recovery'
    calls = []

    def respond(http_request):
        body = json.loads(http_request.content)
        assert body['response_format'] == {'type': 'json_object'}
        system, user = body['messages']
        assert 'private-evaluation-marker' not in user['content']
        packet = json.loads(user['content'])
        planning = 'search' not in packet
        calls.append('recovery_planning' if planning else 'recovery_reassessment')
        assert set(packet) == ({'version', 'flag'} if planning
                               else {'version', 'flag', 'plan', 'search'})
        flag = packet['flag']
        claim = flag['relationship']['source_name']
        assert claim in ('Tess', 'Uncertain Trustee')
        expected_sources = {FIRST['source_id'], SECOND['source_id']} if claim == 'Tess' else {FIRST['source_id']}
        assert {item['source_id'] for item in flag['existing_evidence']} == expected_sources
        if planning:
            assert 'only top-level key is "decision"' in system['content']
            decision = {'flag_id': flag['flag_id'], 'status': 'search',
                'missing_fact': f'Did {claim} hold office by the cutoff?',
                'hints': [{'id': 'h1', 'kind': 'phrase', 'text': 'office'}]}
        else:
            assert 'sole top-level key is "decision"' in system['content']
            assert packet['search']['passages']
            assert 'source_hashes' not in packet['search']
            assert 'hits' not in packet['search']['passages'][0]
            if claim == 'Uncertain Trustee':
                raise TimeoutError('Substituted provider failure')
            decision = {'flag_id': flag['flag_id'], 'status': 'confirm',
                'rationale': 'The verified passage bears on the flagged trusteeship.',
                'passage_ids': [packet['search']['passages'][0]['id']], 'attachments': []}
        return httpx.Response(200, json={'id': 'recovery-fixture', 'model': 'deepseek-flash',
            'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {
                'role': 'assistant', 'content': json.dumps({'decision': decision})}}],
            'usage': {'prompt_tokens': 20, 'completion_tokens': 10, 'total_tokens': 30}})

    def recover(request):
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            return invoke_deepseek(request, api_key='offline-only', http_client=client)

    stopped = execute(bundle, live=True, provider=recover, max_new_attempts=1)
    assert stopped['new_attempts'] == 1
    assert stopped['stop_reason'] != 'matrix_complete'
    assert execute(bundle, live=True, provider=recover)['stop_reason'] == 'matrix_complete'
    assert calls == ['recovery_planning', 'recovery_reassessment'] * 2
    slot = bundle.plan.planned_slots[2]
    (bundle.path / 'results' / f'{slot.observation_id}.json').unlink()
    assert execute(bundle, live=True, provider=lambda _: pytest.fail('Recovery retried a sealed attempt'),
                   max_new_attempts=0)['new_attempts'] == 0
    event(bundle, 'complete', 'Fixture Evidence Recovery complete', 'approve-recovery')
    detail = read_run(root, experiment_id, run.id)
    assert len(detail.observations) == 35
    assert detail.observations[0].recovery.status == 'inherited_unavailable'
    audit = detail.observations[2].recovery
    assert audit.status == 'partially_recovered'
    assert [(row.applied, row.reassessment.status) for row in audit.flags] == [
        (True, 'completed'), (False, 'provider_error')]
    assert detail.observations[2].result.state == control.observations[2].result.state
    assert read_run(root, experiment_id, reflector.id).observations[2].result.model_dump(mode='json') == retained_result
    assert detail.pipeline_usage.inherited_extraction.attempts == 70
    assert detail.pipeline_usage.reflection.attempts == 33
    assert detail.pipeline_usage.recovery_planning.attempts == detail.pipeline_usage.recovery_reassessment.attempts == 2
    paired = compare_benchmark_v4_runs(control, detail).benchmark_v4.recovery
    assert paired.baseline_run_id == reflector.id
    _check_recovery_pilot_freeze(root, reflector.id, verified_origin.lineage, workload, bundle)
    path = next((bundle.path / 'recovery-search').glob('*.json'))
    path.write_text('{}')
    with pytest.raises(ValueError, match='Retained recovery search differs'):
        evaluate_retained_run(bundle, workload, attempts=bundle.attempts())


def _check_recovery_pilot_freeze(root, reflector_id, lineage, workload, bundle):
    from private_client_graph.research import recovery_pilot
    from private_client_graph.research.artifacts import write_json_once
    from private_client_graph.research.fixtures import ROOT
    from private_client_graph.research.live_accounting import task_state

    panel = tuple((sample, flag.relationship_id)
                  for sample, condition in lineage.conditions.items() for flag in condition.flags)
    pricing = bundle.plan.pricing
    price_path = root / 'test-peak-rates.json'
    write_json_once(price_path, pricing.model_dump(mode='json'))
    historical_path = root / 'test-original-pilot.json'
    revised_path = root / 'test-revised-pilot.json'
    revision = 'b' * 40
    before = task_state(bundle.task_ledger)
    args = ['recovery_pilot', '--root', str(root), '--custody', str(root), '--pricing', str(price_path)]

    def git(command, *, cwd, text):
        assert cwd == ROOT and text
        if command == ['git', 'status', '--porcelain']:
            return dirty
        assert command == ['git', 'rev-parse', 'HEAD']
        return revision + '\n'

    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(root)
        patch.setattr(recovery_pilot, 'EXPERIMENT', lineage.experiment_id)
        patch.setattr(recovery_pilot, 'PANEL', {reflector_id: panel})
        patch.setattr(recovery_pilot, 'load_workload', lambda _: workload)
        patch.setattr(recovery_pilot.subprocess, 'check_output', git)
        dirty = ' M changed.py\n'
        patch.setattr('sys.argv', [*args, '--output', str(revised_path)])
        with pytest.raises(ValueError, match='clean implementation checkout'):
            recovery_pilot.main()
        dirty = ''
        with patch.context() as exhausted:
            exhausted.setattr(recovery_pilot, 'task_state', lambda _: {**before, 'used': before['cap']})
            with pytest.raises(ValueError, match='cannot cover the complete pilot'):
                recovery_pilot.main()
        assert not revised_path.exists()

        recovery_pilot.main()
        revised = json.loads(revised_path.read_text())
        assert revised['version'] == 3
        assert revised['implementation_revision'] == revision
        assert revised['task_id'] == before['task_id'] and revised['authorization'] == 'none'
        assert revised['maximum_new_attempts'] == 4 and revised['maximum_usd'] == '0.049152'
        patch.setattr('sys.argv', [*args, '--verify', str(revised_path)])
        recovery_pilot.main()
        revision = 'c' * 40
        with pytest.raises(ValueError, match='differs from current replay'):
            recovery_pilot.main()

        historical = recovery_pilot.freeze_pilot(root, root, pricing, design_version=1)
        assert historical['version'] == 1 and 'implementation_revision' not in historical
        write_json_once(historical_path, historical)
        patch.setattr('sys.argv', [*args, '--verify', str(historical_path)])
        dirty = ' M unrelated.py\n'
        recovery_pilot.main()
        planning_repair = recovery_pilot.freeze_pilot(root, root, pricing, design_version=2,
                                                      implementation_revision='d' * 40)
        assert planning_repair['version'] == 2
        assert planning_repair['runs'][0]['recovery_lineage_digest'] == revised['runs'][0]['recovery_lineage_digest']
        assert planning_repair['design']['prompt_hashes']['recovery_planning'] == revised['design']['prompt_hashes']['recovery_planning']
        earlier_path = root / 'test-planning-repair-pilot.json'
        write_json_once(earlier_path, planning_repair)
        patch.setattr('sys.argv', [*args, '--verify', str(earlier_path)])
        recovery_pilot.main()
    assert task_state(bundle.task_ledger) == before



def _check_completeness_workflow(root, experiment_id, reflector, workload):
    from dataclasses import replace

    from private_client_graph.research.agent_designs import EVIDENCE_COMPLETENESS
    from private_client_graph.research.artifacts import write_json_once
    from private_client_graph.research.completeness import load_completeness_origin
    from private_client_graph.workbench.approval import authorize
    from private_client_graph.workbench.execution_contracts import LiveApproval
    from private_client_graph.workbench.planning import live_budget, open_executable
    from private_client_graph.workbench.workspace_contracts import DraftUpdate
    from private_client_graph.workbench.workspaces import read_experiment, save_draft

    control = read_run(root, experiment_id, reflector.id)
    selections = [workload.inputs[index].sample_id for index in (2, 5, 6, 7, 8)]
    workspace = read_experiment(root, experiment_id)
    proposal = RunConfiguration.model_validate({**reflector.preview.proposal.model_dump(),
        'agent_design_id': EVIDENCE_COMPLETENESS, 'retained_run_id': reflector.id,
        'retained_experiment_id': experiment_id, 'completeness_input_ids': selections, 'completeness_mode': 'search'})
    draft = save_draft(root, experiment_id, DraftUpdate(request_id='completeness-draft',
        expected_revision=workspace.draft.revision, configuration=proposal))
    run = freeze_run(root, experiment_id, FreezeRun(request_id='completeness', expected_revision=draft.revision))
    assert run.preview.completeness_call_maximum == 10
    assert run.preview.total_call_maximum == 10 + PAIR_JUDGE_CALL_LIMIT
    assert run.preview.evidence_call_maximum == PAIR_JUDGE_CALL_LIMIT
    assert run.preview.extraction_call_maximum == run.preview.resolution_call_maximum == 0
    bundle, _ = open_executable(root, run.id)
    origin = load_completeness_origin(root, experiment_id, reflector.id, workload,
                                      bundle.plan.settings, tuple(selections))
    condition = workload.qualified[2]
    saved = condition.frozen.saved.model_dump(mode='json')
    saved['truth']['entities'].append({'id': 'isolated', 'name': 'private-completeness-marker', 'type': 'person'})
    saved['sufficient_evidence'][0]['alternatives'][0].reverse()
    altered = replace(condition, frozen=replace(condition.frozen, saved=SavedIdeal.model_validate(saved)))
    counterfactual = replace(workload, qualified=(*workload.qualified[:2], altered, *workload.qualified[3:]))
    assert load_completeness_origin(root, experiment_id, reflector.id, counterfactual,
                                    bundle.plan.settings, tuple(selections)).lineage == origin.lineage

    budget = live_budget(root)
    authorize(bundle, run, LiveApproval(request_id='approve-completeness', plan_digest=run.digest,
        approved=True, task_id=run.task_id, expected_task_usage=budget.used, expected_task_cap=budget.cap,
        task_cap=run.preview.proposal.task_call_cap), 'http://localhost')
    bundle.authorization_id = 'approve-completeness'
    calls = []

    def respond(http_request):
        body = json.loads(http_request.content)
        assert body['response_format'] == {'type': 'json_object'}
        assert body['max_tokens'] == 6144
        system, user = body['messages']
        assert 'private-completeness-marker' not in user['content']
        packet = json.loads(user['content'])
        if 'graph' in packet:
            calls.append('plan')
            assert set(packet) == {'graph', 'source_ids'}
            assert packet['graph']['sources'] == []
            assert 'existing Evidence' in system['content']
            if calls.count('plan') == 2:
                raise TimeoutError('Substituted provider failure')
            names = {row['id']: row['name'] for row in packet['graph']['entities']}
            edge = next((edge for edge in packet['graph']['relationships'] if names[edge['source']] == 'Uncertain Trustee'),
                        packet['graph']['relationships'][0])
            hint = 'absent documentary phrase' if calls.count('plan') == 5 else 'steward'
            response = {'searches': [] if calls.count('plan') == 4 else [
                {'flag_id': edge['id'], 'status': 'search', 'missing_fact': 'Which steward was appointed?',
                 'hints': [{'id': 'h1', 'kind': 'phrase', 'text': hint}]}]}
        else:
            calls.append('select')
            assert set(packet) == {'plan', 'queries', 'searches'}
            assert packet['plan']['graph']['sources'] == []
            query, = packet['queries']
            result, = packet['searches']
            assert any(SECOND['supporting_text'] in passage['text'] for passage in result['passages'])
            response = {'additions': [{'relationship_id': query['flag_id'],
                'source_id': SECOND['source_id'] if calls.count('select') == 1 else 'invalid-source',
                'quotation': SECOND['supporting_text'], 'explanation': 'Records the assigned office.'}]}
            if calls.count('select') == 1:
                valid = response['additions'][0]
                response['additions'] = [
                    {**valid, 'relationship_id': 'unknown-relationship'},
                    valid,
                    {**valid, 'quotation': 'Non-verbatim statement.'},
                    valid,
                ]
        return httpx.Response(200, json={'id': 'completeness-fixture', 'model': 'deepseek-flash',
            'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {
                'role': 'assistant', 'content': json.dumps(response)}}],
            'usage': {'prompt_tokens': 20, 'completion_tokens': 10, 'total_tokens': 30}})

    def substitute(request):
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            return invoke_deepseek(request, api_key='offline-only', http_client=client)

    execute(bundle, live=True, provider=substitute, max_new_attempts=1)
    assert calls == ['plan']
    assert read_run(root, experiment_id, run.id).observations[2].result is None
    execute(bundle, live=True, provider=substitute)
    assert calls == ['plan', 'select', 'plan', 'plan', 'select', 'plan', 'plan']
    write_json_once(bundle.path / 'graph-complete.json', checksum((bundle.path / 'manifest.json').read_bytes()))
    event(bundle, 'complete', 'Completeness fixture complete', bundle.authorization_id)
    execute(bundle, live=True, provider=lambda _: pytest.fail('Replayed receipt was reissued'))
    detail = read_run(root, experiment_id, run.id)
    assert detail.benchmark_v4.qualified == control.benchmark_v4.qualified
    assert detail.pipeline_usage.completeness.attempts == 7
    paired = compare_benchmark_v4_runs(control, detail).benchmark_v4.completeness
    assert paired.parent_run_id == control.id and paired.child_run_id == detail.id
    assert paired.verified_attachments.added == 1
    assert paired.verified_attachments.omitted == paired.lost_graphs == 0
    assert all(not condition.regressed_proofs for condition in paired.conditions)
    assert compare_benchmark_v4_runs(detail, control).benchmark_v4.completeness == paired
    target = detail.observations[2].result
    audit = target.completeness
    assert audit.status == 'completed' and audit.selection_receipt_sha256
    assert audit.published_indices == [1] and audit.duplicate_indices == [3]
    assert [(item.index, item.reason) for item in audit.rejections] == [
        (0, 'unknown_relationship'), (2, 'non_verbatim'),
    ]
    assert len(audit.unresolved) == 2
    assert sum(len(edge.evidence_ids) for edge in target.state.relationships) == (
        sum(len(edge.evidence_ids) for edge in control.observations[2].result.state.relationships) + 1)
    for index in (7, 8):
        result = detail.observations[index].result
        assert result.completeness.status == 'completed'
        assert result.completeness.selection_receipt_sha256 is None
        assert result.state == control.observations[index].result.state
    assert len(detail.observations[8].result.completeness.searches) == 1
    assert detail.observations[8].result.completeness.searches[0].passages == []
    for index in (5, 6):
        result = detail.observations[index].result
        assert result.completeness.status == 'fallback'
        assert result.state == control.observations[index].result.state
    assert detail.observations[5].result.completeness.rejections is None
    invalid_source, = detail.observations[6].result.completeness.rejections
    assert (invalid_source.index, invalid_source.reason) == (0, 'unknown_source')
    assert detail.observations[0].result.graph is None
    assert detail.observations[0].result.completeness.status == 'inherited_unavailable'

    from private_client_graph.research import completeness

    slot = bundle.plan.planned_slots[2]
    attempt = bundle.attempt(slot.completeness_attempt_id)
    selection = bundle.attempt(slot.completeness_selection_attempt_id)

    def invalid_construction(_):
        raise RuntimeError('Substituted construction failure')

    with pytest.MonkeyPatch.context() as failure:
        failure.setattr(completeness, 'reconstruct_graph', invalid_construction)
        fallback = completeness.build_completeness_result(bundle.plan, origin, slot, attempt, selection)
    assert fallback.completeness.status == 'fallback'
    assert fallback.completeness.failure_detail == 'Additive graph construction failed (RuntimeError)'
    assert fallback.completeness.proposed == audit.proposed
    assert fallback.completeness.rejections == audit.rejections
    assert fallback.completeness.published_indices == []
    assert fallback.state == control.observations[2].result.state
    assert fallback.graph == control.observations[2].result.graph


def _check_bm25_workbench_run(root, experiment_id, frozen, approve, workload):
    from private_client_graph.research.live_accounting import read_run_authorization
    from private_client_graph.research.retrieval_run import inspect_retrieval
    from private_client_graph.workbench.planning import open_executable

    unopened, _ = open_executable(root, frozen.id)
    with pytest.raises(ValueError, match='approval is required'):
        execute(unopened, live=True, provider=lambda _: pytest.fail('Unapproved dispatch'))
    assert unopened.attempt_count == 0
    assert frozen.preview.reconciliation_call_maximum == 34
    assert frozen.preview.total_call_maximum == 34 + PAIR_JUDGE_CALL_LIMIT
    assert frozen.preview.evidence_call_maximum == PAIR_JUDGE_CALL_LIMIT
    assert frozen.preview.extraction_call_maximum == 0
    assert float(frozen.preview.graph_maximum_usd) == 10.9461504
    assert frozen.preview.agent_token_limits == (1_048_576, 8192)
    bundle = approve(frozen, 'approve-bm25')
    grant = read_run_authorization(bundle, 'approve-bm25')
    assert grant['graph_usd_ceiling'] == '10.9461504'
    assert (grant['graph_provider_context_tokens'], grant['graph_output_tokens']) == (1_048_576, 8192)
    key = f'{frozen.id}-approve-bm25.json'
    shared = bundle.task_ledger / 'authorizations' / key
    local = bundle.path / 'authorizations' / 'approve-bm25.json'
    for path in (shared, local):
        path.write_text(json.dumps({**grant, 'graph_usd_ceiling': '999.00'}))
    with pytest.raises(ValueError, match='graph or semantic ceiling'):
        execute(bundle, live=True, provider=lambda _: pytest.fail('Altered grant must not dispatch'))
    assert bundle.attempt_count == 0
    for path in (shared, local):
        path.write_text(json.dumps(grant))
    assert bundle.plan.evidence_stage.judge_calls == PAIR_JUDGE_CALL_LIMIT
    assert len(bundle.plan.retrieval.conditions) == 35
    first = inspect_retrieval(bundle, workload, bundle.plan.inputs[1].sample_id)
    assert first.trace is not None and first.receipt.admits_attempt
    assert first.receipt.input_envelope < 200_000
    request = first.prepared.request.model_dump(mode='json')
    with pytest.raises(ValueError, match='outside the frozen reconciliation inventory'):
        bundle.reserve('unexpected-reconciliation', request)
    slot = bundle.plan.planned_slots[1]
    with pytest.raises(ValueError, match='differs from the frozen reconciliation request'):
        bundle.reserve(slot.reconciliation_attempt_id, request, commitment={'request_digest': 'substituted'})
    assert bundle.attempt_count == 0

    changed_price = root / 'updated-peak-pricing.json'
    changed_price.write_text(bundle.plan.pricing.model_copy(update={'input_per_million': 0.31}).model_dump_json())
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv('PCG_BENCHMARK_V4_PRICING_FILE', str(changed_price))
        with pytest.raises(ValueError, match='Current pricing differs'):
            open_executable(root, frozen.id)
    seen = []

    def reconcile(request):
        packet = request.retrieved_reconciliation
        assert packet.documentary_context.kind == 'retrieved_excerpts'
        assert request.reconciliation is None and request.hybrid_reconciliation
        row = next(row for worker in packet.workers.values() for row in worker.candidates
                   if row.candidate.source_name != row.candidate.target_name)
        seen.append(request)
        reference = row.evidence_reference if len(seen) == 1 else 'retrieved-passage-1'
        return ModelResponse(usage=TokenUsage(input_tokens=200_000, cached_tokens=0, output_tokens=10),
            payload={'relationships': [{'relationship':row.candidate.model_dump(exclude={'source_id', 'supporting_text'}),
                'anchor': row.reference, 'evidence_refs': [reference], 'rationale': 'Fixture documentary reasoning.'}]})

    execute(bundle, live=True, provider=reconcile, max_new_attempts=2)
    detail = read_run(root, experiment_id, frozen.id)
    assert [row.status for row in detail.observations[:3]] == ['parse_failure', 'scored', 'parse_failure']
    assert len(detail.observations) == 35 and len(seen) == 2
    assert detail.pipeline_usage.inherited_extraction.attempts == 70
    published_slot = bundle.plan.planned_slots[1]
    result_path = bundle.path / 'results' / f'{published_slot.observation_id}.json'
    result_bytes = result_path.read_bytes()
    result_path.unlink()
    try:
        unpublished = read_run(root, experiment_id, frozen.id).observations[1]
        assert unpublished.result is None
        assert unpublished.reconciliation.deterministic_processing.status == 'awaiting_publication'
    finally:
        result_path.write_bytes(result_bytes)

    attempt = bundle.attempts()[0]
    path = bundle.path / 'attempts' / f"{attempt['attempt_id']}.finished.json"
    finish = json.loads(path.read_text())
    path.write_text(json.dumps({**finish, 'commitment': {'request_digest': 'substituted'}}))
    with pytest.raises(ValueError, match='commitment'):
        evaluate_retained_run(bundle, workload, attempts=bundle.attempts())

    path.write_text(json.dumps(finish))

    def exceed_context(request):
        response = reconcile(request)
        return response.model_copy(update={'usage': TokenUsage(input_tokens=1_048_571, output_tokens=6)})

    stopped = execute(bundle, live=True, provider=exceed_context, max_new_attempts=1)
    assert 'approved provider limits' in stopped['stop_reason']
    assert bundle.attempt_count == 3
    with pytest.raises(ValueError, match='Reported provider usage exceeds'):
        execute(bundle, live=True, provider=lambda _: pytest.fail('Usage breach cannot dispatch'))
    assert bundle.attempt_count == 3


def test_common_benchmark_tool_routes_v4_to_native_preflight(tmp_path, monkeypatch, workload):
    from private_client_graph.research.evidence_stage import PAIR_JUDGE_CALL_LIMIT, RELIABILITY_POLICY
    from private_client_graph.research.benchmark_v5.evaluation_interface import V4Request, preflight_benchmark, submit_v4

    tmp_path.chmod(0o700)
    monkeypatch.setenv('PCG_BENCHMARK_V4_CUSTODY', str(tmp_path))
    monkeypatch.setattr(workbench, 'load_workload', lambda _: workload)
    monkeypatch.setattr('private_client_graph.workbench.run_planning.require_live',
                        lambda _: TaskBudget(task_id='fake-task', label='Fixture', used=0, cap=250, remaining=250))
    request = V4Request(configuration=workbench.default_benchmark_draft(tmp_path).configuration)
    plan = preflight_benchmark(tmp_path, request)
    assert plan.native.benchmark_v4_sha256 == workload.roster.sha256
    assert plan.preview.total_call_maximum == len(workload.inputs) + PAIR_JUDGE_CALL_LIMIT
    assert plan.native.evidence_stage.reliability_policy == RELIABILITY_POLICY
    native = submit_v4(tmp_path, plan, request_key='v4-tool')
    assert native.preview.proposal.benchmark_v4_sha256 == workload.roster.sha256
    assert native.preview.total_call_maximum == plan.preview.total_call_maximum
    bundle = Bundle.open(tmp_path / native.id)
    assert bundle.plan.inputs == list(workload.inputs)
    assert bundle.attempt_count == 0
