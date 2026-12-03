import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { CompletenessAudit, RunDetail, RunObservation } from "../shared/contracts";
import { CompletenessOutputs } from "./CompletenessOutputs";
import { RelationshipEvidence } from "./RelationshipEvidence";
import { RetainedStageOutputs } from "./RetainedStageOutputs";

const parentDeed = {
  source_name: "Alex", relationship_type: "settlor_of", target_name: "Birch Trust",
  source_id: "S1", supporting_text: "Alex establishes the Birch Trust.",
};
const notice = { ...parentDeed, source_id: "S2" };
const condition = {
  source_name: "Alex", relationship_type: "settlor_of", target_name: "Birch Trust",
  kind: "condition", quotations: [{ source_id: "S3", supporting_text: "Delivery must follow approval." }],
  explanation: "The Sources do not confirm delivery.",
};

it("distinguishes rejected proposals from valid additions withheld by graph fallback", () => {
  const audit: CompletenessAudit = {
    parent_run_id: "verified-parent", status: "fallback", eligible_relationship_ids: ["r001"], unresolved: [],
    attempt_id: null, receipt_sha256: null, request_sha256: null, returned_model: null,
    failure_detail: "Additive graph construction failed.", search_plan: [], searches: [],
    selection_receipt_sha256: null, selection_request_sha256: null,
    proposed: [
      { relationship_id: "r001", source_id: "S1", quotation: "A proposed quote.", explanation: "Provides authority." },
      { relationship_id: "r001", source_id: "S2", quotation: "A verified quote.", explanation: "Supplies the date." },
    ],
    published_indices: [], duplicate_indices: [], rejections: [
      { index: 0, reason: "outside_returned_passages", detail: "Quotation is outside the returned passages." },
    ],
  };
  render(<CompletenessOutputs audit={audit} parentExperimentId="experiment" />);
  const rejected = screen.getByText("r001 · S1 · Rejected").closest("li")!;
  expect(within(rejected).getByText("Quotation is outside the returned passages.")).toBeVisible();
  expect(screen.getByText("r001 · S2 · Unpublished")).toBeVisible();
  expect(screen.getByText(/0 additions · 0 duplicates · 1 rejected/)).toBeVisible();
});

