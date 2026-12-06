import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ComponentProps } from "react";
import { beforeEach, expect, it, vi } from "vitest";
import type { BenchmarkV4Comparison, BenchmarkV4Summary, DeliveredGraphMetrics, EvidenceQuality, RunDetail, SemanticRunSummary, SemanticSummary, WorkspaceDetail } from "../shared/contracts";
import { GraphMetrics } from "./BenchmarkV4Summary";
import { useRetainedAssessments } from "./use-retained-assessments";
import { RunChart as WorkbenchRunChart } from "./RunChart";
import type { GraphScope } from "./benchmark-metrics";
import { PCGEvaluation, PCGEvaluationComparison } from "./PCGEvaluation";
import { compareEvaluations, getEvaluationSummary } from "./api";

vi.mock("./api", () => ({ getEvaluationSummary: vi.fn(), compareEvaluations: vi.fn() }));
const readSummary = vi.mocked(getEvaluationSummary);
const readComparison = vi.mocked(compareEvaluations);
beforeEach(() => readSummary.mockReset());

function RunChart(props: Omit<ComponentProps<typeof WorkbenchRunChart>, "scope" | "assessments">) {
  const [value, select] = useState<GraphScope>("combined_graph");
  const assessments = useRetainedAssessments(props.runs);
  return <WorkbenchRunChart {...props} scope={{ value, select }} assessments={assessments} />;
}

function qualifiedScope() {
  return screen.getByRole("radio", { name: "Qualified" });
}

function refreshEvaluation(label = "Refresh evidence scores") {
  fireEvent.click(screen.getByRole("button", { name: "Evaluation actions" }));
  fireEvent.click(screen.getByRole("menuitem", { name: label }));
}

function scoreSummary(
  runId: string,
  f1: number,
  state: SemanticRunSummary["state"] = "complete",
  targets: Partial<SemanticSummary> = {},
): SemanticRunSummary {
  return {
    run_id: runId, state, plan_sha256: null, operations: null,
    graph_f1: graph(34, 0.75),
    evidence_adjusted_f1: {
      f1, incomplete_recovered_proofs: 10, penalty_units: 6.28,
      weight_numerator: 71, weight_denominator: 113, proofs_completed_by_equivalence: 0,
    },
    target_summary: {
      formal_targets: 71, semantic_outcomes: {}, pair_verdicts: {}, candidate_pairs: 0,
      evidence_support: { count: 20, targets: 71, rate: 20 / 71 },
      proof_completion: { count: 15, targets: 71, rate: 15 / 71 },
      multi_source_evidence_coverage: { matched_target_equivalents: 0.8, targets: 30, mean: 0.8 / 30 },
      exact_matched_members: 0, unmatched_required_members: 0, targets_with_added_matches: 0,
      additional_matched_members: 0, newly_completed_proofs: 0,
      ...targets,
    },
  };
}

const graph = (inputs: number, f1: number): DeliveredGraphMetrics => ({
  inputs, valid_graphs: inputs, without_graph: 0, exact_graphs: 0,
  counts: { tp: 0, fp: 0, fn: 0 }, precision: 0, recall: 0, f1, outcomes: {},
});
const quality: EvidenceQuality = {
  version: "deterministic_evidence_quality_v1", state: "complete",
  scope_sha256: "a", scoring_sha256: "b", qualified_reference_sha256: "c",
  observation_origin: "offline_fixture",
  planned_inputs: 35, observed_inputs: 35, qualified_inputs: 34, observed_qualified_inputs: 34,
  expected_relationships: 110, observed_proof_targets: 71, observed_joint_targets: 30,
  combined_graph: graph(35, 0.8),
  qualified_graph: graph(34, 0.75),
  complete_proof: { complete: 21, targets: 71, rate: 21 / 71 },
  joint_only_complete_proof: { complete: 5, targets: 30, rate: 5 / 30 },
  joint_only_coverage: { targets: 30, mean: 0.45 },
};
const provisional: EvidenceQuality = {
  ...quality, state: "provisional", observed_inputs: 1, observed_qualified_inputs: 0,
  observed_proof_targets: 0, observed_joint_targets: 0,
  qualified_graph: null,
  complete_proof: { ...quality.complete_proof, complete: 0, rate: null },
  joint_only_complete_proof: { ...quality.joint_only_complete_proof, complete: 0, rate: null },
  joint_only_coverage: { ...quality.joint_only_coverage, mean: null },
};

function qualityRun(
  id: string,
  value: EvidenceQuality,
  { live = false, unpriced = 0 }: { live?: boolean; unpriced?: number } = {},
): RunDetail {
  return {
    id,
    lifecycle: value.state,
    plan: { preview: { proposal: { resolver: "none", input_mode: "fresh" } } },
    observations: [],
    benchmark_v4: {
      state: value.state, observation_origin: live ? "live" : "offline_fixture",
      scope_sha256: "private-scope-hash", scoring_sha256: "private-scoring-hash",
      combined: value.combined_graph,
    },
    quality: value,
    pipeline_usage: { full_pipeline: { estimated_cost: 0.05, currency: "USD", attempts: 1, unpriced_attempts: unpriced } },
  } as unknown as RunDetail;
}

