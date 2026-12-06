import { act, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Capabilities, WorkspaceDetail } from "../shared/contracts";
import { fixtureConfiguration } from "./run-configuration";
import { Workspace } from "./Workspace";

vi.mock("./DraftEditor", () => ({ DraftEditor: () => null }));

const capabilities: Capabilities = {
  api_version: "1", live_enabled: true, live_reason: "", live_task: null, inputs: [], models: [],
  provider: "deepseek", fresh_input_id: "fresh", maximum_extraction_samples: 1, maximum_resolver_repetitions: 1,
};

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("keeps active retrieval progress visible until verified Run results can be read", async () => {
  vi.useFakeTimers();
  const experiment: WorkspaceDetail = {
    api_version: "2", id: "experiment", name: "Showcase", hypothesis: null, description: null,
    created_at: "2026-12-06", run_ids: ["bm25"], metadata_available: true, read_only_import: false,
    draft: { revision: 0, configuration: fixtureConfiguration([]), copied_from_run: null },
  };
  let active = true;
  const read = vi.fn((path: string) => {
    if (path.endsWith("/status")) {
      return Response.json({ active_run_id: active ? "bm25" : null, task_budget: null, accounting_reason: null });
    }
    if (path.endsWith("/experiments/experiment")) return Response.json(experiment);
    if (path.endsWith("/cases")) return Response.json([]);
    if (path.endsWith("/plans/bm25")) return Response.json({
      state: "running", message: "Assessing evidence equivalence for the final graphs.", active_plan_id: "bm25",
      completed_observations: 35, planned_observations: 35,
      plan: { id: "bm25", preview: { agent_design: { id: "bm25-hybrid-reconciliation" } } },
    });
    if (path.endsWith("/runs/bm25")) return new Promise<Response>(() => {});
    throw new Error(`Unexpected request ${path}`);
  });
  vi.stubGlobal("fetch", read);
  render(<Workspace id="experiment" selected="bm25" select={() => {}} capabilities={capabilities}
    changed={() => {}} saving={() => {}} />);
  await act(async () => vi.advanceTimersByTimeAsync(0));

  const activity = screen.getByRole("region", { name: "Run progress" });
  expect(activity).toHaveTextContent("Assessing evidence equivalence for the final graphs.");
  expect(within(activity).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "35");
  expect(read.mock.calls.some(([path]) => path.endsWith("/runs/bm25"))).toBe(false);

  active = false;
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(screen.getByRole("region", { name: "Run progress" })).toHaveTextContent("Verifying saved evidence");
  expect(read.mock.calls.filter(([path]) => path.endsWith("/runs/bm25"))).toHaveLength(1);
});
