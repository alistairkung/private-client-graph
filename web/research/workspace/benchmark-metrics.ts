import { metric } from "../../src/shared/research/presentation";
import type { BenchmarkCondition, BenchmarkV4Summary, DeliveredGraphMetrics, EvidenceQuality, RunDetail, SemanticRunSummary } from "../shared/contracts";
import { edgeKey } from "./benchmarkEdges";
import { proofStatus, usesSemanticCredit, type ConditionProofAssessment } from "./proof-assessment";

export const evidenceMetricLabels = {
  combined_graph: "Combined Graph F1",
  qualified_graph: "Qualified Graph F1",
  evidence_adjusted: "Evidence-Adjusted F1",
  evidence_support: "Evidence Support",
  complete_proof: "Proof Completion",
  joint_only_coverage: "Multi-Source Evidence Coverage",
} as const;

export const graphScopes = ["combined_graph", "qualified_graph"] as const;
export type GraphScope = typeof graphScopes[number];

export function scopedGraph(
  scope: GraphScope,
  benchmark: BenchmarkV4Summary | null | undefined,
  quality: EvidenceQuality | null | undefined,
  assessedQualifiedGraph?: DeliveredGraphMetrics | null,
) {
  if (scope === "qualified_graph" && assessedQualifiedGraph) return assessedQualifiedGraph;
  if (quality) return quality[scope];
  return scope === "combined_graph" ? benchmark?.combined : benchmark?.qualified;
}

export function graphScopeLabel(scope: GraphScope, inputs: number, qualifiedInputs?: number) {
  if (scope === "qualified_graph") return `${inputs} qualified Conditions`;
  return `${inputs} evaluation inputs${inputs === qualifiedInputs ? "" : " · mixed references"}`;
}

export function awaitingRunScores(lifecycle: string) {
  return lifecycle === "running" || lifecycle === "stopping";
}

export function hasUnifiedEvaluation(run: RunDetail) {
  const preview = run.plan?.preview;
  if (preview?.proposal?.evaluation_mode) return preview.proposal.evaluation_mode === "semantic";
  return preview?.evidence_call_maximum != null && preview.evidence_call_maximum > 0;
}

export const evaluationWarningsLabel = "Completed with evaluation warnings";

export function hasPublishedEvaluationWarnings(run: RunDetail, report?: SemanticRunSummary["state"]) {
  // Retained lifecycle messages identify settled reports before the summary is loaded.
  return (run.lifecycle === "complete" || run.lifecycle === "failed")
    && run.benchmark_v4?.state === "complete" && hasUnifiedEvaluation(run)
    && (report === "complete_with_failures"
      || run.execution_message === `${evaluationWarningsLabel}.`
      || run.execution_message === "Evaluation finished with evidence assessment failures.");
}

export function runStatusLabel(run: RunDetail, report?: SemanticRunSummary["state"]) {
  return hasPublishedEvaluationWarnings(run, report) ? evaluationWarningsLabel : run.lifecycle;
}

export type ScorePublication = "published" | "loading" | "unavailable";

export function scorePublication(
  run: RunDetail,
  report?: SemanticRunSummary["state"],
  error?: string,
): ScorePublication {
  if (!hasUnifiedEvaluation(run)) return "published";
  if (awaitingRunScores(run.lifecycle)) return "loading";
  if (report === "complete" || report === "complete_with_failures"
    || (report === "pending" && run.plan?.preview.proposal.evaluation_mode === "semantic")) return "published";
  return run.benchmark_v4?.state === "complete" && !report && !error ? "loading" : "unavailable";
}

export const multiSourceProofCompletionLabel = "Multi-Source Proof Completion";
export function formatF1Basis(tp: number, fp: number, fn: number) {
  const numerator = 2 * tp;
  const denominator = numerator + fp + fn;
  return denominator === 0
    ? "0/0 · zero-edge case"
    : `${numerator}/${denominator} basis`;
}

export function conditionPerformance(
  { graph, metrics, proof_targets }: BenchmarkCondition,
  awaitingResult = false,
  assessment?: ConditionProofAssessment,
  publication: ScorePublication = "published",
) {
  const usesAssessment = assessment && usesSemanticCredit(assessment.state);
  const completeProofs = usesAssessment
    ? proof_targets.filter(target => proofStatus(target, assessment.targets.get(edgeKey(...target.edge))) === "complete").length
    : metrics.complete_proofs;
  const graphPending = publication === "loading" || (awaitingResult && graph?.f1 == null);
  const proofPending = (publication === "loading" || awaitingResult) && metrics.planned_proofs > 0;
  return {
    graphPending,
    proofPending,
    completeProofs: publication === "published" ? completeProofs : null,
    proofBasis: publication !== "published" ? undefined : usesAssessment ? "Exact and equivalent" : assessment ? "Exact-only" : undefined,
    graphF1: graphPending ? "Pending" : metric(publication === "published" ? graph?.f1 ?? null : null),
    proofCompletion: proofPending ? "Pending" : publication === "published" && metrics.planned_proofs
      ? `${completeProofs}/${metrics.planned_proofs}`
      : "Unavailable",
  };
}
