import { fireEvent, render, screen, within } from "@testing-library/react";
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

it("keeps evidence on correct relationships separate from all verified attachments", () => {
  render(<ReconciliationComparisonSummary comparison={{
    parent_run_id: "parent", child_run_id: "child", recovered_graphs: 0,
    corrected_incorrect_relationships: 0, removed_incorrect_relationships: 0,
    preserved_correct_relationships: 1, lost_correct_relationships: 0,
    preserved_evidence_attachments: 2, lost_evidence_attachments: 1,
    verified_attachments: { preserved: 3, added: 4, omitted: 2, reassigned: 1 }, conditions: [],
  }} />);
  expect(screen.getByText("Attachments on correct relationships preserved · 2 · Lost · 1")).toBeVisible();
  expect(screen.getByText("Verified attachments across all relationships · Preserved · 3 · Added · 4 · Omitted · 2 · Reassigned · 1")).toBeVisible();
});

it("distinguishes explicit Reflector pruning, delivery losses, and unresolved flags in the comparison", () => {
  render(<ReconciliationComparisonSummary reflector comparison={{
    parent_run_id: "parent", child_run_id: "child", recovered_graphs: 0, lost_graphs: 1,
    corrected_incorrect_relationships: 0, removed_incorrect_relationships: 1,
    pruned_correct_relationships: 1, preserved_correct_relationships: 6, lost_correct_relationships: 4,
    correct_relationships_lost_to_unavailability: 3, unresolved_correct: 1, unresolved_incorrect: 0,
    preserved_evidence_attachments: 6, lost_evidence_attachments: 4,
    conditions: [{
      family: "A", condition: "A0", reference_scope: "qualified", reconciliation_status: "completed",
      parent_outcome: "scored", parent_failure_detail: null, child_outcome: "scored", child_failure_detail: null,
      graph_recovered: false, graph_lost: false, corrected_incorrect_relationships: [],
      removed_incorrect_relationships: [["Alex", "trustee_of", "Birch Trust"]],
      pruned_correct_relationships: [["Dana", "trustee_of", "Birch Trust"]],
      unresolved_reflection_relationships: [{ relationship: ["Rhea", "beneficiary_of", "Birch Trust"], benchmark_outcome: "correct" }],
      introduced_incorrect_relationships: [], preserved_correct_relationships: [], gained_correct_relationships: [],
      lost_correct_relationships: [["Dana", "trustee_of", "Birch Trust"]], correct_relationship_evidence: [],
      verified_attachments: { preserved: 0, added: 0, omitted: 2, reassigned: 0 },
    }, {
      family: "A", condition: "A1", reference_scope: "qualified", reconciliation_status: "awaiting_publication",
      parent_outcome: "scored", parent_failure_detail: null, child_outcome: "not_attempted", child_failure_detail: null,
      graph_recovered: false, graph_lost: false, corrected_incorrect_relationships: [],
      removed_incorrect_relationships: [], introduced_incorrect_relationships: [], preserved_correct_relationships: [],
      gained_correct_relationships: [], lost_correct_relationships: [], correct_relationship_evidence: [],
      verified_attachments: { preserved: 0, added: 0, omitted: 0, reassigned: 0 },
    }],
  }} />);

  const summary = within(screen.getByRole("region", { name: "Paired Reflector outcomes" }));
  expect(summary.getByText("False positives explicitly removed · 1")).toBeVisible();
  expect(summary.getByText("True positives incorrectly pruned · 1")).toBeVisible();
  expect(summary.getByText("Correct relationships lost to unavailable graphs · 3")).toBeVisible();
  expect(summary.getByText("Unresolved flags on correct relationships · 1")).toBeVisible();
  expect(summary.getByText("Unresolved flags on incorrect relationships · 0")).toBeVisible();
  expect(summary.queryByText(/Incorrect relationships corrected/)).not.toBeInTheDocument();
  fireEvent.click(summary.getByText("Reflector outcomes by Condition"));
  fireEvent.click(summary.getByText("A · A0 · completed"));
  expect(summary.getByText("Child graph · Published")).toBeVisible();
  expect(summary.getByRole("list", { name: "False positives removed" })).toHaveTextContent("Alex · trustee of · Birch Trust");
  expect(summary.getByRole("list", { name: "True positives incorrectly pruned" })).toHaveTextContent("Dana · trustee of · Birch Trust");
  expect(summary.getByRole("list", { name: "Unresolved flags" })).toHaveTextContent("Rhea · beneficiary of · Birch Trust · Correct in benchmark");
  fireEvent.click(summary.getByText("A · A1 · awaiting publication"));
  expect(summary.getByText("Child graph · Pending publication")).toBeVisible();
  expect(summary.queryByText("Child graph · not attempted")).not.toBeInTheDocument();
});
