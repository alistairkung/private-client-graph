import { expect, it } from "vitest";
import type { AgentDesignLabel, RunDetail } from "../shared/contracts";
import { compatibleExtractionRuns } from "./run-configuration";

const design: AgentDesignLabel = {
  id: "parallel-discovery-reflector-evidence-recovery", version: 1,
  name: "Recovery", description: "Recovery", reuse_extraction_from: "parallel-discovery-reflector",
};

function origin(version: number, lifecycle = "complete"): RunDetail {
  return {
    id: `origin-${version}`, lifecycle,
    agent_design: { id: "parallel-discovery-reflector", version },
    benchmark_v4: { state: "complete" },
    plan: { task_id: "historical-parent-task", preview: { proposal: { execution_mode: "live", benchmark_v4_sha256: "frozen" } } },
  } as RunDetail;
}

it("offers only completed Exact-Edge v2 parents and permits a separately authorized recovery task", () => {
  const exact = origin(2);
  expect(compatibleExtractionRuns([origin(1), exact, origin(3), origin(2, "running")], design, "new-task"))
    .toEqual([exact]);
  expect(compatibleExtractionRuns([exact], design)).toEqual([]);
});