it("groups original worker outputs and merge provenance by Condition, retaining failed stages", async () => {
  const user = userEvent.setup();
  const observations = [
    {
      id: "c0", benchmark: { family: "C", condition: "C0" },
      parallel_discovery: {
        pair_seconds: 1.2,
        workers: [
          { role: "graph_worker", attempt_id: "c0-graph", status: "completed", payload: { relationships: [parentDeed], findings: [] }, failure_detail: null },
          { role: "evidence_worker", attempt_id: "c0-evidence", status: "completed", payload: { relationships: [notice, parentDeed], findings: [condition] }, failure_detail: null },
        ],
        merge: {
          retained_candidates: [parentDeed, notice], duplicates_removed: 1, unresolved_challenges: [condition],
          directed_conflicts: [], failure_detail: null, attempt_ids: ["c0-graph", "c0-evidence"], pair_seconds: 1.2,
        },
      },
    },
    {
      id: "c1", benchmark: { family: "C", condition: "C1" },
      parallel_discovery: {
        pair_seconds: 2.4,
        workers: [
          { role: "graph_worker", attempt_id: "c1-graph", status: "completed", payload: { relationships: [], findings: [] }, failure_detail: null },
          { role: "evidence_worker", attempt_id: "c1-evidence", status: "parse_error", payload: null,
            failure_detail: "Invalid worker output.", raw_response: { payload: { findings: "malformed" } } },
        ],
        merge: null,
      },
    },
    {
      id: "c2", benchmark: { family: "C", condition: "C2" },
      parallel_discovery: {
        pair_seconds: null,
        workers: [],
        merge: {
          retained_candidates: [parentDeed], duplicates_removed: 0, unresolved_challenges: [], directed_conflicts: [],
          failure_detail: "The supporting quotation is missing from the Source.", attempt_ids: [], pair_seconds: null,
        },
      },
    },
  ];
  const attempts = [
    { attempt_id: "c0-graph", status: "completed", request: { stage: "graph_worker" } },
    { attempt_id: "judge-1", status: "completed", request: { stage: "Evidence judge" }, response: { payload: { verdict: "equivalent" } } },
  ];
  render(<RetainedStageOutputs run={{ observations, attempts } as unknown as RunDetail} />);
  await user.click(screen.getByText("Retained stage outputs"));
  const conditionOutputs = (label: string) => within(screen.getByText(label).parentElement!);
  const c0 = conditionOutputs("C · C0");
  expect(c0.getByText("Graph Worker · completed")).not.toBeVisible();
  await user.click(c0.getByText("C · C0"));
  await user.click(c0.getByText("Graph Worker · completed"));
  const graph = within(c0.getByText("Graph Worker · completed").parentElement!);
  expect(graph.getByRole("row", { name: /S1 Alex establishes/ })).toBeVisible();
  expect(graph.queryByRole("row", { name: /S2/ })).not.toBeInTheDocument();
  await user.click(c0.getByText("Evidence Worker · completed"));
  const evidence = within(c0.getByText("Evidence Worker · completed").parentElement!);
  expect(evidence.getByRole("row", { name: /S2 Alex establishes/ })).toBeVisible();
  expect(evidence.getByText(condition.explanation)).toBeVisible();
  expect(evidence.getByText(condition.quotations[0].supporting_text)).toBeVisible();
  await user.click(c0.getByText("Deterministic Merge"));
  const merge = within(c0.getByText("Deterministic Merge").parentElement!);
  const candidates = within(merge.getByRole("table", { name: "Final retained candidates and pooled evidence" }));
  expect(candidates.getByRole("row", { name: /S1 Alex establishes/ })).toBeVisible();
  expect(candidates.getByRole("row", { name: /S2 Alex establishes/ })).toBeVisible();
  expect(merge.getByText("Duplicate evidence rows removed · 1")).toBeVisible();
  expect(merge.getByText("Unresolved challenges")).toBeVisible();
  expect(merge.getByText(condition.explanation)).toBeVisible();
  expect(screen.queryByText("graph_worker · c0-graph · completed")).not.toBeInTheDocument();
  expect(screen.getByText("Evidence judge · judge-1 · completed")).toBeVisible();

  const c1 = conditionOutputs("C · C1");
  await user.click(c1.getByText("C · C1"));
  expect(c1.getByText("Worker pair elapsed time · 2.40 s")).toBeVisible();
  await user.click(c1.getByText("Graph Worker · completed"));
  expect(c1.getByText("Original relationship candidates · None")).toBeVisible();
  await user.click(c1.getByText("Evidence Worker · parse error"));
  expect(c1.getByText("Invalid worker output.")).toBeVisible();
  expect(c1.getByText("No structured worker output was retained.")).toBeVisible();
  await user.click(c1.getByText("Retained provider response"));
  expect(c1.getByText(/"findings": "malformed"/)).toBeVisible();
  await user.click(c1.getByText("Deterministic Merge"));
  expect(c1.getByText("No deterministic merge was retained.")).toBeVisible();

  const c2 = conditionOutputs("C · C2");
  await user.click(c2.getByText("C · C2"));
  await user.click(c2.getByText("Deterministic Merge"));
  expect(c2.getByText(/Validation failure · The supporting quotation is missing/)).toBeVisible();
});

it("preserves the flat retained attempts for a historical Run", async () => {
  const user = userEvent.setup();
  const attempts = [{ attempt_id: "original", status: "completed", request: { stage: "Extraction" }, response: { payload: { relationships: [] } } }];
  render(<RetainedStageOutputs run={{ observations: [], attempts } as unknown as RunDetail} />);

  await user.click(screen.getByText("Retained stage outputs"));
  await user.click(screen.getByText("Extraction · original · completed"));
  expect(screen.getByText(/"relationships": \[\]/)).toBeVisible();
  expect(screen.queryByText(/Graph Worker/)).not.toBeInTheDocument();
});

