import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { RunDetail } from "../shared/contracts";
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