it("plots both scores against a reference-rate estimate with the original Run number", async () => {
  const retained = qualityRun("private-run-id", quality, { live: true, unpriced: 1 });
  retained.agent_design = { id: "extractor-v2", version: 2, name: "Extractor v2",
    description: "Single-pass extraction with comprehensive evidence instructions.", reuse_extraction_from: null };
  retained.reference_cost = {
    total: 0.04, currency: "USD", source_url: "https://example.test/pricing", retrieved_at: "2026-11-27",
  };
  readSummary.mockResolvedValue(scoreSummary(retained.id, 0.62, "exact_only"));
  const workspace: WorkspaceDetail = {
    api_version: "2", id: "experiment", name: "Synthetic comparison",
    created_at: "2026-11-27", description: null, hypothesis: null,
    draft: { revision: 0, configuration: retained.plan.preview.proposal, copied_from_run: null },
    run_ids: [retained.id], run_numbers: { [retained.id]: 3 },
    metadata_available: true, read_only_import: false,
  };
  render(
    <RunChart
      workspace={workspace}
      runs={[retained]} selected={retained.id} select={vi.fn()}
      overview={{ run: retained, number: 3 }}
    />,
  );
  const evaluation = within(screen.getByRole("region", { name: "PCG Evaluation" }));
  expect(screen.getAllByRole("radiogroup", { name: "Graph scope" })).toHaveLength(1);
  expect(evaluation.getByText("80.00%", { exact: true })).toBeVisible();
  fireEvent.click(evaluation.getByRole("button", { name: "Relationship confusion matrix" }));
  expect(evaluation.getByRole("table", { name: /35 evaluation inputs/ })).toBeVisible();
  fireEvent.click(qualifiedScope());
  expect(evaluation.getByText("75.00%", { exact: true })).toBeVisible();
  expect(evaluation.getByRole("table", { name: /34 qualified Conditions/ })).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "Vs Cost" }));
  expect(screen.getByRole("button", {
    name: /Run 3 · Extractor v2, Qualified Graph F1.*75\.00%/,
  })).toHaveAttribute("aria-pressed", "true");
  const adjusted = await screen.findByRole("button", { name: /Run 3 · Extractor v2, Evidence-Adjusted F1.*62\.00%.*Exact-only/ });
  expect(adjusted).toHaveAttribute("aria-pressed", "true");
  expect(adjusted.style.left).toBe(screen.getByRole("button", { name: /Run 3 · Extractor v2, Qualified Graph F1/ }).style.left);
  const chart = screen.getByRole("region", { name: "Run history and performance" });
  expect(within(chart).getByLabelText("Agent Designs")).toHaveTextContent("Extractor v2");
  expect(within(chart).getByText(/Reference-rate estimates use retained token usage/)).toBeVisible();
  expect(chart).not.toHaveTextContent(/private-(run-id|scope-hash|scoring-hash)/);
  const row = within(screen.getByRole("table", { name: "Run scores and cost estimates" })).getByRole("row", { name: /Run 3/ });
  expect(within(row).getAllByRole("cell").map(cell => cell.textContent)).toEqual(["75.00%", "62.00%Exact-only", "0.0400"]);
});

