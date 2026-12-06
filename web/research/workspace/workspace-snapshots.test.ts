import { expect, it, vi } from "vitest";
import type { RunDetail, RunObservation, RunStatus } from "../shared/contracts";
import { progress } from "../configuration/api";
import { getRun } from "./api";
import { readActiveRun, reconcileRuns, runsToRead } from "./workspace-snapshots";

vi.mock("../configuration/api", () => ({ progress: vi.fn() }));
vi.mock("./api", () => ({ getRun: vi.fn() }));

const observation = (id: string, status: string) => ({ id, status } as RunObservation);
const snapshot = (id: string, lifecycle: string, digest: string, observations: RunObservation[] = []) =>
  ({ id, lifecycle, artifact_digest: digest, observations } as RunDetail);
const verified = (value: RunDetail) => ({ status: "fulfilled", value } as const);

it("retains the selected Run and its observations through a failed read", () => {
  const retained = [snapshot("first", "complete", "a"), snapshot("second", "running", "b", [observation("one", "scored")])];
  const failed = new Map<string, PromiseSettledResult<RunDetail>>([
    ["second", { status: "rejected", reason: new Error("Run artifacts changed during inspection") }],
  ]);
  expect(reconcileRuns(retained, ["first", "second"], failed)).toBe(retained);
  expect(reconcileRuns(retained, ["second"], failed)).toEqual([retained[1]]);
});

it("keeps unchanged graph inputs as other observations advance", () => {
  const scored = observation("one", "scored");
  const pending = observation("two", "not_attempted");
  const previous = snapshot("run", "running", "first", [scored, pending]);
  const next = snapshot("run", "running", "next", [{ ...scored }, { ...pending, status: "scored" }]);
  const [updated] = reconcileRuns([previous], ["run"], new Map([["run", verified(next)]]));
  expect(updated.observations[0]).toBe(scored);
  expect(updated.observations[1]).toBe(next.observations[1]);
  expect(reconcileRuns([updated], ["run"], new Map([["run", verified(next)]]))[0]).toBe(updated);
});

it("polls active, unresolved and failed reads while reusing completed Runs", () => {
  const retained = [snapshot("complete", "complete", "a"), snapshot("active", "complete", "b"), snapshot("pending", "frozen", "c")];
  const ids = ["complete", "active", "pending", "new"];
  expect(runsToRead(ids, retained, new Set(), "active", false)).toEqual(["active", "pending", "new"]);
  expect(runsToRead(ids, retained, new Set(["complete"]), "active", false)).toEqual(ids);
  expect(runsToRead(ids, retained, new Set(), null, true)).toEqual(ids);
});

it("observes retrieval progress without taking the full inspection lock", async () => {
  const status = { active_plan_id: "active", completed_observations: 29,
    plan: { id: "active", preview: { agent_design: { id: "bm25-hybrid-reconciliation" } } } } as RunStatus;
  vi.mocked(progress).mockResolvedValueOnce(status);
  const showProgress = vi.fn();
  const signal = new AbortController().signal;
  await expect(readActiveRun("workspace", "active", undefined, signal, showProgress)).resolves.toBeUndefined();
  expect(progress).toHaveBeenCalledWith("active", signal);
  expect(showProgress).toHaveBeenCalledWith(status);
  expect(getRun).not.toHaveBeenCalled();
});

it("loads the active Run where the native execution endpoint is unavailable", async () => {
  vi.mocked(progress).mockRejectedValueOnce(new Error("Execution endpoint unavailable"));
  const run = snapshot("active", "running", "active-digest");
  vi.mocked(getRun).mockResolvedValueOnce(run);
  const signal = new AbortController().signal;
  await expect(readActiveRun("workspace", run.id, undefined, signal, vi.fn())).resolves.toBe(run);
});
