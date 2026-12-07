import type { ResearchEvent } from "./campaigns";

export const starterV4ArchiveId = "917b44b7a12f8d1f";

export const starterV4Recovery = {
  id: "90cc0ebab1c59119",
  label: "Round 2 · Operator-assisted recovery",
};

export const starterV4RecoveryArchive = "#archive-ebee4ce2e97178d8";

export const starterV4Closeout: ResearchEvent[] = [
  { role: "evaluator", kind: "baseline", title: "Start with an empty relationship graph",
    detail: "The sealed starter-v4 returned a valid empty graph without inference. Graph F1, Evidence-adjusted F1 and proof completion were all zero on the 34 qualified development Cases." },
  { role: "coordinator", kind: "commitment", title: "Round 1 · Establish a foundational extraction capability",
    detail: "The team proposed one DeepSeek Flash pass over the full ordered Sources. The model would emit an array of attributed claims and interpret supersession. Deterministic checks would discard invalid relationship types, endpoints, Source references and nonverbatim Evidence. The hypothesis required a Graph F1 gain of 5 percentage points and no Evidence-adjusted F1 regression." },
  { role: "evaluator", kind: "evaluation", title: "Round 1 · Measure the foundational implementation",
    detail: "The sealed candidate delivered results on all 34 Cases. Against the empty starter, it scored 90.58% Graph F1, 84.85% Evidence-adjusted F1 and 52.11% proof completion." },
  { role: "evaluator", kind: "admission", title: "Round 1 · Independent review identifies contract deviations",
    detail: "The candidate used the expected single-pass inference and deterministic filter, but omitted the requested output cap, silently shortened Sources and asked the model for a JSON object. Its test accepted those behaviours. The measured result remained exploratory, the hypothesis stayed untested, and the starter remained incumbent." },
  { role: "coordinator", kind: "revision", title: "Round 2 · Return to the empty starter to test fidelity",
    detail: "The team branched from the original starter to avoid inheriting the deviations. It committed to full Source text or explicit overflow rejection, a 2,048-token request cap, a completed plain JSON array and the same mechanical validation. It set support at a Graph F1 gain of at least 80 percentage points, with an Evidence-adjusted F1 gain of at least 70 points. A Graph F1 gain of 30 points or less would disconfirm the hypothesis." },
  { role: "evaluator", kind: "blocker", title: "Round 2 · The acceptance substitute blocks both attempts",
    detail: "The initial attempt and correction each passed 13 sealed application tests. The two protected acceptance scenarios returned a tool call to applications expecting plain JSON text. Neither attempt reached Evaluation in the original campaign." },
  { role: "evaluator", kind: "recovery", title: "Operator-assisted recovery · Recheck the exact sealed candidates",
    detail: "Offline tests kept the expected output fixed and returned it in the requested JSON format. Both implementations then passed both protected scenarios. Under a separate owner grant, the native evaluator measured the initial attempt against the same empty starter on all 34 Cases." },
  { role: "evaluator", kind: "decision", title: "Recovery · Retain the measurement as exploratory",
    detail: "The initial attempt scored 91.24% Graph F1, 84.86% Evidence-adjusted F1 and 43.66% proof completion. A DeepSeek wallet metadata failure closed the recovery before independent review had a verdict or the correction reached Evaluation. The original Round 2 disposition remains untested." },
  { role: "coordinator", kind: "decision", title: "Owner closes the original campaign",
    detail: "The owner ended this campaign to prepare a fresh start with the consolidated workflow. The sealed starter remained incumbent." },
];