it("keeps both plots in sync while filtering, changing axes and switching graph metrics", async () => {
  const runs = [
    qualityRun("priced", quality, { live: true }),
    qualityRun("provisional", provisional, { live: true }),
    qualityRun("offline", quality),
    qualityRun("unpriced", { ...quality, joint_only_coverage: { targets: 30, mean: 0 } }, { live: true, unpriced: 1 }),
  ];
  runs[2].plan.preview.proposal.input_mode = "saved";
  readSummary.mockImplementation(async (id) => {
    if (id === "offline") throw new Error("Cannot read the retained assessment");
    return scoreSummary(id, id === "priced" ? 0 : 0.62, id === "priced" ? "complete" : "pending");
  });
  const select = vi.fn();
  const { rerender } = render(
    <RunChart
      workspace={{ name: "Synthetic comparison", run_ids: runs.map((run) => run.id) } as WorkspaceDetail}
      runs={runs} selected="provisional" select={select}
    />,
  );
  const metric = qualifiedScope();
  expect(screen.getByRole("radio", { name: "Combined" })).toBeChecked();
  expect(screen.getByRole("button", { name: /Run 2, Combined Graph F1 · 35 evaluation inputs.*provisional/ })).toHaveAttribute("aria-pressed", "true");
  const evidence = within(screen.getByRole("figure", { name: "Evidence-Adjusted F1" }));
  const adjusted = await evidence.findByRole("button", { name: /Run 1, Evidence-Adjusted F1.*0\.00%/ });
  expect(evidence.getByRole("button", { name: /Run 4, Evidence-Adjusted F1.*62\.00%.*Evaluation pending/ })).toBeVisible();
  expect(evidence.queryByRole("button", { name: /^Run [23],/ })).not.toBeInTheDocument();
  expect(readSummary.mock.calls.map(([id]) => id)).toEqual(["priced", "offline", "unpriced"]);

  fireEvent.click(metric);
  const graphPlot = within(screen.getByRole("figure", { name: "Qualified Graph F1" }));
  expect(graphPlot.getAllByRole("button")).toHaveLength(3);
  fireEvent.keyDown(screen.getByRole("tab", { name: "By Run" }), { key: "ArrowRight" });
  expect(screen.getByRole("tab", { name: "Vs Cost" })).toHaveFocus();
  expect(metric).toBeChecked();
  expect(select).not.toHaveBeenCalled();
  expect(screen.getAllByText("Estimated full pipeline cost (USD)")).toHaveLength(2);
  expect(graphPlot.getAllByRole("button")).toHaveLength(1);
  expect(evidence.getAllByRole("button")).toHaveLength(1);
  expect(screen.getByText("Cost exclusions")).toBeVisible();
  expect(screen.getByText(/Run 4 · F1 vs Cost needs complete provider token usage/)).not.toBeVisible();
  fireEvent.click(adjusted);
  expect(select).toHaveBeenCalledWith("priced");
  rerender(<RunChart workspace={{ name: "Synthetic comparison", run_ids: runs.map((run) => run.id) } as WorkspaceDetail}
    runs={[...runs]} selected="priced" select={select} />);
  expect(graphPlot.getByRole("button", { pressed: true })).toBeVisible();
  expect(evidence.getByRole("button", { pressed: true })).toBeVisible();
  const table = within(screen.getByRole("table", { name: "Run scores and cost estimates" }));
  expect(table.getByRole("button", { name: /Run 1 No resolver/, pressed: true })).toBeVisible();
  expect(readSummary).toHaveBeenCalledTimes(3);

  fireEvent.change(screen.getByRole("combobox", { name: "Input mode" }), { target: { value: "saved" } });
  expect(table.getAllByRole("row")).toHaveLength(2);
  expect(table.getByRole("row", { name: /Run 3/ })).toHaveTextContent("Unavailable");
  expect(evidence.getByRole("status")).toHaveTextContent("No Evidence-Adjusted F1 scores");
  readSummary.mockResolvedValue(scoreSummary("offline", 0.71));
  refreshEvaluation();
  await waitFor(() => expect(table.getByRole("row", { name: /Run 3/ })).toHaveTextContent("71.00%"));
  expect(evidence.queryByRole("button")).not.toBeInTheDocument();
});

it.each([
  { id: "parallel-discovery", version: 1, name: "Parallel Discovery",
    description: "Independent Graph and Evidence Workers with deterministic merging.", reuse_extraction_from: null },
  { id: "hybrid-reconciliation", version: 1, name: "Hybrid Reconciliation",
    description: "Independent Graph and Evidence Workers followed by LLM-supported relationship selection and deterministic candidate accounting.",
    reuse_extraction_from: "parallel-discovery" },
])("inspects $name by hovering, focusing and selecting a point", async (design) => {
  const baseline = qualityRun("baseline", quality);
  baseline.agent_design = { id: "extractor-v1", version: 1, name: "Hackathon Baseline",
    description: "Original single-pass relationship extraction.", reuse_extraction_from: null };
  const discovery = qualityRun("parallel", quality);
  discovery.agent_design = design;
  readSummary.mockImplementation(async id => scoreSummary(id, id === baseline.id ? 0.62 : 0.69));
  const runs = [baseline, discovery];
  const workspace = { name: "Synthetic comparison", run_ids: runs.map(run => run.id) } as WorkspaceDetail;
  function Comparison() {
    const [selected, select] = useState(baseline.id);
    return <RunChart workspace={workspace} runs={runs} selected={selected} select={select} />;
  }

  const user = userEvent.setup();
  render(<Comparison />);
  const adjusted = within(await screen.findByRole("figure", { name: "Evidence-Adjusted F1" }));
  const point = await adjusted.findByRole("button", {
    name: new RegExp(`Run 2 · ${design.name}, Evidence-Adjusted F1.*69\\.00%`),
  });
  const inspection = adjusted.getByRole("group", { name: "Inspected Run" });
  await user.hover(point);
  expect(inspection).toHaveTextContent(design.name);
  expect(inspection).toHaveTextContent(design.description);
  expect(inspection).toHaveTextContent("Evidence-Adjusted F1 69.00%");
  await user.unhover(point);
  expect(inspection).toHaveTextContent("Evidence-Adjusted F1 62.00%");

  adjusted.getByRole("button", { name: /Run 1 · Hackathon Baseline/ }).focus();
  await user.tab();
  expect(point).toHaveFocus();
  expect(point).toHaveAccessibleDescription(design.description);
  expect(inspection).toHaveTextContent("Evidence-Adjusted F1 69.00%");
  await user.keyboard("{Enter}");
  await user.tab();
  expect(point).toHaveAttribute("aria-pressed", "true");
  expect(inspection).toHaveTextContent(design.description);

  await user.click(screen.getByRole("tab", { name: "Proof Completion" }));
  const proof = within(screen.getByRole("figure", { name: "Proof Completion" }));
  expect(proof.getByRole("group", { name: "Inspected Run" })).toHaveTextContent("Proof Completion 21.13%");
});