const reconciledObservation = {
  id: "db000", benchmark: { family: "D", condition: "DB000", outcome: "scored",
    expected_relationships: [], proof_targets: [] },
  relationships: [],
  parallel_discovery: {
    pair_seconds: 1.2,
    workers: [{
      role: "graph_worker", attempt_id: "db000-graph", status: "completed", failure_detail: null,
      payload: { relationships: [{
        source_name: "Orla Vennick", relationship_type: "parent_of", target_name: "Orla Vennick",
        source_id: "S1", supporting_text: "I am the child of Tobin Keldrow.",
      }], findings: [] },
    }],
    merge: null,
  },
  reconciliation: {
    status: "completed", attempt_id: "db000-reconciler", failure_detail: null,
    inputs: [{ reference: "g-c1", role: "graph_worker", kind: "candidate", index: 0 }],
    evidence: [{
      reference: "q1", source_id: "S1", supporting_text: "I am the child of Tobin Keldrow.",
      occurrences: [
        { role: "graph_worker", item_reference: "g-c1", attempt_id: "db000-graph", quotation_index: null },
        { role: "evidence_worker", item_reference: "e-f1", attempt_id: "db000-evidence", quotation_index: 0 },
      ],
    }],
    decisions: [{
      inputs: ["g-c1"], disposition: "correct",
      relationship: { source_name: "Tobin Keldrow", relationship_type: "parent_of", target_name: "Orla Vennick" },
      attachments: ["q1"], rationale: "The statement identifies Tobin as Orla's parent.",
      rationale_evidence: ["q1"], context_sources: [],
    }, {
      inputs: ["g-f1"], disposition: "unresolved",
      relationship: null, attachments: [], rationale: "The delivery date is missing.",
      rationale_evidence: ["q1"], context_sources: ["S2"],
    }],
  },
};

it("shows Hybrid selections and independently derived processing for the same Condition", async () => {
  const user = userEvent.setup();
  const original = reconciledObservation.reconciliation;
  const response = { ...original, decisions: null,
    final_supported: { relationships: [{ relationship: original.decisions[0].relationship, anchor: "g-c1",
      evidence_refs: ["q1"], rationale: "The signed statement identifies the parent." }], unresolved: [] },
    deterministic_processing: { status: "constructed", retained: [], added: [], omitted: [], corrections: [{
      anchor: "g-c1", original: ["Orla Vennick", "parent_of", "Orla Vennick"],
      final: ["Tobin Keldrow", "parent_of", "Orla Vennick"],
    }] },
  };
  const run = { observations: [{ ...reconciledObservation, reconciliation: response }] } as unknown as RunDetail;
  render(<RetainedStageOutputs run={run} />);
  await user.click(screen.getByText("Retained stage outputs"));
  await user.click(screen.getByText("D · DB000"));
  const reconcilerSummary = screen.getByText("Hybrid Reconciler · completed");
  await user.click(reconcilerSummary);
  await user.click(screen.getByText("Tobin Keldrow · parent of · Orla Vennick"));
  expect(within(reconcilerSummary.parentElement!).getByText("I am the child of Tobin Keldrow.")).toBeVisible();
  expect(screen.getByText(/Evidence Worker · e-f1 · quotation 1 · attempt db000-evidence/)).toBeVisible();
  await user.click(screen.getByText("Deterministic Processing"));
  expect(screen.getByText("Canonical graph constructed.")).toBeVisible();
  expect(screen.getByText(/g-c1 · Orla Vennick · parent of · Orla Vennick → Tobin Keldrow/)).toBeVisible();
});

