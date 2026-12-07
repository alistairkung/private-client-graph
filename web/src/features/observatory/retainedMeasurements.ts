import type { Campaign } from "./campaigns";

export type RetainedScores = {
  graph_f1: number;
  evidence_adjusted_f1: number;
  proof_completion: number;
};

export type RetainedAttempt = {
  round: number;
  attempt: "Initial attempt" | "Correction";
  originalFidelity: "Uncertain" | "Unfaithful";
  scoredCases: number;
  scores: RetainedScores;
};

export type RetainedMeasurementSet = {
  cases: number;
  benchmark: string;
  comparator: RetainedScores;
  attempts: RetainedAttempt[];
  requests: number;
  ledgerUsd: number;
};

export const opusRetainedMeasurement: Campaign = {
  id: "opus-retained-measurement",
  title: "7 December · Opus starter campaign",
  era: "Completed campaign · 7 December 2026",
  problem: "Can the empty-graph starter recover correctly attributed relationships?",
  conclusion: "Four rounds produced six implementations. The independent fidelity gate left every original attempt untested. A separately authorized recovery later measured all six against the same sealed starter. Each recovery result was exploratory.",
  incumbent: "The empty-graph starter remained incumbent.",
  baseline: "Starter v3 · 34 fixed development Cases from the Benchmark v4 roster. Graph F1, Evidence-adjusted F1 and proof completion were all 0%.",
  resources: {
    elapsed_seconds: 9006,
    requests: 491,
    ledger_usd: 52.163721928,
  },
  costBasis: "Original campaign ledger recorded $51.86 verified and $0.30 held at closure. Recovery accounting is shown with the recovered measurements.",
  retainedMeasurements: {
    cases: 34,
    benchmark: "Benchmark v4 fixed development roster",
    comparator: { graph_f1: 0, evidence_adjusted_f1: 0, proof_completion: 0 },
    requests: 374,
    ledgerUsd: 7.069611032,
    attempts: [
      { round: 1, attempt: "Initial attempt", originalFidelity: "Uncertain", scoredCases: 0,
        scores: { graph_f1: 0, evidence_adjusted_f1: 0, proof_completion: 0 } },
      { round: 1, attempt: "Correction", originalFidelity: "Unfaithful", scoredCases: 34,
        scores: { graph_f1: 0.8640776699029126, evidence_adjusted_f1: 0.8005890781722655, proof_completion: 0.4788732394366197 } },
      { round: 2, attempt: "Initial attempt", originalFidelity: "Uncertain", scoredCases: 34,
        scores: { graph_f1: 0.8076923076923077, evidence_adjusted_f1: 0.7509790735393014, proof_completion: 0.4084507042253521 } },
      { round: 2, attempt: "Correction", originalFidelity: "Uncertain", scoredCases: 34,
        scores: { graph_f1: 0.8380952380952381, evidence_adjusted_f1: 0.7733105218135158, proof_completion: 0.4788732394366197 } },
      { round: 3, attempt: "Initial attempt", originalFidelity: "Unfaithful", scoredCases: 18,
        scores: { graph_f1: 0.75, evidence_adjusted_f1: 0.702052944354403, proof_completion: 0.09859154929577464 } },
      { round: 4, attempt: "Initial attempt", originalFidelity: "Uncertain", scoredCases: 34,
        scores: { graph_f1: 0.8878923766816144, evidence_adjusted_f1: 0.8229668591606283, proof_completion: 0.4084507042253521 } },
    ],
  },
  interventions: [
    { title: "Round 1 · Grounded single-pass extraction", disposition: "Untested",
      finding: "Test whether one extraction pass with deterministic grounding could improve Graph F1 by at least 1 percentage point. Fidelity was uncertain on the initial attempt. The correction was judged unfaithful." },
    { title: "Round 2 · Extraction with filtering and supersession", disposition: "Untested",
      finding: "Test whether attributed extraction, duplicate removal and explicit supersession could improve Graph F1 by at least 0.5 percentage points. Both attempts received uncertain fidelity reviews." },
    { title: "Round 3 · Minimum valid relationship delivery", disposition: "Untested",
      finding: "Reduce the treatment to delivering correctly attributed relationships through the existing contract. The target was a gain of at least 1 percentage point in Graph F1. Fidelity was judged unfaithful." },
    { title: "Round 4 · Minimal grounded extraction", disposition: "Untested",
      finding: "Test one extraction pass with grounding and duplicate removal. The target was a gain of at least 0.5 percentage points in Graph F1. Fidelity was uncertain." },
  ],
  events: [
    { at: "2026-12-06T23:23:21Z", role: "evaluator", kind: "baseline", title: "Seal the empty-graph baseline",
      detail: "The canonical Evaluation completed on the 34-case development roster." },
    { at: "2026-12-06T23:30:54Z", role: "coordinator", to: "coding", kind: "commitment", title: "Commit grounded single-pass extraction",
      detail: "The first round tested model-proposed claims with deterministic grounding." },
    { at: "2026-12-06T23:50:46Z", role: "evaluator", to: "coordinator", kind: "admission", title: "Round 1 initial fidelity review is uncertain",
      detail: "The campaign retained the sealed initial attempt and commissioned a correction." },
    { at: "2026-12-06T23:58:54Z", role: "evaluator", to: "coordinator", kind: "blocker", title: "Round 1 correction is judged unfaithful",
      detail: "Both attempts stayed untested in the original campaign." },
    { at: "2026-12-07T00:07:28Z", role: "coordinator", to: "coding", kind: "commitment", title: "Commit extraction with filtering and supersession",
      detail: "The second round extended deterministic processing to duplicates and explicit supersession." },
    { at: "2026-12-07T00:35:24Z", role: "evaluator", to: "coordinator", kind: "admission", title: "Round 2 initial fidelity review is uncertain",
      detail: "A correction was opened under the same scientific commitment." },
    { at: "2026-12-07T00:51:39Z", role: "evaluator", to: "coordinator", kind: "blocker", title: "Round 2 correction remains uncertain",
      detail: "The campaign recorded the round as untested." },
    { at: "2026-12-07T01:13:53Z", role: "coordinator", to: "coding", kind: "commitment", title: "Commit a minimum delivery probe",
      detail: "Round 3 narrowed the design to getting a correctly attributed relationship to the scorer." },
    { at: "2026-12-07T01:23:41Z", role: "evaluator", to: "coordinator", kind: "blocker", title: "Round 3 attempt is judged unfaithful",
      detail: "The initial attempt stayed untested." },
    { at: "2026-12-07T01:31:24Z", role: "coordinator", to: "coding", kind: "commitment", title: "Commit minimal grounded extraction",
      detail: "Round 4 returned to one bounded extraction pass with deterministic grounding." },
    { at: "2026-12-07T01:52:37Z", role: "evaluator", to: "coordinator", kind: "admission", title: "Round 4 fidelity review is uncertain",
      detail: "The final attempt stayed untested." },
    { at: "2026-12-07T01:52:41Z", role: "coordinator", kind: "decision", title: "Close after four rounds",
      detail: "The campaign reached its round limit. The sealed starter remained incumbent." },
    { role: "evaluator", kind: "recovery", title: "Measure the six sealed implementations in a separate recovery",
      detail: "The recovery used the sealed starter as comparator for every attempt. Performance-blind fidelity review remained uncertain for all six and the recovery had no promotion authority." },
  ],
};