it("plots retained evidence rates and their bases across tabs without resetting the comparison", async () => {
  const fresh = qualityRun("fresh", quality, { live: true });
  const saved = qualityRun("saved", quality, { live: true });
  saved.plan.preview.proposal.input_mode = "saved";
  readSummary.mockImplementation(async id => id === fresh.id
    ? scoreSummary(id, 0.62, "exact_only", {
      evidence_support: { count: 0, targets: 71, rate: 0 },
      proof_completion: { count: 0, targets: 71, rate: null },
    })
    : scoreSummary(id, 0.66, "complete"));

  render(<RunChart workspace={{ name: "Synthetic comparison", run_ids: [fresh.id, saved.id] } as WorkspaceDetail}
    runs={[fresh, saved]} selected={fresh.id} select={vi.fn()} />);
  const tabs = within(screen.getByRole("tablist", { name: "Performance metrics" }));
  const f1 = tabs.getByRole("tab", { name: "F1 scores" });
  expect(f1).toHaveAttribute("aria-selected", "true");
  fireEvent.click(qualifiedScope());
  fireEvent.click(screen.getByRole("tab", { name: "Vs Cost" }));
  fireEvent.keyDown(f1, { key: "ArrowRight" });
  expect(tabs.getByRole("tab", { name: "Evidence Support" })).toHaveFocus();
  const support = within(screen.getByRole("figure", { name: "Evidence Support" }));
  expect(await support.findByRole("button", { name: /Run 1.*0\.00%.*0 of 71 formal targets.*Exact-only/ }))
    .toHaveAttribute("aria-pressed", "true");
  expect(support.getByRole("button", { name: /Run 2.*28\.17%.*20 of 71.*Exact and equivalent/ })).toBeVisible();
  expect(qualifiedScope()).toBeChecked();
  expect(screen.getByRole("tab", { name: "Vs Cost" })).toHaveAttribute("aria-selected", "true");
  const table = within(screen.getByRole("table", { name: "Run scores and cost estimates" }));
  expect(table.getByRole("row", { name: /Run 2/ })).toHaveTextContent("20 of 71 formal targets");

  fireEvent.keyDown(tabs.getByRole("tab", { name: "Evidence Support" }), { key: "ArrowRight" });
  const proof = within(screen.getByRole("figure", { name: "Proof Completion" }));
  expect(proof.queryByRole("button", { name: /Run 1/ })).not.toBeInTheDocument();
  expect(proof.getByRole("button", { name: /Run 2.*21\.13%.*15 of 71/ })).toBeVisible();
  expect(table.getByRole("row", { name: /Run 1/ })).toHaveTextContent("Unavailable");

  fireEvent.change(screen.getByRole("combobox", { name: "Input mode" }), { target: { value: "fresh" } });
  expect(proof.getByRole("status")).toHaveTextContent("No Proof Completion scores are available to plot.");
  fireEvent.keyDown(tabs.getByRole("tab", { name: "Proof Completion" }), { key: "End" });
  const coverage = within(screen.getByRole("figure", { name: "Multi-Source Evidence Coverage" }));
  expect(coverage.getByRole("button", { name: /Run 1.*2\.67%.*0\.8 of 30 target-equivalents/ })).toBeVisible();
  expect(coverage.getByText("Exact-only evaluation")).toBeVisible();
  expect(table.getByRole("row", { name: /Run 1/ })).not.toHaveTextContent("Exact-only");
  expect(table.queryByRole("row", { name: /Run 2/ })).not.toBeInTheDocument();

  fireEvent.keyDown(tabs.getByRole("tab", { name: "Multi-Source Evidence Coverage" }), { key: "Home" });
  expect(f1).toHaveFocus();
  expect(qualifiedScope()).toBeChecked();
  expect(screen.getByRole("combobox", { name: "Input mode" })).toHaveValue("fresh");
  expect(screen.getByRole("tab", { name: "Vs Cost" })).toHaveAttribute("aria-selected", "true");
  expect(readSummary).toHaveBeenCalledTimes(2);
});

