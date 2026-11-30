import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type {
  BenchmarkRun,
  FamilyResearchContext,
  RunDetail,
  RunObservation,
  SemanticEvidenceReport,
  SemanticTarget,
  ProofTarget,
} from "../shared/contracts";
import { BenchmarkSampleExplorer } from "./BenchmarkSampleExplorer";
import { getEvaluation } from "./api";

vi.mock("./api", () => ({ getEvaluation: vi.fn() }));

function makeRun(
  familyContext: FamilyResearchContext | null = null,
): RunDetail {
  const metrics = {
    planned_conditions: 2,
    valid_graphs: 2,
    exact_graphs: 1,
    construction_success_rate: 1,
    exact_graph_accuracy: 0.5,
    valid_graph_only_exact_accuracy: 0.5,
    all_conditions: { tp: 3, fp: 0, fn: 1 },
    all_condition_micro_f1: 0.857,
    valid_graph_only: { tp: 3, fp: 0, fn: 1 },
    valid_graph_only_micro_f1: 0.857,
    expected_edges_without_graph: 0,
    planned_proofs: 3,
    complete_proofs: 0,
    proof_completion_rate: 0,
    planned_joint_proofs: 1,
    complete_joint_proofs: 0,
    joint_proof_completion_rate: 0,
    incomplete_proofs: 3,
    missed_proofs: 0,
    proofs_without_graph: 0,
    quote_passed: 4,
    quote_assessed: 4,
    attribution_passed: 4,
    attribution_assessed: 4,
    outcomes: {},
  };
  const conditions = [
    { family: "E", condition: "E000", role: "natural" },
    { family: "E", condition: "E001", role: "matched" },
  ].map((item) => ({
    ...item,
    contrast: null,
    outcome: "scored" as const,
    expected: { sources: [], entities: [], relationships: [], evidence: [] },
    expected_edges: 2,
    parsed_prediction: null,
    expected_relationships: [],
    graph: null,
    proof_targets: [],
    metrics: {
      tp: 0,
      fp: 0,
      fn: 0,
      correct_relationships: 0,
      unsupported_relationships: 0,
      missing_relationships: 0,
      complete_proofs: 0,
      planned_proofs: 2,
      complete_joint_proofs: 0,
      planned_joint_proofs: 1,
      incomplete_proofs: 2,
      missed_proofs: 0,
      quote_passed: 0,
      quote_assessed: 0,
      attribution_passed: 0,
      attribution_assessed: 0,
    },
    failure_detail: null,
  }));
  const benchmark = {
    scope: {
      benchmark_sha256: "a".repeat(64),
      protocol_version: "benchmark_v3_evaluation_v1",
      protocol: "Evaluation Protocol v1",
      split: "development",
      observation_origin: "live",
      conditions: [],
    },
    cohort: metrics,
    families: { E: metrics, F: metrics },
    family_macro_f1: 0.857,
    valid_graph_only_family_macro_f1: 0.857,
    valid_graph_only_macro_family_count: 1,
    run_artifact_digest: null,
    observations: conditions,
    scope_identity: "synthetic",
  } as unknown as BenchmarkRun;
  const observations = conditions.map((item, index) => ({
    id: `observation-${index}`,
    sample_id: `sample-${index}`,
    case_id: item.condition,
    configuration: "synthetic",
    repetition: index,
    status: "scored",
    reason: null,
    metadata: null,
    source: null,
    sources: [],
    result: null,
    langfuse_trace_ids: [],
    relationships: [],
    benchmark: item,
  })) as RunObservation[];
  return {
    id: "run",
    experiment_id: "experiment",
    family_context: familyContext
      ? {
          schema_version: 1,
          benchmark_sha256: "a".repeat(64),
          axis_definitions: {
            "contradictory-assertions": "Reconcile conflicting assertions.",
            "origin-and-copies": "Trace the origin of accounts and copies.",
            "evidence-sufficiency": "Decide whether evidence is sufficient.",
          },
          families: { E: familyContext },
        }
      : null,
    benchmark,
    observations,
    evaluation: { cost: { attempts: 0, total: null, currency: null } },
    provenance: {},
    artifact_digest: "b".repeat(64),
  } as unknown as RunDetail;
}

