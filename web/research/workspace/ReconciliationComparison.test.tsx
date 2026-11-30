import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ReconciliationComparisonSummary } from "./RunInspection";

it("shows paired graph recovery, relationship corrections, and evidence changes separately", () => {
  render(<ReconciliationComparisonSummary comparison={{
    parent_run_id: "parent",
    child_run_id: "child",
    recovered_graphs: 2,
    corrected_incorrect_relationships: 3,
    removed_incorrect_relationships: 5,
    preserved_correct_relationships: 12,
    lost_correct_relationships: 1,
    preserved_evidence_attachments: 20,
    lost_evidence_attachments: 4,
    conditions: [],
  }} />);
  const summary = within(screen.getByRole("region", { name: "Paired reconciliation outcomes" }));
  expect(summary.getByText("Previously unavailable graphs recovered · 2")).toBeVisible();
  expect(summary.getByText("Incorrect relationships corrected · 3 · Removed · 5")).toBeVisible();
  expect(summary.getByText("Correct relationships preserved · 12 · Lost · 1")).toBeVisible();
  expect(summary.getByText("Evidence attachments preserved · 20 · Lost · 4")).toBeVisible();
});