it("keeps verified plot values while an assessment refresh fails", async () => {
  const retained = qualityRun("retained", quality, { live: true });
  readSummary.mockResolvedValueOnce(scoreSummary(retained.id, 0.62, "exact_only"));
  readSummary.mockRejectedValueOnce(new Error("Evaluation refresh failed"));
  render(<RunChart workspace={{ name: "Synthetic comparison", run_ids: [retained.id] } as WorkspaceDetail}
    runs={[retained]} selected={retained.id} select={vi.fn()} resultsFirst />);
  const adjusted = within(screen.getByRole("figure", { name: "Evidence-Adjusted F1" }));
  expect(await adjusted.findByRole("button", { name: /62\.00%/ })).toBeVisible();
  refreshEvaluation();
  await waitFor(() => expect(readSummary).toHaveBeenCalledTimes(2));
  expect(adjusted.getByRole("button", { name: /62\.00%/ })).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "Evidence Support" }));
  expect(within(screen.getByRole("figure", { name: "Evidence Support" }))
    .getByRole("button", { name: /28\.17%/ })).toBeVisible();
  expect(screen.getByText("Exact run scores", { exact: true }).closest("details")).not.toHaveAttribute("open");
});

it("keeps the graph scope control for Benchmark v4 runs without a quality projection", async () => {
  const run = { ...qualityRun("retained", quality), quality: undefined };
  readSummary.mockResolvedValue(scoreSummary(run.id, 0.62));
  render(<RunChart workspace={{ name: "Synthetic comparison", run_ids: [run.id] } as WorkspaceDetail}
    runs={[run]} selected={run.id} select={vi.fn()} resultsFirst />);
  expect(screen.getByRole("region", { name: "Run history and performance" })).toBeVisible();
  expect(screen.queryByRole("region", { name: "Verified results" })).not.toBeInTheDocument();
  fireEvent.click(qualifiedScope());
  expect(await screen.findByRole("button", { name: /Run 1, Qualified Graph F1.*75\.00%/ })).toBeVisible();
});

it("keeps chart axes in place while a Run is waiting for scores", () => {
  const run = { ...qualityRun("provisional", provisional), lifecycle: "running" as const };
  const view = {
    workspace: { name: "Synthetic comparison", run_ids: [run.id] } as WorkspaceDetail,
    selected: run.id,
    select: vi.fn(),
  };
  const { rerender } = render(<RunChart {...view} runs={[run]} />);
  fireEvent.click(qualifiedScope());
  const plot = within(screen.getByRole("figure", { name: "Qualified Graph F1" }));
  expect(plot.getByRole("status")).toHaveTextContent("Loading Qualified Graph F1 scores…");
  expect(plot.getByText("Run number within this experiment")).toBeVisible();
  rerender(<RunChart {...view} runs={[{ ...run, lifecycle: "stopped" }]} />);
  expect(plot.getByRole("status")).toHaveTextContent("No Runs are eligible for this chart yet");
});

const qualifiedEvaluation = { value: "qualified_graph", select: vi.fn() } as const;

it("shows loading for missing provisional scores and settles them when a Run stops", () => {
  const run = qualityRun("provisional", provisional);
  const view = { runNumber: 1, scope: qualifiedEvaluation, actions: [] };
  const { rerender } = render(<PCGEvaluation {...view} run={{ ...run, lifecycle: "running" }} />);
  expect(screen.getByRole("heading", { name: "PCG Evaluation" })).toBeVisible();
  expect(screen.getByRole("status")).toHaveTextContent("Evaluation is provisional");
  for (const label of ["Qualified Graph F1", "Evidence-Adjusted F1", "Evidence Support", "Proof Completion", "Multi-Source Evidence Coverage"]) {
    expect(screen.getByText(label, { exact: true })).toBeVisible();
  }
  expect(screen.getAllByText("Loading…", { exact: true })).toHaveLength(5);
  expect(screen.queryByText("Unavailable", { exact: true })).not.toBeInTheDocument();
  rerender(<PCGEvaluation {...view} run={{ ...run, lifecycle: "stopped" }} />);
  expect(screen.getByRole("status")).toHaveTextContent("Final scores are unavailable for this Run.");
  expect(screen.queryByText("Qualified Graph F1", { exact: true })).not.toBeInTheDocument();
  expect(screen.queryByText("Evidence-Adjusted F1", { exact: true })).not.toBeInTheDocument();
  expect(screen.queryByText("Loading…", { exact: true })).not.toBeInTheDocument();
});

it("shows a frozen Run is awaiting execution without loading scores", () => {
  const run = qualityRun("unmeasured", { ...provisional, state: "unmeasured" });
  render(<PCGEvaluation run={{ ...run, lifecycle: "frozen" }} runNumber={1}
    scope={qualifiedEvaluation} actions={[]} />);
  const evaluation = within(screen.getByRole("region", { name: "PCG Evaluation" }));
  expect(evaluation.getByRole("status")).toHaveTextContent("Run is frozen and awaiting execution.");
  expect(evaluation.queryByText("Loading…", { exact: true })).not.toBeInTheDocument();
});