it("shows Condition-specific reconciliation decisions and their worker origins beside inherited outputs", async () => {
  const user = userEvent.setup();
  const attempts = [{ attempt_id: "db000-reconciler", request: { stage: "reconciliation" }, status: "completed" }];
  const failedObservation = {
    ...reconciledObservation, id: "d1", benchmark: { family: "D", condition: "D1" }, parallel_discovery: null,
    reconciliation: { status: "parse_error", attempt_id: "d1-reconciler", failure_detail: "Malformed decisions.",
      inputs: [], decisions: null, evidence: [], raw_response: { decisions: "not a list" } },
  };
  render(<RetainedStageOutputs run={{ observations: [reconciledObservation, failedObservation], attempts } as unknown as RunDetail} />);

  await user.click(screen.getByText("Retained stage outputs"));
  await user.click(screen.getByText("D · DB000"));
  const workerSummary = screen.getByText("Graph Worker · completed");
  await user.click(workerSummary);
  const originalWorker = within(workerSummary.parentElement!);
  expect(originalWorker.getByRole("row", { name: /g-c1 Orla Vennick parent_of Orla Vennick/ })).toBeVisible();
  expect(screen.queryByText("Deterministic Merge")).not.toBeInTheDocument();
  expect(screen.queryByText("reconciliation · db000-reconciler · completed")).not.toBeInTheDocument();
  await user.click(screen.getByText("Reconciler · completed"));
  const corrected = screen.getByText("Correct · Tobin Keldrow · parent of · Orla Vennick");
  await user.click(corrected);
  const decision = within(corrected.parentElement!);
  expect(decision.getByText("The statement identifies Tobin as Orla's parent.")).toBeVisible();
  expect(decision.getByText(/g-c1 · Graph Worker candidate · Orla Vennick · parent of · Orla Vennick/)).toBeVisible();
  const quote = decision.getByText("I am the child of Tobin Keldrow.").closest("li")!;
  expect(within(quote).getByText("Graph Worker · g-c1 · attempt db000-graph")).toBeVisible();
  expect(within(quote).getByText("Evidence Worker · e-f1 · quotation 1 · attempt db000-evidence")).toBeVisible();

  await user.click(screen.getByText("Unresolved"));
  const unresolved = within(screen.getByText("Unresolved").parentElement!);
  expect(unresolved.getByText("The delivery date is missing.")).toBeVisible();
  expect(unresolved.getByText("Documentary rationale quotations")).toBeVisible();
  expect(unresolved.queryByText("Attached quotations")).not.toBeInTheDocument();

  await user.click(screen.getByText("D · D1"));
  await user.click(screen.getByText("Reconciler · parse error"));
  expect(screen.getByText("Malformed decisions.")).toBeVisible();
  await user.click(screen.getByText("Retained reconciliation response"));
  expect(screen.getByText(/"decisions": "not a list"/)).toBeVisible();
});

it("opens the matching reconciliation decision from the selected relationship evidence", async () => {
  const user = userEvent.setup();
  render(<RelationshipEvidence observation={reconciledObservation as unknown as RunObservation}
    edge={["Tobin Keldrow", "parent_of", "Orla Vennick"]} onBack={() => {}} />);

  await user.click(screen.getByText("Correct · Tobin Keldrow · parent of · Orla Vennick"));
  expect(screen.getByText("The statement identifies Tobin as Orla's parent.")).toBeVisible();
  expect(screen.getByText("Evidence Worker · e-f1 · quotation 1 · attempt db000-evidence")).toBeVisible();
  expect(screen.queryByText("Unresolved")).not.toBeInTheDocument();
});

it("shows pruned relationships, uncertain flags, and exact citations alongside the parent stages", async () => {
  const user = userEvent.setup();
  const run = {
    experiment_id: "child-experiment",
    plan: { preview: { proposal: { retained_experiment_id: "parent-experiment" } } },
    attempts: [{ attempt_id: "reflector-c0", request: { stage: "reflection" }, status: "completed" }],
    observations: [{
      ...reconciledObservation,
      reconciliation: null,
      parallel_discovery: {
        ...reconciledObservation.parallel_discovery,
        merge: { retained_candidates: [parentDeed], unresolved_challenges: [], directed_conflicts: [],
          duplicates_removed: 0, failure_detail: null, attempt_ids: [], pair_seconds: 1.2 },
      },
      reflection: {
        parent_run_id: "parent", status: "completed", attempt_id: "reflector-c0", failure_detail: null,
        decisions: [{
          relationship_id: "r1", relationship: parentDeed, status: "remove", rationale: "The instrument was superseded.",
          citations: [{ source_id: "S1", quotation: "Alex’s mandate\nended effective 15 May." },
            { source_id: "S2", quotation: "This replaces the prior deed." }], citation_origin: "both",
        }, {
          relationship_id: "r2", relationship: { ...parentDeed, source_name: "Rhea", relationship_type: "beneficiary_of" },
          status: "unresolved", rationale: "Two deeds fit the reference.", citations: [], citation_origin: null,
        }],
      },
    }],
  } as unknown as RunDetail;
  render(<RetainedStageOutputs run={run} />);

  await user.click(screen.getByText("Retained stage outputs"));
  await user.click(screen.getByText("D · DB000"));
  expect(screen.getByText("Graph Worker · completed")).toBeVisible();
  await user.click(screen.getByText("Parent Deterministic Merge"));
  expect(screen.getByRole("row", { name: /S1 Alex establishes/ })).toBeVisible();
  await user.click(screen.getByText("Reflector · Pruned graph published"));
  expect(screen.getByRole("link", { name: "Parent Run parent" })).toHaveAttribute("href", "#workspace=parent-experiment&run=parent");
  expect(screen.getByText("1 relationship removed from the parent graph.")).toBeVisible();
  expect(screen.queryByText("reflection · reflector-c0 · completed")).not.toBeInTheDocument();
  await user.click(screen.getByText("Removed · Alex · settlor of · Birch Trust"));
  expect(screen.getByText("Worker-recovered and newly identified Source quotations")).toBeVisible();
  const citations = within(screen.getByRole("list", { name: "Reflector citations" }));
  expect(citations.getByText("Source S1").querySelector("blockquote")?.textContent).toBe("Alex’s mandate\nended effective 15 May.");
  expect(citations.getByText("Source S2")).toHaveTextContent("This replaces the prior deed.");
  await user.click(screen.getByText("Unresolved · Rhea · beneficiary of · Birch Trust"));
  expect(screen.getByText("Two deeds fit the reference.")).toBeVisible();
  expect(screen.getByText(/documentary basis uncertain.*carried forward/)).toBeVisible();
});

