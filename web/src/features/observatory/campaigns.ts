import { opusRetainedMeasurement, type RetainedMeasurementSet } from "./retainedMeasurements";
import { advisoryReadinessCampaigns } from "./advisoryReadiness";
import { agenticDeepSeekCampaign, agenticOpusCampaign } from "./agenticDiscovery";
import { starterDiscoveryCampaign } from "./starterDiscovery";

export const roles = {
  coordinator: "Coordinator",
  analyst: "Research Analyst",
  designer: "Intervention Designer",
  coding: "Coding Agent",
  evaluator: "Independent Eval Harness",
} as const;

export type Role = keyof typeof roles;
export type EventKind = "baseline" | "finding" | "proposal" | "inquiry" | "question" |
  "response" | "revision" | "rfi" | "commitment" | "implementation" | "admission" |
  "evaluation" | "blocker" | "recovery" | "decision";

export type ResearchEvent = {
  role: Role;
  kind: EventKind;
  title: string;
  detail: string;
  at?: string;
  to?: Role;
};

export type Disposition = "Draft only" | "Untested" | "Refuted" | "Disconfirmed" | "Inconclusive" |
  "Supported" | "Completed feasibility pair" | "Awaiting outcome";

export type Intervention = {
  title: string;
  disposition: Disposition;
  finding: string;
  paired?: { baseline: number; candidate: number; metric: string; scope: string };
};

export type Resources = {
  elapsed_seconds?: number | null;
  requests?: number | null;
  remaining_requests?: number | null;
  remaining_usd?: number | null;
  receipt_usd?: number | null;
  ledger_usd?: number | null;
};

export type Campaign = {
  id: string;
  title: string;
  era: string;
  problem: string;
  conclusion: string;
  incumbent: string;
  baseline?: string;
  retainedMeasurements?: RetainedMeasurementSet;
  interventions: Intervention[];
  resources: Resources;
  costBasis?: string;
  events: ResearchEvent[];
};

