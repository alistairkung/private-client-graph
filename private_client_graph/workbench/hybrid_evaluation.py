"""Post-publication handoff to the canonical Benchmark v4 evaluators."""
from dataclasses import dataclass
from pathlib import Path

from benchmark_v3.evaluation_protocol import UnavailablePrediction
from private_client_graph.graph import build_canonical_state
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v4_run import VerifiedV4Run, evaluate_retained_run
from private_client_graph.research.benchmark_v4_scoring import MixedEvaluation, Prediction, evaluate_benchmark_v4
from private_client_graph.research.live_accounting import retained_run_attempts
from private_client_graph.research.retained_graph_plan import RetainedGraphPlan
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.semantic_evidence.inputs import AssessmentInputs, verified_assessment_inputs
from .benchmark_v4 import load_private_workload
from .hybrid_execution import replay


@dataclass(frozen=True)
class HybridEvaluationInputs:
    parent_graph: MixedEvaluation
    child_graph: MixedEvaluation
    parent_evidence: AssessmentInputs
    child_evidence: AssessmentInputs


def prepare_evaluation(bundle: Bundle) -> HybridEvaluationInputs:
    """Read the complete sealed graph campaign and prepare qualified pair inputs offline."""
    plan = bundle.plan
    if not isinstance(plan, RetainedGraphPlan) or plan.admission is None:
        raise ValueError('Expected a Workbench Hybrid child')
    execution = replay(bundle)
    workload = load_private_workload()
    roster = tuple(row.id for row in workload.roster.inputs)
    if execution.stop_reason != 'matrix_complete' or tuple(row.sample_id for row in execution.results) != roster:
        raise ValueError('Paired Hybrid evaluation requires the complete sealed Condition roster')
    parent = Bundle.open(Path(plan.admission.parent_path))
    attempts, reasons = retained_run_attempts(parent)
    if reasons:
        raise ValueError('Hybrid parent is missing authoritative receipts')
    control = evaluate_retained_run(parent, workload, attempts=attempts)
    results: dict[str, ResearchResult] = {result.sample_id: result for result in execution.results}
    predictions = {identity: _prediction(result, control.predictions[identity]) for identity, result in results.items()}
    evaluation = evaluate_benchmark_v4(workload, predictions, observation_origin='live', complete=True)
    evaluation.summary.scoring_sha256 = control.evaluation.summary.scoring_sha256
    treatment = VerifiedV4Run(evaluation, results, predictions, None)
    return HybridEvaluationInputs(control.evaluation, evaluation,
        verified_assessment_inputs(parent.path, workload, control),
        verified_assessment_inputs(bundle.path, workload, treatment))


def _prediction(result: ResearchResult, control: Prediction) -> Prediction:
    if isinstance(control, UnavailablePrediction):
        return control
    if result.state is not None:
        if (result.sourced_extraction is None or build_canonical_state(
                result.sourced_extraction.relationships, sources=result.state.sources) != result.state):
            raise ValueError('Canonical evaluation differs from the sealed Hybrid publication')
        return result.sourced_extraction
    if result.status == 'graph_error':
        return UnavailablePrediction('validation_failure', result.error_type)
    if result.status == 'provider_error':
        return UnavailablePrediction('provider_failure', result.error_type)
    if result.status == 'uncertain':
        return UnavailablePrediction('uncertain', result.error_type)
    return UnavailablePrediction('parse_failure', result.error_type)