it("distinguishes missing scores during a read from unavailable results", () => {
  const run = qualityRun("completed", quality);
  const refresh = vi.fn();
  const view = { run, runNumber: 1, scope: qualifiedEvaluation, actions: [{ label: "Refresh evaluation", activate: refresh }] };
  const { rerender } = render(<PCGEvaluation {...view} assessment={{ loading: true }} />);
  expect(screen.getByRole("status")).toHaveTextContent("Loading evaluation");
  expect(screen.getAllByText("Loading…", { exact: true })).toHaveLength(2);
  expect(screen.getByText("75.00%", { exact: true })).toBeVisible();
  expect(screen.queryByText("Unavailable", { exact: true })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Evidence-aware confusion matrix" }));
  expect(screen.getByText("Loading evidence breakdown…")).toBeVisible();

  const summary = scoreSummary(run.id, 0.62, "complete", {
    evidence_support: { count: 0, targets: 0, rate: null },
  });
  rerender(<PCGEvaluation {...view} assessment={{ summary }} />);
  expect(screen.getByText("62.00%", { exact: true })).toBeVisible();
  expect(screen.queryByText("Evidence Support", { exact: true })).not.toBeInTheDocument();
  expect(screen.queryByText("Loading…", { exact: true })).not.toBeInTheDocument();

  rerender(<PCGEvaluation {...view} assessment={{ error: "Read failed" }} />);
  expect(screen.getByRole("status")).toHaveTextContent("Evaluation unavailable");
  expect(screen.getByRole("alert")).toHaveTextContent("Read failed");
  expect(screen.queryByRole("menuitem", { name: "Refresh evaluation" })).not.toBeInTheDocument();
  refreshEvaluation("Refresh evaluation");
  expect(refresh).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("Loading…", { exact: true })).not.toBeInTheDocument();
});

it("shows approved score bounds and recovery warnings in the Workbench evaluation", async () => {
  const run = qualityRun("reliable", quality);
  const summary = scoreSummary(run.id, 0.79);
  summary.reliability_policy = "semantic-evidence-reliability-v1";
  summary.score_bounds = {
    evidence_support: { lower: 0.5915, upper: 0.6056, determinate: false },
    proof_completion: { lower: 0.5634, upper: 0.5775, determinate: false },
    multi_source_coverage: { lower: 0.3822, upper: 0.3822, determinate: true },
    evidence_adjusted_f1: { lower: 0.7923, upper: 0.7949, determinate: false },
  };
  summary.campaign_stop = "Historical provider warning retained.";
  summary.warnings = [{
    comparison_id: "pair-id", condition: "D1", status: "recovered_presentation_length",
    message: "The complete original explanation was retained.",
    recovery: { rule: "material-difference-presentation-length-v1", receipt_sha256: "sealed-receipt" },
  }];
  render(<PCGEvaluation run={run} runNumber={1} scope={qualifiedEvaluation} actions={[]}
    assessment={{ summary }} />);

  expect(screen.getByText("59.15%–60.56%", { exact: true })).toBeVisible();
  expect(screen.getByText("79.23%–79.49%", { exact: true })).toBeVisible();
  await userEvent.click(screen.getByText("Assessment warnings and recoveries"));
  expect(screen.getByRole("alert")).toHaveTextContent("Historical provider warning retained.");
  expect(screen.getByText("The complete original explanation was retained.")).toBeVisible();
  await userEvent.click(screen.getByText("Recovery provenance"));
  expect(screen.getByText(/sealed-receipt/)).toBeVisible();
});

it("plots a held evaluation as an Evidence-Adjusted F1 range in its Experiment", async () => {
  const run = qualityRun("held", quality);
  run.lifecycle = "stopped";
  run.plan.preview.proposal.evaluation_mode = "semantic";
  const summary = scoreSummary(run.id, 0.6992, "pending");
  const range = { lower: 0.6992, upper: 0.721, determinate: false };
  summary.score_bounds = {
    evidence_adjusted_f1: range, evidence_support: range,
    proof_completion: range, multi_source_coverage: range,
  };
  readSummary.mockResolvedValue(summary);
  const workspace: WorkspaceDetail = {
    api_version: "2", id: "experiment", name: "Synthetic comparison",
    created_at: "2026-11-27", description: null, hypothesis: null,
    draft: { revision: 0, configuration: run.plan.preview.proposal, copied_from_run: null },
    run_ids: [run.id], metadata_available: true, read_only_import: false,
  };
  render(<RunChart workspace={workspace} runs={[run]} selected={run.id} select={vi.fn()} />);
  const chart = await screen.findByRole("figure", { name: "Evidence-Adjusted F1" });
  expect(within(chart).getByRole("button", { name: /69\.92%–72\.10%, pending,.*Evaluation pending/ })).toBeVisible();
});