const context: FamilyResearchContext = {
  revision: 1,
  dossier_sha256: "c".repeat(64),
  description:
    "Reconcile two firsthand accounts of a reported parent relationship.",
  shortcuts: "Counting a forwarded statement as an independent witness.",
  hypothesis_text: "Two independent accounts agree about the same birth.",
  hypothesis_basis: "versioned_hypothesis",
  hypothesis: {
    hypothesis_id: "independent-parentage-disagreement",
    revision: 1,
    hypothesis_sha256: "d".repeat(64),
  },
  primary_axis: "contradictory-assertions",
  secondary_axes: ["origin-and-copies", "evidence-sufficiency"],
  condition_intents: {
    E000: "Two independent accounts agree about the same birth.",
    E001: "One account changes to a denial. The disputed relationship becomes unresolved.",
  },
  verified_findings: [],
  incidental_challenges: [],
  scope_limits: "One fictional file only.",
};

it("lists actual sample metrics and omits missing graph scores", () => {
  render(<BenchmarkSampleExplorer run={makeRun(context)} />);
  const sample = screen.getByRole("button", { name: /^E000/ });
  expect(sample).toHaveTextContent("Proof Completion 0/2");
  expect(sample).not.toHaveTextContent("Graph F1");
});

it("opens the selected Condition's retained Reflector output from the sample explorer", () => {
  const run = makeRun();
  run.plan = { preview: { proposal: { retained_experiment_id: "parent-experiment" } } } as RunDetail["plan"];
  run.observations[0].reflection = {
    parent_run_id: "parent", status: "completed", attempt_id: "reflector", failure_detail: null,
    receipt_sha256: null, returned_model: null, system_fingerprint: null,
    decisions: [{
      relationship_id: "r001", status: "unresolved", rationale: "Two Sources name different parents.",
      relationship: { source_name: "Mara", relationship_type: "parent_of", target_name: "Alex" },
      citations: [], citation_origin: null,
    }],
  };
  render(<BenchmarkSampleExplorer run={run} />);

  fireEvent.click(screen.getByText("Retained stage outputs"));
  fireEvent.click(screen.getByText("Reflector · Unchanged graph published"));
  expect(screen.getByRole("link", { name: "Parent Run parent" })).toHaveAttribute("href", "#workspace=parent-experiment&run=parent");
  fireEvent.click(screen.getByText("Unresolved · Mara · parent of · Alex"));
  expect(screen.getByText("Two Sources name different parents.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: /^E001/ }));
  expect(screen.queryByText("Reflector · Unchanged graph published")).not.toBeInTheDocument();
});

it("finds samples by condition and research axis without changing the selected condition", () => {
  render(<BenchmarkSampleExplorer run={makeRun(context)} />);
  const search = screen.getByRole("searchbox", { name: "Find a family or condition" });
  fireEvent.change(search, { target: { value: "E001" } });
  fireEvent.click(screen.getByRole("button", { name: /^E001/ }));
  expect(screen.queryByRole("button", { name: /^E000/ })).not.toBeInTheDocument();
  fireEvent.change(search, { target: { value: "Contradictory Assertions" } });
  expect(screen.getByRole("button", { name: /^E000/ })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^E001/ })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("One account changes to a denial. The disputed relationship becomes unresolved.")).toBeVisible();
});

it("retains verified hypotheses and difficulty axes with the selected sample", () => {
  render(<BenchmarkSampleExplorer run={makeRun(context)} />);
  const details = screen.getByText("Research details");
  fireEvent.click(details);
  expect(screen.getByText(/Adversarial Hypothesis/)).toBeVisible();
  expect(screen.getByText(context.shortcuts)).toBeVisible();
  expect(screen.getByText(/Primary difficulty axis/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: /^E001/ }));
  expect(details.closest("details")).toHaveAttribute("open");
});

it("does not invent research context when there is no retained context or aggregate", () => {
  render(<BenchmarkSampleExplorer run={{ ...makeRun(), benchmark: null }} />);
  expect(screen.queryByText("Research details")).not.toBeInTheDocument();
});

