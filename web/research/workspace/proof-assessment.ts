import type { ProofTarget, SemanticEvidenceReport, SemanticTarget } from "../shared/contracts";

export type ProofAssessmentState = SemanticEvidenceReport["state"] | "loading" | "unavailable";

export type ConditionProofAssessment = {
  state: ProofAssessmentState;
  targets: ReadonlyMap<string, SemanticTarget>;
};

export function usesSemanticCredit(state?: ProofAssessmentState) {
  return state === "complete" || state === "complete_with_failures";
}

export function proofStatus(target: ProofTarget, assessed?: SemanticTarget): ProofTarget["status"] {
  return assessed?.routes.some(route => route.complete) ? "complete" : target.status;
}
