import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ArchitectureBaseline as Baseline, HybridStudy } from "../shared/contracts";
import { ArchitectureBaseline } from "./ArchitectureBaseline";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const baseline: Baseline = {
  state: "incomplete",
  rows: [{
    architecture: "parallel-discovery",
    label: "Parallel Discovery",
    version: 1,
    arm: "A",
    run_id: "run-a",
    qualified_graph: { f1: 0.81, valid_graphs: 33, inputs: 34, without_graph: 1, exact_graphs: 20,
      counts: { tp: 81, fp: 4, fn: 8 }, precision: 0.95, recall: 0.91, outcomes: { scored: 34 } },
    u8: { outcome: "scored", f1: 0.62, matched_citations: 8, reference_citations: 13 },
    semantic: {
      state: "complete_with_failures",
      score_bounds: {
        evidence_support: { lower: 0.7, upper: 0.8, determinate: false },
        proof_completion: { lower: 0.5, upper: 0.5, determinate: true },
        multi_source_coverage: { lower: 0.4, upper: 0.6, determinate: false },
        evidence_adjusted_f1: { lower: 0.65, upper: 0.72, determinate: false },
      },
      warnings: [{ comparison_id: "c-1", condition: "AG000", status: "provider_failed", message: "Usage unknown.", recovery: null }],
      campaign_stop: null,
    },
    operations: {
      graph: {
        origin_run_id: null,
        incremental: { attempts: 1, estimated_cost: 0.02, currency: "USD", unpriced_attempts: 0, tokens: { input_tokens: 10, output_tokens: 3, cached_tokens: 0 }, provider_seconds: 2 },
        inherited_extraction: null,
        full_pipeline: { attempts: 1, estimated_cost: 0.02, currency: "USD", unpriced_attempts: 0, tokens: { input_tokens: 10, output_tokens: 3, cached_tokens: 0 }, provider_seconds: 2 },
        full_pipeline_seconds: 3,
      },
      judge: { reserved_attempts: 2, sealed_attempts: 1, valid_outcomes: null, unknown_usage: 1, tokens: { input_tokens: 100, output_tokens: 30, cached_tokens: 0 }, provider_seconds: 5, estimated_peak_usd: "0.02", known_uncached_peak_usd: "0.01", bound_usd: "0.03" },
      reference_rate_cost: {
        incremental: { known_estimated_usd: 0.02, usage_unknown: [{ attempt_id: "attempt-1", stage: "graph", status: "missing_usage" }], additional_unknown_usage_peak_bound_usd: "0.01" },
        inherited: null,
      },
    },
    matters: [{ matter: "A000", graph_f1: 0.8, conditions: 1, published: 1, graph_f1_delta: 0.1, publication_delta: 1, worst_failure_conditions: [] }],
  }],
  campaign: {
    reserved_attempts: 1, maximum_attempts: 2, bound_usd: "0.03", authorized_usd: "0.04", stop: null,
    matrix_sha256: "a".repeat(64), unique_reused_prior: 1, retained_unresolved_prior: 0,
    upstream_attempts: 0, automatic_retries: 0,
  },
  evaluation: { contract: "pcg-semantic-evidence-pair-v2", policy: "semantic-evidence-reliability-v1", prompt_sha256: "b".repeat(64), roster_sha256: "c".repeat(64), qualified_reference_sha256: "d".repeat(64), scorer_sha256: "e".repeat(64) },
  roster: { qualified_conditions: 34, formal_targets: 71, multi_source_targets: 30, u8: "U8" },
  comparisons: [{
    arm: "A", architecture: "parallel-discovery", left_run_id: "base-a", right_run_id: "run-a", shared_upstream: true, comparable: true,
    paired_bounds: {
      evidence_support: { lower: 0.05, upper: 0.1, determinate: false },
      proof_completion: { lower: 0, upper: 0, determinate: true },
      multi_source_coverage: { lower: -0.1, upper: 0.05, determinate: false },
      evidence_adjusted_f1: { lower: 0.01, upper: 0.04, determinate: false },
    },
  }],
};

it("separates U8, shows conservative semantic bounds and preserves campaign warnings", async () => {
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve({ ok: true,
    json: async () => url.endsWith("/cost-results") ? [] : url.endsWith("/hybrid-study") ? null : baseline,
  })));
  render(<ArchitectureBaseline />);
  expect(await screen.findByText("70.00%–80.00%")).toBeTruthy();
  expect(screen.getByText("62.00%", { exact: false })).toBeTruthy();
  expect(screen.getByText(/8\/13 citations/)).toBeTruthy();
  expect(screen.getByText(/AG000 · provider_failed/)).toBeTruthy();
  expect(screen.getByText(/Usage unknown/)).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Paired semantic changes" })).toBeTruthy();
  expect(screen.getByText("+1.00 pp to +4.00 pp")).toBeTruthy();
  expect(screen.getByText(/conservative incurred-cost bound \$0.03 · authorized ceiling \$0.04/)).toBeTruthy();
  expect(screen.getByText(/\$0.02 known · 1 unknown usage · up to \$0.01 additional/)).toBeTruthy();
  expect(screen.getByText("+1")).toBeTruthy();
  await screen.findByText(/A000/);
  expect(screen.getAllByText("Conservative range")).toHaveLength(3);
  expect(screen.getByRole("status").textContent).toContain("inventory is incomplete");
});

it("shows Hybrid performance and study verdicts alongside the existing baseline", async () => {
  const study: HybridStudy = { experiment_id: "hybrid-research", rows: [{
    run_id: "hybrid-pruning-2", name: "Hybrid + Pruning", graph_f1: 0.8, graphs_published: 25, u8_f1: null,
    semantic: baseline.rows[0].semantic.score_bounds,
    findings: { parent_run_id: "hybrid-control-2", arm: 2, canary_safety: "Failed safety gate",
      documentary_quality: "No Evidence additions", progression: "Do not progress" },
  }] };
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve({ ok: true,
    json: async () => url.endsWith("/cost-results") ? [] : url.endsWith("/hybrid-study") ? study : baseline,
  })));

  render(<ArchitectureBaseline />);

  const table = await screen.findByRole("region", { name: "Hybrid Reflection comparison" });
  expect(within(table).getByRole("link", { name: "Hybrid + Pruning · Arm 2" }).getAttribute("href"))
    .toBe("#workspace=hybrid-research&run=hybrid-pruning-2");
  expect(within(table).getByText("Failed safety gate")).toBeTruthy();
  expect(within(table).getByText("No Evidence additions")).toBeTruthy();
  expect(within(table).getByText("Do not progress")).toBeTruthy();
  expect(screen.getByRole("region", { name: "Architecture baseline comparison" })).toBeTruthy();
});

it("shows an explicit unavailable state when baseline inventory cannot be read", async () => {
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    if (url.endsWith("/cost-results")) return Promise.resolve({ ok: true, json: async () => [] });
    if (url.endsWith("/hybrid-study")) return Promise.resolve({ ok: true, json: async () => null });
    return Promise.reject(new Error("No compatible retained Runs"));
  }));
  render(<ArchitectureBaseline />);
  await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("No compatible retained Runs"));
  expect(screen.getByRole("button", { name: "Retry read" })).toBeTruthy();
});