it.each([
  ["inherited_unavailable", "Parent graph unavailable", null, "The Reflector requires a published parent graph."],
  ["uncertain", "Provider outcome uncertain", "reserved", "The reserved attempt counts toward the budget."],
  ["decision_error", "Decision validation failed", "failed", "The quotation was missing from the cited Source."],
  ["completed", "Unchanged graph published", "unchanged", "The Reflector returned no decisions."],
] as const)("distinguishes the retained %s outcome", async (status, label, attemptId, detail) => {
  const user = userEvent.setup();
  const reflection = {
    parent_run_id: "parent", status, attempt_id: attemptId,
    failure_detail: status === "decision_error" ? detail : null,
    decisions: status === "completed" ? [] : null,
    raw_response: status === "decision_error" ? { decisions: "malformed" } : null,
  };
  render(<RetainedStageOutputs run={{ experiment_id: "experiment", observations: [{
    ...reconciledObservation, parallel_discovery: null, reconciliation: null, reflection,
  }] } as unknown as RunDetail} />);
  await user.click(screen.getByText("Retained stage outputs"));
  await user.click(screen.getByText("D · DB000"));
  await user.click(screen.getByText(`Reflector · ${label}`));
  expect(screen.getByText(detail)).toBeVisible();
  if (status !== "completed") expect(screen.getByText("The child graph is unavailable.")).toBeVisible();
  if (attemptId) expect(screen.getByText(`Attempt ${attemptId}`)).toBeVisible();
  else expect(screen.queryByText(/^Attempt /)).not.toBeInTheDocument();
  expect(screen.queryByText(/relationship removed/)).not.toBeInTheDocument();
  if (status === "decision_error") {
    await user.click(screen.getByText("Retained Reflector response"));
    expect(screen.getByText(/"decisions": "malformed"/)).toBeVisible();
  }
});

it("shows a retained Reflector call and proposed decisions while the child graph awaits publication", async () => {
  const user = userEvent.setup();
  const reflection = {
    parent_run_id: "parent", status: "awaiting_publication", attempt_id: "retained", failure_detail: null,
    decisions: [{
      relationship_id: "r1", status: "remove", relationship: parentDeed, rationale: "The newer instrument controls.",
      citations: [{ source_id: "S2", quotation: "This supersedes the earlier deed." }],
      citation_origin: "source_only",
    }, {
      relationship_id: "r2", status: "unresolved", rationale: "The delivery date is unclear.",
      relationship: { ...parentDeed, source_name: "Rhea", relationship_type: "beneficiary_of" },
      citations: [], citation_origin: null,
    }],
  };
  render(<RetainedStageOutputs run={{ experiment_id: "experiment", observations: [{
    ...reconciledObservation, parallel_discovery: null, reconciliation: null, reflection,
  }] } as unknown as RunDetail} />);

  await user.click(screen.getByText("Retained stage outputs"));
  await user.click(screen.getByText("D · DB000"));
  await user.click(screen.getByText("Reflector · Awaiting graph publication"));
  expect(screen.getByText("Attempt retained")).toBeVisible();
  expect(screen.getByText(/retained Reflector attempt counts toward the budget.*pending publication/)).toBeVisible();
  await user.click(screen.getByText("Proposed removal · Alex · settlor of · Birch Trust"));
  expect(screen.getByText("The newer instrument controls.")).toBeVisible();
  await user.click(screen.getByText("Proposed unresolved flag · Rhea · beneficiary of · Birch Trust"));
  expect(screen.getByText("The delivery date is unclear.")).toBeVisible();
  expect(screen.queryByText(/carried forward|relationship removed|child graph is unavailable/)).not.toBeInTheDocument();
});