export const campaigns: Campaign[] = [
  {
    id: "autonomous-opencode", title: "From source attribution to a coding boundary",
    era: "Autonomous campaign · December 2026",
    problem: "Can the pipeline recover more supporting quotations while preserving already-correct relationships?",
    conclusion: "Two hypotheses were committed. Independent review blocked the first implementation and the coding relay blocked the second. Both remain untested.",
    incumbent: "Hackathon Baseline retained",
    baseline: "Independent baseline · Evidence-adjusted F1 0.8524 · six development Cases",
    resources: { elapsed_seconds: 1424, requests: 218, remaining_requests: 562,
      remaining_usd: 45.862030608, receipt_usd: 1.710219526, ledger_usd: 28.577969392 },
    costBasis: "Receipt usage priced at the published tariff. Remaining authority is measured at closure.",
    interventions: [
      { title: "Bind each quotation to exactly one Source", disposition: "Untested",
        finding: "The correction passed all trusted regression and acceptance tests. Independent review still found ambiguous quotations retained when several Sources matched." },
      { title: "Carry the original quote through canonical state", disposition: "Untested",
        finding: "The second commitment moved the proposed change downstream. The relay rejected an oversized request before the agent edited code." },
    ],
    events: [
      { role: "evaluator", kind: "baseline", title: "Baseline scored on six development Cases",
        detail: "Evidence-adjusted F1 was 0.8524 and half of the assessed proofs were complete." },
      { role: "designer", kind: "proposal", to: "coordinator", title: "Require unique Source attribution",
        detail: "A retained quotation would have to appear verbatim in exactly one Source." },
      { role: "coordinator", kind: "commitment", to: "coding", title: "Commit the extraction intervention",
        detail: "The treatment needed a gain of 0.02 Evidence-adjusted F1 and 0.10 proof completion, while preserving correct relationships and available Cases." },
      { role: "coding", kind: "implementation", to: "evaluator", title: "First implementation reaches trusted tests",
        detail: "It passed both acceptance scenarios and 80 of 81 trusted regression tests." },
      { role: "coding", kind: "recovery", to: "evaluator", title: "Same-round correction passes all trusted tests",
        detail: "The harness allowed one bounded correction under the original scientific commitment." },
      { role: "evaluator", kind: "admission", to: "coordinator", title: "Independent review rejects ambiguous quotations",
        detail: "The corrected implementation still retained a quote when multiple Sources matched. No candidate Evaluation was launched." },
      { role: "coordinator", kind: "revision", to: "coding", title: "Move the intervention downstream",
        detail: "The next commitment proposed preserving the extraction-emitted quotation and Source identity through canonical state. It drew on baseline evidence after the admission failure." },
      { role: "coding", kind: "blocker", to: "coordinator", title: "Request envelope stops coding before the first edit",
        detail: "After eight dispatched requests, the next request exceeded the relay size limit and was blocked before dispatch." },
      { role: "coordinator", kind: "decision", title: "Close both rounds as untested",
        detail: "No candidate was admitted, so no paired treatment score exists. The baseline remained incumbent." },
    ],
  },
  starterDiscoveryCampaign,
  agenticDeepSeekCampaign,
  agenticOpusCampaign,
  opusRetainedMeasurement,
  ...advisoryReadinessCampaigns,
  {
    id: "paired-prompt", title: "The prompt change that lost relationships",
    era: "Completed paired experiment · December 2026",
    problem: "Would asking for more supporting quotations and earlier canonical names make the extracted relationships better evidenced?",
    conclusion: "The independently admitted change lost correct relationships and disconfirmed the precommitted hypothesis.",
    incumbent: "Hackathon Baseline retained",
    baseline: "Verified comparator · 34 development Conditions across 19 documentary families",
    resources: { elapsed_seconds: 405, requests: 107, remaining_requests: 817,
      remaining_usd: 32.054310160, receipt_usd: 0.241886148, ledger_usd: 5.752030800 },
    costBasis: "Receipt usage valued at peak rates for the follow-on grant. The historical comparator was recovered without new requests.",
    interventions: [
      { title: "More distinct quotations and earlier canonical names", disposition: "Disconfirmed",
        finding: "Evidence-adjusted F1 fell by 0.05094. The bundled intervention also increased missed relationships from 8 to 18.",
        paired: { baseline: 0.86432, candidate: 0.81338, metric: "Evidence-adjusted F1",
          scope: "34 protocol-matched development Conditions · bundled prompt change" } },
    ],
    events: [
      { role: "evaluator", kind: "baseline", title: "Verified the retained comparator",
        detail: "The independently retained comparator covered 34 development Conditions across 19 documentary families." },
      { role: "coordinator", kind: "commitment", to: "coding", title: "Precommit the combined prompt change",
        detail: "The hypothesis required at least a 0.01 increase in Evidence-adjusted F1. An effect at or below zero would disconfirm it." },
      { role: "coding", kind: "implementation", to: "evaluator", title: "Seal the extraction prompt change",
        detail: "The coding agent changed the prompt to request additional distinct quotations and use earlier canonical names for some references." },
      { role: "evaluator", kind: "admission", title: "Admit the candidate for paired testing",
        detail: "Trusted admission accepted the sealed implementation. The protected evaluator then ran the treatment against the retained comparator." },
      { role: "evaluator", kind: "evaluation", to: "coordinator", title: "Paired Evaluation disconfirms the hypothesis",
        detail: "Evidence-adjusted F1 went from 0.86432 to 0.81338. Graph F1 went from 0.92920 to 0.87963." },
      { role: "coordinator", kind: "decision", title: "Retain the incumbent",
        detail: "The candidate failed the regression guardrail and was ineligible for promotion." },
    ],
  },
  {
    id: "architectural-inquiries", title: "When architectural evidence could not clear readiness",
    era: "Autonomous campaign · December 2026",
    problem: "Can a focused second query fill missing relationship proofs within the existing extraction contract?",
    conclusion: "The Coordinator declined the draft after both read-only inquiry replies failed their acceptance contract.",
    incumbent: "Hackathon Baseline retained",
    baseline: "Independent baseline · Evidence-adjusted F1 0.8685 · six development Cases",
    resources: { elapsed_seconds: 809, requests: 70, ledger_usd: 1.275385336 },
    interventions: [{ title: "Source-bound quotations with a focused re-query", disposition: "Draft only",
      finding: "Forensic inspection found two constraints. Source-specific verbatim validation already existed, and a re-query would change an independent single-request test contract. The readiness gate had no accepted finding." }],
    events: [
      { role: "evaluator", kind: "baseline", title: "Baseline scored on six development Cases",
        detail: "Evidence-adjusted F1 was 0.8685. Proof completion was 0.4375." },
      { role: "analyst", kind: "finding", to: "designer", title: "Proof gaps cluster in role evidence",
        detail: "The Analyst identified gaps in supporting quotations and missing parent relationships." },
      { role: "designer", kind: "proposal", to: "coordinator", title: "Propose a focused re-query for unsupported edges",
        detail: "The advisory draft targeted a gain of 0.03 Evidence-adjusted F1 and 0.1875 proof completion." },
      { role: "coordinator", kind: "question", to: "coding", title: "Ask where the re-query can safely enter the pipeline",
        detail: "Two read-only inquiries scoped pipeline order, Source identity, quote validation, and existing provider-call contracts." },
      { role: "coding", kind: "response", to: "coordinator", title: "Inquiry replies identify potential constraints",
        detail: "Offline inspection found existing verbatim validation and a single-request contract. The replies failed the frozen format and size requirements, leaving the findings unavailable to the campaign." },
      { role: "coordinator", kind: "blocker", title: "Readiness cannot use either reply",
        detail: "The Coordinator had no accepted architectural finding on which to base a revision or commitment." },
      { role: "coordinator", kind: "decision", title: "Decline before scientific commitment",
        detail: "The proposal stayed a draft. Candidate implementation, admission, and paired Evaluation were never reached." },
    ],
  },
  {
    id: "exact-feasibility", title: "Two protected exact-scoring pairs",
    era: "Completed paired feasibility pilots · December 2026",
    problem: "Can a sealed implementation get through independent admission and protected exact-scoring Evaluation?",
    conclusion: "The owner-assisted and autonomous pilots each completed a protected pair. Both recorded a Graph F1 change of zero. Evidence-adjusted improvement remained outside these feasibility tests.",
    incumbent: "Baseline retained",
    baseline: "Each candidate was evaluated against its own protected comparator",
    resources: { requests: 33, receipt_usd: 0.072350736 },
    costBasis: "Combined receipt-based peak-rate estimate for the two completed operations.",
    interventions: [
      { title: "Owner-assisted scope recovery", disposition: "Completed feasibility pair",
        finding: "The owner restored a protected test before independent admission. The protected pair recorded zero change in Graph F1." },
      { title: "Autonomous coding pilot", disposition: "Completed feasibility pair",
        finding: "The sealed coding-agent result passed independent admission. The protected pair recorded zero change in Graph F1." },
    ],
    events: [
      { role: "evaluator", kind: "admission", to: "coordinator", title: "Trusted scope rejects a protected test edit",
        detail: "The initial seal could not proceed to paired scoring because it modified protected test material." },
      { role: "coordinator", kind: "recovery", to: "evaluator", title: "Owner restores the protected test in a separate seal",
        detail: "The owner-assisted recovery passed independent admission and reached a protected paired Evaluation." },
      { role: "evaluator", kind: "evaluation", title: "Owner-assisted pair records zero Graph F1 change",
        detail: "The exact-scoring feasibility pair verified the end-to-end path." },
      { role: "coding", kind: "implementation", to: "evaluator", title: "Autonomous coding produces an admissible seal",
        detail: "A later pilot implemented the owner-specified intervention and passed independent admission." },
      { role: "evaluator", kind: "evaluation", title: "Autonomous pair records zero Graph F1 change",
        detail: "Exact scoring verified the autonomous route to a protected pair. The feasibility test did not measure Evidence-adjusted improvement." },
    ],
  },
];