it("shows paired score-delta bounds when compatible reliability reports contain unresolved judgments", async () => {
  const left = scoreSummary("left", 0.7);
  const right = scoreSummary("right", 0.72, "complete_with_failures");
  for (const summary of [left, right]) {
    summary.reliability_policy = "semantic-evidence-reliability-v1";
    summary.score_bounds = {
      evidence_support: { lower: 0.6, upper: 0.62, determinate: false },
      proof_completion: { lower: 0.5, upper: 0.53, determinate: false },
      multi_source_coverage: { lower: 0.4, upper: 0.45, determinate: false },
      evidence_adjusted_f1: { lower: 0.7, upper: 0.72, determinate: false },
    };
  }
  readComparison.mockResolvedValue({
    methodology: "Ground-Truth-Aligned Evidence Evaluation", scope_note: "Fixture",
    evaluator: null, formal_targets: 71, comparable: true, paired_valid_targets: 68,
    left, right, transitions: [],
    paired_bounds: {
      evidence_support: { lower: 0, upper: 0.02, determinate: false },
      proof_completion: { lower: 0.01, upper: 0.03, determinate: false },
      multi_source_coverage: { lower: 0.01, upper: 0.04, determinate: false },
      evidence_adjusted_f1: { lower: 0.002, upper: 0.02, determinate: false },
    },
    campaign_stop: null,
  });
  const benchmark = { left: { qualified: graph(34, 0.7) }, right: { qualified: graph(34, 0.72) } } as unknown as BenchmarkV4Comparison;
  render(<PCGEvaluationComparison left="left" right="right" scope="qualified_graph" benchmark={benchmark} />);

  expect(await screen.findByText("0.00 pp to +2.00 pp")).toBeVisible();
  expect(screen.getByText("+1.00 pp to +3.00 pp")).toBeVisible();
  await userEvent.click(screen.getByText("Evidence comparison diagnostics"));
  expect(screen.getByText(/Score intervals include unresolved member judgments/)).toBeVisible();
});

it("uses unavailable qualified scope from quality even if the raw graph projection has zero", () => {
  const summary = { combined: provisional.combined_graph, qualified: graph(34, 0), consensus: null } as BenchmarkV4Summary;
  render(<GraphMetrics summary={summary} quality={provisional} />);
  const row = screen.getByRole("row", { name: /34 qualified Conditions/ });
  expect(within(row).getAllByText("Unavailable").length).toBeGreaterThan(0);
  expect(within(row).queryByText("0.000")).not.toBeInTheDocument();
});

it("withholds every unified score until the evaluation is published", () => {
  const run = qualityRun("unified", quality);
  run.plan.preview.evidence_call_maximum = 71;
  const view = { runNumber: 1, scope: qualifiedEvaluation, actions: [] };
  const pending = scoreSummary(run.id, 0.62, "pending");
  const { rerender } = render(<PCGEvaluation {...view} run={{ ...run, lifecycle: "running" }} assessment={{ summary: pending }} />);
  expect(screen.getAllByText("Loading…", { exact: true })).toHaveLength(5);
  expect(screen.queryByText("75.00%", { exact: true })).not.toBeInTheDocument();
  expect(screen.queryByText("62.00%", { exact: true })).not.toBeInTheDocument();

  rerender(<PCGEvaluation {...view} run={{ ...run, lifecycle: "complete" }} />);
  expect(screen.getAllByText("Loading…", { exact: true })).toHaveLength(5);
  rerender(<PCGEvaluation {...view} run={{ ...run, lifecycle: "complete" }}
    assessment={{ summary: scoreSummary(run.id, 0.77) }} />);
  expect(screen.getByText("77.00%", { exact: true })).toBeVisible();
  expect(screen.queryByText("Loading…", { exact: true })).not.toBeInTheDocument();
});