it("groups recovery attempts under their flag and keeps fallback proposals visibly withheld", async () => {
  const user = userEvent.setup();
  const recovery = {
    parent_run_id: "reflector-parent", discovery_run_id: "discovery-parent", status: "fallback",
    failure_detail: "Preservation check failed", remaining_flag_ids: ["flag-1"],
    flags: [{
      flag: { flag_id: "flag-1", relationship: parentDeed, rationale: "Delivery is uncertain.", citations: [], existing_evidence: [] },
      planning: { attempt_id: "plan-flag-1", status: "completed", request_sha256: "digest", provider_seconds: null },
      plan: { decision: { flag_id: "flag-1", status: "search", missing_fact: "Was the deed delivered?", hints: [{ id: "h1", kind: "name", text: "Alex" }] } },
      search: { passages: [{ id: "p001", source_id: "S2", start: 8, end: 26, text: "The deed arrived." }],
        source_hashes: { S2: "frozen-source-hash" }, coverage: [{ source_id: "S2", eligible_hits: 2, covered_hits: 1, omitted_source_cap: 1, omitted_flag_cap: 0 }] },
      reassessment: { attempt_id: "reassess-flag-1", status: "completed", request_sha256: "digest" },
      decision: { decision: { flag_id: "flag-1", status: "confirm", rationale: "Delivery confirmed.", passage_ids: ["p001"], attachments: [] } },
      applied: false, diagnostic: "Withheld after fallback", added_attachments: [], proposed_attachments: [],
    }, {
      flag: { flag_id: "flag-2", relationship: { ...parentDeed, source_name: "Bea" }, rationale: "A separate uncertainty.", citations: [], existing_evidence: [] },
      planning: { attempt_id: "plan-flag-2", status: "invalid", request_sha256: "digest" },
      plan: { decision: { flag_id: "wrong-flag", status: "skip", reason: "rationale_mismatch", explanation: "Different claim." } },
      applied: false, added_attachments: [], proposed_attachments: [],
    }],
  };
  const run = { experiment_id: "experiment", observations: [{ id: "c2", case_id: "C2", recovery }],
    attempts: [{ attempt_id: "plan-flag-1", status: "completed" }, { attempt_id: "reassess-flag-1", status: "completed" }] } as unknown as RunDetail;
  render(<RetainedStageOutputs run={run} />);
  await user.click(screen.getByText("Retained stage outputs"));
  await user.click(screen.getByText("C2"));
  await user.click(screen.getByText("Evidence Recovery · fallback"));
  expect(screen.getByRole("link", { name: /Exact-Edge Reflector parent/ })).toHaveAttribute("href", "#workspace=experiment&run=reflector-parent");
  await user.click(screen.getByText(/Unresolved \/ withheld · Alex/));
  expect(screen.getByText("Retained verdict; not applied · confirm")).toBeVisible();
  expect(screen.queryByText("Applied verdict · confirm")).not.toBeInTheDocument();
  await user.click(screen.getByText("Source search · 1 verified passages"));
  expect(screen.getByText(/1 \/ 2 hits covered · 1 omitted/)).toBeVisible();
  await user.click(screen.getByText("p001 · Source S2 · characters 8–26"));
  expect(screen.getByText("The deed arrived.")).toBeVisible();
  expect(screen.queryByText(/Provider stage · plan-flag-1/)).not.toBeInTheDocument();
  await user.click(screen.getByText(/Unresolved \/ withheld · Bea/));
  expect(screen.getByText(/Rejected skip/)).toBeVisible();
  expect(screen.queryByText(/Valid skip/)).not.toBeInTheDocument();
});
