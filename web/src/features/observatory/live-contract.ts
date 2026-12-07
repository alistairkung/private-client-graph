export const metricNames = {
  graph_f1: "Graph F1",
  evidence_adjusted_f1: "Evidence-adjusted F1",
  proof_completion: "Proof completion",
  evidence_support: "Evidence support",
  multi_source_coverage: "Multi-source coverage",
} as const;

export type Metric = keyof typeof metricNames;

export type Evaluation = {
  id: string;
  benchmark: string;
  cases: number;
  completed_at: string;
  graph_f1: number | null;
  evidence_adjusted_f1: number | null;
  proof_completion: number | null;
  application_usd: number | null;
  research_ledger_usd: number;
};

export type Round = {
  id: string;
  committed_at: string;
  hypothesis: { metric: Metric; support_at_least: number; disconfirm_at_most: number; direction: "increase" | "decrease" };
  topic?: "extract_canonicalize" | null;
  exploratory: boolean;
  attempts: ("started" | "sealed" | "failed" | "eligible_for_evaluation")[];
  review: "pending" | "faithful" | "unfaithful" | "uncertain";
  disposition?: "untested" | "disconfirmed" | "inconclusive" | "supported" | null;
  promotion: boolean;
  evaluation?: string | null;
  comparator?: string | null;
  deltas: Partial<Record<Metric, number>>;
};

export type LiveCampaign = {
  id: string;
  started_at: string;
  baseline: string | null;
  incumbent: string | null;
  rounds: Round[];
  evaluations: Evaluation[];
};

export type ArchiveEntry = Pick<LiveCampaign, "id" | "started_at">;
