"""Project the approved Benchmark v4 showcase from verified local custody."""
import argparse
from itertools import permutations
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from private_client_graph.application.public_showcase import SHOWCASE_EXPERIMENT
from private_client_graph.published import canonical_bytes, publication_digest
from private_client_graph.research.agent_designs import agent_design_catalogue
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.semantic_evidence.comparison import compare_reports
from private_client_graph.research.semantic_evidence.reporting import report_run
from private_client_graph.workbench.benchmark_v4_comparison import compare_benchmark_v4_runs
from private_client_graph.workbench.run_inspection import RunDetail, read_run
from private_client_graph.workbench.run_lifecycle import latest_event
from private_client_graph.workbench.semantic_evidence_api import SemanticComparison, SemanticEvidenceReport
from private_client_graph.workbench.workspaces import read_experiment

BENCHMARK = 'c2229f19876fed20c16584196d0f2485baead5ce5e47a519a904d4f0901046f1'
SETTLED = frozenset({'complete', 'complete_with_failures'})


def build_snapshot(root: Path) -> dict:
    workspace = read_experiment(root, SHOWCASE_EXPERIMENT)
    verified: dict[str, RunDetail] = {}
    assessments: dict[str, dict] = {}
    statuses = {}
    for identity in workspace.run_ids:
        bundle = Bundle.open(root / identity)
        plan = bundle.plan
        if not isinstance(plan, RunPlan) or not plan.agent_design or plan.benchmark_v4_sha256 != BENCHMARK:
            raise ValueError('Unexpected showcase Run scope or Agent Design')
        design = plan.agent_design.id
        if design in statuses:
            raise ValueError('Choose one retained showcase Run per Agent Design')
        lifecycle = latest_event(bundle)['state']
        statuses[design] = 'unavailable' if lifecycle in ('failed', 'stopped', 'interrupted') else 'pending'
        if lifecycle != 'complete':
            continue
        run = read_run(root, workspace.id, identity)
        if run.benchmark_v4 is None or run.benchmark_v4.state != 'complete' or run.benchmark_v4.combined.inputs != 35:
            raise ValueError('Completed showcase Run does not cover the full frozen roster')
        assessment = report_run(root, identity)
        if assessment['state'] not in SETTLED:
            continue
        verified[identity], assessments[identity] = run, assessment
        statuses[design] = 'completed'
    catalogue = agent_design_catalogue()
    for design in catalogue:
        upstream = design.reuse_extraction_from
        if design.id not in statuses and upstream and statuses.get(upstream) == 'unavailable':
            statuses[design.id] = 'unavailable'
    graph_comparisons, evidence_comparisons = {}, {}
    for left, right in permutations(verified, 2):
        key = f'{left}:{right}'
        graph_comparisons[key] = graph_comparison(verified[left], verified[right])
        comparison = SemanticComparison.model_validate(compare_reports(assessments[left], assessments[right]))
        evidence_comparisons[key] = comparison.model_dump(mode='json', exclude={
            'left': {'warnings', 'campaign_stop', 'plan_sha256', 'supplements_assessment_sha256'},
            'right': {'warnings', 'campaign_stop', 'plan_sha256', 'supplements_assessment_sha256'},
            'campaign_stop': True,
        })
    snapshot = {
        'schema_version': 1,
        'workspace': {'id': workspace.id, 'name': workspace.name, 'read_only_import': True,
                      'run_ids': list(verified), 'run_numbers': {key: workspace.run_numbers[key] for key in verified}},
        'programme': [{'name': design.name, 'state': statuses.get(design.id, 'pending')}
                      for design in catalogue],
        'runs': [public_run(run) for run in verified.values()],
        'evaluations': {identity: public_evaluation(report) for identity, report in assessments.items()},
        'graph_comparisons': graph_comparisons,
        'evidence_comparisons': evidence_comparisons,
    }
    return {**snapshot, 'integrity': publication_digest(snapshot)}


def public_run(run: RunDetail) -> dict:
    return run.model_dump(mode='json', include={
        'api_version': True, 'id': True, 'experiment_id': True, 'lifecycle': True,
        'agent_design': True, 'benchmark_v4': True, 'quality': True, 'pipeline_usage': True,
        'benchmark': {'cohort', 'families'},
        'plan': {'preview': {'evidence_call_maximum': True, 'proposal': {
            'execution_mode', 'evaluation_mode', 'input_mode', 'model', 'resolver',
        }}},
        'observations': {'__all__': {
            'id': True, 'sample_id': True, 'case_id': True, 'status': True,
            'sources': True, 'relationships': True,
            'result': {'state', 'evaluation'},
            'benchmark': {'family', 'condition', 'contrast', 'role', 'outcome', 'expected', 'expected_edges',
                          'expected_relationships', 'graph', 'proof_targets', 'metrics'},
        }},
    })


def public_evaluation(report: dict) -> dict:
    value = SemanticEvidenceReport.model_validate(report)
    public = value.model_dump(mode='json', exclude={
        'plan_sha256': True, 'campaign_stop': True, 'supplements_assessment_sha256': True,
        'targets': {'__all__': {
            'error': True, 'invalid_response': True, 'reuse': True,
            'assessments': {'__all__': {'error', 'invalid_response', 'reuse', 'carried_failure',
                                       'recovery', 'request_sha256'}},
        }},
        'warnings': {'__all__': {'message', 'recovery'}},
    })
    for warning in public.get('warnings', ()):
        warning['message'] = warning['status'].replace('_', ' ').capitalize()
    return public


def graph_comparison(left: RunDetail, right: RunDetail) -> dict:
    comparison = compare_benchmark_v4_runs(left, right)
    reviewed_conditions = {'conditions': {'__all__': {'parent_failure_detail', 'child_failure_detail'}}}
    return comparison.model_dump(mode='json', include={
        'left_run_id': True, 'right_run_id': True, 'comparable_scope': True, 'matched_inputs': True,
        'unqualified_improvement_allowed': True, 'scope_differences': True,
        'provenance_differences': True, 'reasons': True,
        'benchmark_v4': {'left', 'right', 'left_design', 'right_design', 'left_proofs', 'right_proofs',
                         'left_quality', 'right_quality', 'left_usage', 'right_usage', 'quality_delta',
                         'shared_extraction_run_id', 'reconciliation', 'reflection', 'recovery', 'completeness'},
    }, exclude={
        'benchmark_v4': {kind: reviewed_conditions for kind in ('reconciliation', 'reflection', 'recovery', 'completeness')},
    })


def write_snapshot(destination: Path, snapshot: dict[str, Any]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        stream.write(canonical_bytes(snapshot) + b'\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, destination)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('artifact_root', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    write_snapshot(args.destination, build_snapshot(args.artifact_root.resolve()))


if __name__ == '__main__':
    main()
