import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Run } from "./Run";

vi.mock("./Pipeline", () => ({ Pipeline: () => null }));
vi.mock("./PlanSummary", () => ({ PlanSummary: () => null }));

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("refreshes published replay results when completion leaves counters unchanged", async () => {
  vi.useFakeTimers();
  let complete = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/research/v1/plans/plan") {
      return Response.json({
        plan: { preview: { proposal: { execution_mode: "replay" } } },
        state: complete ? "complete" : "running",
        result_id: "replay",
        completed_observations: 1,
        planned_observations: 1,
        attempts: 0,
        remaining_attempts: 0,
        uncertain_attempts: 0,
      });
    }
    if (url === "/api/research/v1/experiments/replay") {
      return Response.json({
        history: { id: "replay", integrity: "verified", freshness: complete ? "current" : "changed" },
        configuration: { execution_mode: "replay" },
        cohort_summaries: [],
        samples: [],
      });
    }
    throw new Error(`Unexpected request ${url}`);
  }));

  await act(async () => {
    render(<Run id="plan" params={new URLSearchParams()} edit={() => {}} />);
  });
  expect(screen.getByRole("heading", { name: "Execution · running" })).toBeVisible();
  expect(screen.getByText("Artifact cannot be inspected")).toBeVisible();

  complete = true;
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });

  expect(screen.getByRole("heading", { name: "Execution · complete" })).toBeVisible();
  expect(screen.getByText("Saved replay · No resolution · No provider calls.")).toBeVisible();
});
