"""Read-only Workbench projections of closed Hybrid research Runs."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel

from private_client_graph.research.agent_designs import AgentDesignLabel
from private_client_graph.research.artifacts import Bundle, checksum, utc_now
from private_client_graph.research.benchmark_v4 import BenchmarkWorkload
from private_client_graph.research.benchmark_v4_run import VerifiedV4Run, evaluate_retained_run
from private_client_graph.research.benchmark_v4_scoring import evaluate_benchmark_v4
from private_client_graph.research.evidence_quality import report_evidence_quality
from private_client_graph.research.digests import value_digest
from private_client_graph.research.live_accounting import plan_digest, read_task, retained_run_attempts
from private_client_graph.research.retained_graph_plan import HYBRID_CANARY, RetainedGraphPlan
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.run_plan import RunPlan
from .artifacts import artifact_digest
from .benchmark_contracts import BenchmarkRun, condition_relationship_outcomes
from .benchmark_v4 import load_private_workload, workload_metadata
from .benchmark_v4_inspection import _consensus_condition, _execution_progress
from .execution_contracts import FrozenPlan
from .reflection_inspection import ReflectionInspection
from .run_evaluation import evaluate_run
from .run_evaluation_contracts import RunAggregate, RunCost, RunEvaluation
from .run_inspection import HybridResearchFindings, RunDetail, RunObservation
from .semantic_evidence_api import SemanticEvidenceReport, SemanticScoreBounds
from .workspace_contracts import RunDraft
from .workspaces import experiment_path, read_record, workspace_lock, write_record

IMPORT_KIND = 'hybrid-research'


class HybridStudyRow(BaseModel):
    run_id: str
    name: str
    findings: HybridResearchFindings
    graph_f1: float
    graphs_published: int
    semantic: SemanticScoreBounds
    u8_f1: float | None = None


class HybridStudy(BaseModel):
    experiment_id: str
    rows: list[HybridStudyRow]


def import_completed_study(root: Path, task: Path, evaluation: Path) -> str:
    """Verify complete custody and publish a read-only workspace in one directory rename."""
    root, task, evaluation = root.resolve(), task.resolve(), evaluation.resolve()
    if any(path.stat().st_mode & 0o077 for path in (root, task, evaluation)):
        raise ValueError('Hybrid research import requires owner-only custody')
    report = json.loads(_sealed_evaluation_bytes(evaluation, 'full-evaluation.json'))
    verdicts = json.loads(_sealed_evaluation_bytes(evaluation, 'study-findings.json'))
    custody = json.loads(_sealed_evaluation_bytes(evaluation, 'run-commitments.json'))
    ledger = Path(read_task(task)['ledger'])
    if custody['task_ledger_artifacts_sha256'] != artifact_digest(ledger):
        raise ValueError('Hybrid task ledger differs from the sealed evaluation custody')
    task_rows = {row['id']: row for row in json.loads((task / 'frozen-canary-runs.json').read_bytes())}
    rows = {row['id']: row for row in report['runs']}
    if len(rows) != 4 or rows.keys() != task_rows.keys() or verdicts.keys() != rows.keys() or (
            rows.keys() != custody['runs'].keys()):
        raise ValueError('Hybrid study requires four matched complete treatment Runs')
    for identity, row in rows.items():
        frozen, commitment = task_rows[identity], custody['runs'][identity]
        if (any(row[field] != frozen[field] or row[field] != commitment[field] for field in ('arm', 'parent', 'treatment'))
                or row['plan_digest'] != frozen['plan_digest'] or row['plan_digest'] != commitment['frozen_plan_sha256']):
            raise ValueError('Hybrid evaluation Run identity differs from frozen custody')
    study_id = uuid5(NAMESPACE_URL, 'pcg-hybrid-v4:' + ':'.join(sorted(rows))).hex
    workload = load_private_workload()
    with workspace_lock(root):
        target = experiment_path(root, study_id)
        if target.exists():
            read_hybrid_study(root, study_id)
            return study_id
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=root, prefix='.hybrid-import-') as pending:
            workspace = Path(pending) / study_id
            study = _verified_projections(study_id, task, evaluation, rows, verdicts, workload, workspace, custody['runs'])
            if custody['task_ledger_artifacts_sha256'] != artifact_digest(ledger):
                raise ValueError('Hybrid task ledger changed during verification')
            write_record(workspace / 'hybrid-study.json', study.model_dump(mode='json'))
            write_record(workspace / 'workspace.json', {'schema_version': 1, 'id': study_id,
                'created_at': utc_now(), 'read_only_import': True, 'command': {'request_id': study_id,
                'name': 'Hybrid Reflection · Benchmark v4', 'description': 'Paired research characterization'},
                'initial_draft': RunDraft().model_dump(mode='json')})
            os.rename(workspace, target)
    return study_id


def import_final_semantic_evaluation(root: Path, study_id: str, evaluation: Path) -> None:
    """Add the sealed post-campaign assessments without replacing the original study."""
    root, evaluation = root.resolve(), evaluation.resolve()
    if any(path.stat().st_mode & 0o077 for path in (root, evaluation)):
        raise ValueError('Hybrid research import requires owner-only custody')
    with workspace_lock(root):
        workspace = experiment_path(root, study_id)
        study = read_hybrid_study(root, study_id)
        assert study is not None
        reports: dict[str, dict[str, str]] = {}
        target = workspace / 'semantic-final'
        with TemporaryDirectory(dir=root, prefix='.hybrid-semantic-') as pending:
            staged = Path(pending)
            for row in study.rows:
                member = read_record(workspace / 'runs' / f'{row.run_id}.json')
                detail = read_imported_hybrid(root, study_id, row.run_id, member)
                if detail.agent_design is None or detail.agent_design.id != 'hybrid-evidence-completeness':
                    continue
                raw = _sealed_evaluation_bytes(evaluation, f'semantic-{row.run_id}.json')
                final = _verify_semantic_projection(detail, raw)
                base = SemanticEvidenceReport.model_validate_json(
                    _read_projection(root, study_id, row.run_id, member, 'semantic'))
                if final.evaluator != base.evaluator or final.reliability_policy != base.reliability_policy:
                    raise ValueError('Final semantic evaluation differs from the original evaluator')
                reports[row.run_id] = {'base_semantic_sha256': member['semantic_sha256'], 'sha256': checksum(raw)}
                (staged / f'{row.run_id}.json').write_bytes(raw)
            if len(reports) != 2:
                raise ValueError('Final semantic evaluation requires both Completeness arms')
            record = {'study_id': study_id, 'reports': reports}
            if target.exists():
                if read_record(target / 'reports.json') != record:
                    raise ValueError('A different final semantic evaluation is already sealed')
                return
            write_record(staged / 'reports.json', record)
            os.rename(staged, target)


def _verified_projections(study_id, task, evaluation, rows, verdicts, workload, workspace, commitments) -> HybridStudy:
    from private_client_graph.research.hybrid_children import graph_authority
    from private_client_graph.research.hybrid_origin import load_hybrid_origin
    from private_client_graph.research.hybrid_benchmark_v4 import hybrid_prediction

    controls: dict[str, tuple[Bundle, VerifiedV4Run]] = {}
    board = []
    for identity, row in rows.items():
        _require_run_id(identity)
        bundle = Bundle.open(task / identity)
        plan = bundle.plan
        if (not isinstance(plan, RetainedGraphPlan) or plan.admission is None
                or row['parent'] != plan.parent_run_id or row['treatment'] != plan.capability):
            raise ValueError('Hybrid study provenance differs from the frozen treatment')
        parent_bundle, control = _control(controls, Path(plan.admission.parent_path), workload)
        origin = load_hybrid_origin(parent_bundle.path, workload, workers=graph_authority(plan.capability).requires_workers)
        if (origin.run_id != plan.parent_run_id or origin.manifest_digest != plan.parent_manifest_digest
                or tuple((item.id, item.commitment) for item in origin.conditions)
                != tuple((item.id, item.projection_digest) for item in plan.conditions)):
            raise ValueError('Hybrid inspection parent differs from the original frozen projection')
        results = _sealed_graph_outcomes(bundle, plan, commitments[identity])
        predictions = {key: hybrid_prediction(result, control.predictions[key]) for key, result in results.items()}
        scores = evaluate_benchmark_v4(workload, predictions, observation_origin='live', complete=True)
        scores.summary.scoring_sha256 = control.evaluation.summary.scoring_sha256
        verified = VerifiedV4Run(scores, results, predictions, None)
        findings = HybridResearchFindings.model_validate({**verdicts[identity], 'parent_run_id': plan.parent_run_id,
                                                          'arm': row['arm']})
        label = 'Hybrid + Pruning' if plan.capability == 'hybrid-pruning' else 'Hybrid + Evidence Completeness'
        design = AgentDesignLabel(id=plan.capability, name=label, version=plan.design_contract.version,
                                  description='Independent treatment of a verified retained Hybrid Run')
        detail = _detail(study_id, bundle, workload, verified, design, findings, row)
        semantic = _publish_projection(workspace, evaluation, detail)
        if semantic.score_bounds is None or scores.summary.qualified is None:
            raise ValueError('Hybrid architecture comparison requires canonical qualified score bounds')
        board.append(HybridStudyRow(run_id=identity, name=label, findings=findings,
            graph_f1=scores.summary.qualified.f1, graphs_published=scores.summary.qualified.valid_graphs,
            semantic=semantic.score_bounds, u8_f1=scores.summary.consensus.f1 if scores.summary.consensus else None))
    for bundle, control in controls.values():
        assert isinstance(bundle.plan, RunPlan)
        detail = _detail(study_id, bundle, workload, control, bundle.plan.benchmark_design().label, None, None)
        _publish_projection(workspace, evaluation, detail)
    return HybridStudy(experiment_id=study_id, rows=board)


def _sealed_graph_outcomes(bundle: Bundle, plan: RetainedGraphPlan, commitment: dict) -> dict[str, ResearchResult]:
    """Read the graph archive sealed after replay at the reviewed historical revision."""
    from private_client_graph.research.retained_graph import RetainedGraphResult

    with bundle.execution_lock(read_only=True):
        if ((commitment['parent'], commitment['treatment'], commitment['frozen_plan_sha256'],
             commitment['run_artifacts_sha256']) != (plan.parent_run_id, plan.capability, plan_digest(bundle),
                                                    artifact_digest(bundle.path))):
            raise ValueError('Hybrid Run differs from the sealed graph archive')
        raw = bundle.results()
        indexed = {row['sample_id']: row for row in raw}
        conditions = tuple(item.id for item in plan.conditions)
        if len(raw) != 35 or set(conditions) != indexed.keys():
            raise ValueError('Hybrid inspection requires 35 sealed Condition outcomes')
        for phase in ('canary', 'remainder'):
            snapshot = json.loads((bundle.path / 'sessions' / f'hybrid-{phase}-complete.json').read_bytes())
            phase_rows = [indexed[key] for key in conditions if (key in HYBRID_CANARY) == (phase == 'canary')]
            if snapshot != {'outcomes_sha256': value_digest(phase_rows)} or (
                    phase == 'canary' and value_digest(snapshot) != commitment['original_canary_sha256']):
                raise ValueError('Hybrid phase outcomes differ from the original seal')
        return {key: RetainedGraphResult.model_validate(indexed[key]) for key in conditions}


def _control(cache, path: Path, workload: BenchmarkWorkload) -> tuple[Bundle, VerifiedV4Run]:
    if path.name not in cache:
        bundle = Bundle.open(path)
        attempts, reasons = retained_run_attempts(bundle)
        if reasons:
            raise ValueError('Hybrid control attempt custody is unavailable')
        cache[path.name] = bundle, evaluate_retained_run(bundle, workload, attempts=attempts)
    return cache[path.name]


def _detail(study_id: str, bundle: Bundle, workload: BenchmarkWorkload, retained: VerifiedV4Run,
            design: AgentDesignLabel, findings: HybridResearchFindings | None, accounting: dict | None) -> RunDetail:
    mixed, results = retained.evaluation, retained.results
    benchmark = BenchmarkRun.from_protocol(mixed.qualified, workload.qualified, workload.family_details,
                                          results, include_coverage=True)
    ordered = [*benchmark.observations, _consensus_condition(workload, mixed.consensus,
                results.get(mixed.consensus.condition))]
    metadata = workload_metadata(workload.roster)
    observations = []
    for condition, sample, item in zip(ordered, workload.inputs, workload.roster.inputs, strict=True):
        if condition.condition != item.id:
            raise ValueError('Hybrid inspection Condition order differs from Benchmark v4')
        outcome = mixed.consensus if condition.role == 'consensus' else mixed.qualified.conditions[item.id]
        result = results.get(item.id)
        reflection = ReflectionInspection(**result.reflection.model_dump()) if result and result.reflection else None
        observations.append(RunObservation(id=item.id, sample_id=item.id, case_id=item.matter, configuration='noop',
            repetition=1, status=condition.outcome, reason=condition.failure_detail, benchmark=condition,
            result=result, sources=sample.sources, metadata=metadata[item.sample_id], reflection=reflection,
            relationships=condition_relationship_outcomes(condition, outcome.graph,
                result.state if result else None, score_provenance=condition.role != 'consensus')))
    coverage = _execution_progress(ordered)
    evaluation = evaluate_run(bundle) if accounting is None else _incremental(bundle.path.name, coverage, accounting)
    frozen = FrozenPlan.model_validate_json((bundle.path / 'execution.json').read_bytes())
    return RunDetail(id=bundle.path.name, experiment_id=study_id, plan=frozen, lifecycle='complete',
        evaluation=evaluation, execution_progress=coverage, benchmark=benchmark, benchmark_v4=mixed.summary,
        quality=report_evidence_quality(mixed.qualified, workload.qualified, results, mixed=mixed.summary).quality,
        observations=observations, provenance={'source_manifest_sha256': checksum((bundle.path / 'manifest.json').read_bytes())},
        artifact_digest=artifact_digest(bundle.path), authorized_invocations=[], attempts=[],
        agent_design=design, hybrid_research=findings)


def _incremental(run_id, coverage, account: dict) -> RunEvaluation:
    phases = list(account['receipt_accounting'].values())
    known = sum(float(stage['known_usd']) for stage in phases)
    unknown = sum(stage['unpriced_attempts'] for stage in phases)
    return RunEvaluation(run_id=run_id, aggregate=RunAggregate(coverage=coverage, state='complete'),
        cost=RunCost(total=None if unknown else known, known_subtotal=known, unpriced_attempts=unknown,
                     attempts=sum(stage['attempts'] for stage in phases)))


def _publish_projection(workspace: Path, evaluation: Path, detail: RunDetail) -> SemanticEvidenceReport:
    raw = _sealed_evaluation_bytes(evaluation, f'semantic-{detail.id}.json')
    report = _verify_semantic_projection(detail, raw)
    directory = workspace / 'hybrid' / detail.id
    directory.mkdir(parents=True)
    data = detail.model_dump_json().encode()
    (directory / 'detail.json').write_bytes(data)
    (directory / 'semantic.json').write_bytes(raw)
    write_record(workspace / 'runs' / f'{detail.id}.json', {'experiment_id': detail.experiment_id,
        'run_id': detail.id, 'created_at': detail.plan.created_at, 'read_only_import': True, 'import_kind': IMPORT_KIND,
        'detail_sha256': checksum(data), 'semantic_sha256': checksum(raw)})
    return report


def _verify_semantic_projection(detail: RunDetail, raw: bytes) -> SemanticEvidenceReport:
    projection = json.loads(raw)
    report = SemanticEvidenceReport.model_validate(projection)
    assert detail.benchmark_v4 is not None
    baseline = projection['deterministic_baseline']
    if (report.run_id != detail.id or report.graph_f1 != detail.benchmark_v4.qualified
            or projection['extractor_manifest_sha256'] != detail.provenance['source_manifest_sha256']
            or baseline['scorer_sha256'] != detail.benchmark_v4.scoring_sha256
            or baseline['benchmark_sha256'] != detail.benchmark_v4.scope_sha256):
        raise ValueError('Semantic projection differs from its verified Hybrid Run or scorer')
    return report


def _sealed_evaluation_bytes(root: Path, name: str) -> bytes:
    entries = (line.split(maxsplit=1) for line in (root / 'SHA256SUMS').read_text().splitlines())
    matches = [digest for digest, path in entries if path == name]
    raw = (root / name).read_bytes()
    if matches != [checksum(raw)]:
        raise ValueError('Hybrid evaluation differs from sealed custody')
    return raw


def read_imported_hybrid(root: Path, experiment_id: str, run_id: str, membership: dict) -> RunDetail:
    detail = RunDetail.model_validate_json(_read_projection(root, experiment_id, run_id, membership, 'detail'))
    if detail.id != run_id or detail.experiment_id != experiment_id or not detail.benchmark_v4:
        raise ValueError('Hybrid Run projection identity differs')
    return detail


def _read_projection(root: Path, experiment_id: str, run_id: str, membership: dict, part: str) -> bytes:
    _require_run_id(run_id)
    _require_membership(experiment_id, run_id, membership)
    workspace = experiment_path(root, experiment_id)
    path = workspace / 'hybrid' / run_id / f'{part}.json'
    if not path.is_file():
        raise ValueError('Hybrid Run projection is unavailable')
    raw = path.read_bytes()
    if path.resolve() != path.absolute() or membership[f'{part}_sha256'] != checksum(raw):
        raise ValueError('Hybrid Run projection differs from the sealed import')
    return raw


def _require_membership(study_id: str, run_id: str, membership: dict) -> None:
    if (membership.get('import_kind') != IMPORT_KIND or membership.get('read_only_import') is not True
            or membership['run_id'] != run_id or membership['experiment_id'] != study_id):
        raise ValueError('Hybrid Run projection differs from the sealed import')


def _read_final_semantic(workspace: Path, run_id: str, membership: dict) -> dict | None:
    final = workspace / 'semantic-final'
    if not final.exists():
        return None
    _require_membership(workspace.name, run_id, membership)
    record = read_record(final / 'reports.json')
    if record['study_id'] != workspace.name:
        raise ValueError('Final semantic evaluation differs from the sealed import')
    report = record['reports'].get(run_id)
    if report is None:
        return None
    path = final / f'{run_id}.json'
    raw = path.read_bytes()
    if (path.resolve() != path.absolute() or report['sha256'] != checksum(raw)
            or report['base_semantic_sha256'] != membership['semantic_sha256']):
        raise ValueError('Final semantic evaluation differs from the sealed import')
    return json.loads(raw)


def find_hybrid_semantic(root: Path, run_id: str) -> dict | None:
    if len(run_id) != 32 or any(c not in '0123456789abcdef' for c in run_id):
        return None
    if (root / run_id / 'manifest.json').is_file():
        return None
    for study_file in (root / 'experiments').glob('*/hybrid-study.json'):
        workspace = study_file.parent
        member = workspace / 'runs' / f'{run_id}.json'
        if member.is_file():
            membership = read_record(member)
            final = _read_final_semantic(workspace, run_id, membership)
            return final if final is not None else json.loads(_read_projection(root, workspace.name, run_id, membership, 'semantic'))
    return None


def read_hybrid_study(root: Path, identity: str | None = None) -> HybridStudy | None:
    candidates = [experiment_path(root, identity) / 'hybrid-study.json'] if identity else sorted(
        (root / 'experiments').glob('*/hybrid-study.json'))
    if not candidates:
        return None
    path = candidates[-1]
    study = HybridStudy.model_validate(read_record(path))
    if path.parent.name != study.experiment_id or len(study.rows) != 4:
        raise ValueError('Invalid sealed Hybrid study identity')
    for row in study.rows:
        member = path.parent / 'runs' / f'{row.run_id}.json'
        membership = read_record(member)
        read_imported_hybrid(root, study.experiment_id, row.run_id, membership)
        final = _read_final_semantic(path.parent, row.run_id, membership)
        if final is not None:
            row.semantic = SemanticScoreBounds.model_validate(final['score_bounds'])
    return study


def _require_run_id(run_id: str) -> None:
    if len(run_id) != 32 or any(c not in '0123456789abcdef' for c in run_id):
        raise ValueError('Invalid research Run identity')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'task', 'evaluation'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--final-semantic', type=Path)
    args = parser.parse_args()
    study_id = import_completed_study(args.root, args.task, args.evaluation)
    if args.final_semantic is not None:
        import_final_semantic_evaluation(args.root, study_id, args.final_semantic)
    print(study_id)
