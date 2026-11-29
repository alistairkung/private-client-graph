import { metric } from "../../src/shared/research/presentation";
import type { BenchmarkCondition, BenchmarkV4Summary, DeliveredGraphMetrics, EvidenceQuality } from "../shared/contracts";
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
) {
  const usesAssessment = assessment && usesSemanticCredit(assessment.state);
  const completeProofs = usesAssessment
    ? proof_targets.filter(target => proofStatus(target, assessment.targets.get(edgeKey(...target.edge))) === "complete").length
    : metrics.complete_proofs;
  const graphPending = awaitingResult && graph?.f1 == null;
  const proofPending = awaitingResult && metrics.planned_proofs > 0;
  return {
    graphPending,
    proofPending,
    completeProofs,
    proofBasis: usesAssessment ? "Exact and equivalent" : assessment ? "Exact-only" : undefined,
    graphF1: graphPending ? "Pending" : metric(graph?.f1 ?? null),
    proofCompletion: proofPending ? "Pending" : metrics.planned_proofs
      ? `${completeProofs}/${metrics.planned_proofs}`
      : "Unavailable",
  };
}