it.each([
  ["complete_with_failures", "1/2", "Proof complete", "Exact and equivalent"],
  ["pending", "0/2", "Proof incomplete", "Exact-only"],
] as const)("uses the %s evaluation basis across the case and relationship list", async (
  state, count, relationshipStatus, basis,
) => {
  const run = makeRun(context);
  const observation = run.observations[0];
  const first: ProofTarget = {
    edge: ["Orla", "parent_of", "Leona"], status: "incomplete", joint_only: false, alternatives: [],
  };
  const missed: ProofTarget = {
    edge: ["Tobin", "parent_of", "Orla"], status: "missed", joint_only: false, alternatives: [],
  };
  observation.benchmark = {
    ...observation.benchmark!,
    proof_targets: [first, missed],
    expected_relationships: [{ edge: first.edge, quotes: [] }, { edge: missed.edge, quotes: [] }],
  };
  const targets: SemanticTarget[] = [first, missed].map((proof, index) => ({
    id: String(index), condition: "E000", edge: proof.edge,
    status: index === 0 ? "judged" : "deterministic_delivery_failure",
    deterministic: { exact_outcome: index === 0 ? "incomplete" : "missing_relationship",
      best_exact_pair_coverage: 0, joint_only: false },
    members: [], quotations: [], exact_matches: {}, semantic_members: index === 0 ? ["M1"] : [],
    routes: [{ members: ["M1"], matched_members: index === 0 ? ["M1"] : [], complete: index === 0 }],
    candidate_pairs: [], decisions: [], error: null, invalid_response: null, provider: null, reuse: null,
  }));
  vi.mocked(getEvaluation).mockResolvedValueOnce({ state, run_id: run.id, targets } as SemanticEvidenceReport);
  const active = {
    ...run, lifecycle: state === "pending" ? "running" : "failed",
    benchmark_v4: { state: "complete" } as RunDetail["benchmark_v4"],
  };
  const { rerender } = render(<BenchmarkSampleExplorer run={active} />);

  expect(await screen.findByText(`Annotated relationships · ${basis}`)).toBeVisible();
  expect(screen.getByRole("button", { name: /^E000/ })).toHaveTextContent(`Proof Completion ${count}`);
  expect(screen.getByText(`Annotated relationships · ${basis}`).parentElement).toHaveTextContent(count);
  fireEvent.click(screen.getByRole("button", { name: "Relationships 2" }));
  const recovered = screen.getByRole("button", { name: new RegExp(`Orla parent of Leona.*${relationshipStatus}`) });
  expect(recovered).toBeVisible();
  expect(screen.getByRole("button", { name: /Tobin parent of Orla.*Proof missed/ })).toBeVisible();
  fireEvent.click(recovered);
  const panel = within(screen.getByRole("region", { name: "Selected relationship evidence" }));
  expect(await panel.findByText(state === "pending"
    ? "Exact-only baseline · evidence equivalence pending or interrupted"
    : "Exact and equivalent matches · assessment finished with failures")).toBeVisible();
  expect(panel.getByText(state === "pending" ? "Incomplete proof" : "Complete proof")).toBeVisible();

  if (state === "pending") {
    const unified = { ...active, plan: { preview: { evidence_call_maximum: 71 } } as RunDetail["plan"] };
    rerender(<BenchmarkSampleExplorer run={unified} />);
    expect(screen.getByRole("button", { name: /^E000/ })).toHaveTextContent("Proof Completion Pending");
    expect(screen.getByRole("button", { name: /^E000/ })).toHaveTextContent("Graph F1 Pending");
    expect(screen.queryByText("0/2", { exact: true })).not.toBeInTheDocument();

    vi.mocked(getEvaluation).mockResolvedValueOnce({
      state: "complete", run_id: run.id, targets,
    } as SemanticEvidenceReport);
    rerender(<BenchmarkSampleExplorer run={{ ...unified, lifecycle: "complete" }} />);
    expect(await panel.findByText("Complete proof")).toBeVisible();
    expect(screen.getByRole("button", { name: /^E000/ })).toHaveTextContent("Proof Completion 1/2");
    expect(screen.getByText("Annotated relationships · Exact and equivalent").parentElement).toHaveTextContent("1/2");
  }
});