it("keeps active unified Runs out of the plot and marks their score cells as loading", async () => {
  const run = qualityRun("unified-running", quality);
  run.plan.preview.evidence_call_maximum = 71;
  const historical = qualityRun("historical", quality);
  readSummary.mockImplementation(async id => scoreSummary(id, id === run.id ? 0.77 : 0.62,
    id === run.id ? "pending" : "complete"));
  const workspace = { name: "Run history", run_ids: [historical.id, run.id] } as WorkspaceDetail;
  const view = { workspace, selected: run.id, select: vi.fn() };
  const { rerender } = render(<RunChart {...view} runs={[historical, { ...run, lifecycle: "running" }]} />);
  const graphPlot = within(screen.getByRole("figure", { name: "Combined Graph F1" }));
  expect(await graphPlot.findByRole("button", { name: /Run 1, Combined Graph F1.*80\.00%/ })).toBeVisible();
  expect(graphPlot.queryByRole("button", { name: /Run 2/ })).not.toBeInTheDocument();
  const table = within(screen.getByRole("table", { name: "Run scores and cost estimates" }));
  expect(within(table.getByRole("row", { name: /Run 2/ })).getAllByText("Loading…")).toHaveLength(2);

  readSummary.mockImplementation(async id => scoreSummary(id, id === run.id ? 0.77 : 0.62));
  rerender(<RunChart {...view} runs={[historical, { ...run, lifecycle: "complete" }]} />);
  expect(await graphPlot.findByRole("button", { name: /Run 2, Combined Graph F1.*80\.00%/ })).toBeVisible();
  expect(table.getByRole("row", { name: /Run 2/ })).toHaveTextContent("77.00%");
  expect(readSummary.mock.calls.filter(([id]) => id === historical.id)).toHaveLength(1);
});

it("reports partial cost coverage separately from complete cost points", async () => {
  const complete = qualityRun("complete", quality, { live: true });
  const bounded = qualityRun("bounded", quality, { live: true, unpriced: 2 });
  bounded.partial_pipeline_cost = {
    known_subtotal: 0.027, currency: "USD", unpriced_attempts: 2, unknown_usage_attempts: 1,
    upper_bound: 0.35001, basis: "frozen_rates",
  };
  const open = qualityRun("open", quality, { live: true, unpriced: 1 });
  open.partial_pipeline_cost = {
    known_subtotal: 0.019, currency: "USD", unpriced_attempts: 1, unknown_usage_attempts: 1,
    upper_bound: null, basis: "reference_rate",
  };
  const sealed = qualityRun("sealed", quality, { live: true, unpriced: 1 });
  sealed.plan.preview.evidence_call_maximum = 0;
  sealed.partial_pipeline_cost = {
    known_subtotal: 0.181305906, currency: "USD", unpriced_attempts: 1, unknown_usage_attempts: 1,
    upper_bound: 0.503251506, basis: "sealed_graph_reference_rate",
  };
  readSummary.mockImplementation(async (id) => scoreSummary(id, 0.62, id === sealed.id ? "pending" : "complete"));
  const runs = [complete, bounded, open, sealed];
  render(<RunChart workspace={{ name: "Synthetic comparison", run_ids: runs.map(({ id }) => id) } as WorkspaceDetail}
    runs={runs} selected={complete.id} select={vi.fn()} />);
  expect(screen.queryByRole("table", { name: "Incomplete cost estimates" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "Vs Cost" }));
  const graph = within(screen.getByRole("figure", { name: /Combined Graph F1/ }));
  expect(graph.getAllByRole("button")).toHaveLength(1);
  expect(graph.getByRole("button", { name: /^Run 1,/ })).toBeVisible();
  const evidence = within(screen.getByRole("figure", { name: "Evidence-Adjusted F1" }));
  expect(await evidence.findByRole("button", { name: /^Run 1,/ })).toBeVisible();
  expect(evidence.getAllByRole("button")).toHaveLength(1);
  const table = within(screen.getByRole("table", { name: "Incomplete cost estimates" }));
  const cells = (name: string) => within(table.getByRole("row", { name: new RegExp(name) }))
    .getAllByRole("cell").map(cell => cell.textContent);
  expect(cells("Run 2")).toEqual(["USD 0.0270 · Frozen rates", "2", "1", "USD 0.3501"]);
  expect(cells("Run 3")).toEqual(["USD 0.0190 · Reference rates", "1", "1", "Unavailable"]);
  expect(cells("Run 4")).toEqual(["USD 0.1813 · Graph stages at sealed reference rates", "1", "1", "USD 0.5033"]);
  expect(table.queryByRole("row", { name: /Run 1/ })).not.toBeInTheDocument();
});

it("plots verified pipeline timing and selects the Run from a latency point", async () => {
  const first = qualityRun("first", quality, { live: true });
  const second = qualityRun("second", quality, { live: true });
  first.pipeline_usage!.full_pipeline_seconds = 123;
  readSummary.mockImplementation(async id => scoreSummary(id, 0.82));
  const select = vi.fn();
  render(<RunChart workspace={{ name: "Showcase", run_ids: [first.id, second.id] } as WorkspaceDetail}
    runs={[first, second]} selected={second.id} select={select} published />);
  fireEvent.click(await screen.findByRole("tab", { name: "Vs Latency" }));
  const plot = within(screen.getByRole("figure", { name: "Evidence-Adjusted F1" }));
  const point = await plot.findByRole("button", { name: /Run 1.*82\.00%/ });
  expect(plot.getAllByRole("button")).toEqual([point]);
  expect(plot.getByText("Full pipeline time (seconds)")).toBeVisible();
  fireEvent.click(point);
  expect(select).toHaveBeenCalledWith(first.id);
});
