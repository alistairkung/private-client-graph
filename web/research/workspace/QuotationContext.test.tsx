import { render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { SemanticEvidenceReport, SemanticTarget } from "../shared/contracts";
import { getEvaluation } from "./api";
import { QuotationContext } from "./QuotationContext";

vi.mock("./api", () => ({ getEvaluation: vi.fn() }));

test("shows supporting spans and keeps exact contradiction flags separate from credit", async () => {
  const qualifier = { id: "Q1.1.after", text: "The handover was suspended.", start: 44, clause: null };
  const supporting = { id: "Q2.1.clause", text: "A RELEASED entry alone constitutes delivery.", start: 112, clause: "2. Delivery" };
  const target: SemanticTarget = {
    id: "a0", condition: "A0", edge: ["Tamsin Kell", "trustee_of", "Wrenhollow Settlement"],
    deterministic: { exact_outcome: "incomplete", best_exact_pair_coverage: 0.5, joint_only: true },
    status: "judged", members: [],
    quotations: [
      { id: "Q1", source: "S1", source_id: "exact", text: "Tamsin is appointed." },
      { id: "Q2", source: "S2", source_id: "LX6R", text: "Effective on delivery under clause 2." },
      { id: "Q3", source: "S3", source_id: "unassessed", text: "Exact line." },
    ],
    exact_matches: { M1: "Q1", M3: "Q3" }, semantic_members: ["M2"], routes: [], candidate_pairs: [],
    decisions: [{
      member_id: "M2", quotation_id: "Q2", verdict: "Equivalent", reason: "The clause defines delivery.",
      material_differences: [],
      occurrences: [{ id: "Q2.1", basis: "context_assisted", citations: [{ span_id: supporting.id, text: supporting.text }] }],
    }],
    context_findings: [{ member_id: "M2", quotation_id: "Q2", occurrence_id: "Q2.1", span: supporting }],
    exact_context_reviews: [{
      member_id: "M1", quotation_id: "Q1", flags: [{ occurrence_id: "Q1.1", reason: "The later line suspends the handover.", span: qualifier }],
    }],
    context_occurrences: { Q2: [{ id: "Q2.1", start: 0, spans: [supporting] }] },
    error: null, invalid_response: null, provider: null, reuse: null,
  };
  const response = { run_id: "run", targets: [target] } as SemanticEvidenceReport;
  vi.mocked(getEvaluation).mockResolvedValue(response);
  render(<QuotationContext runId="run" />);
  const heading = await screen.findByText("M2 / Q2 · Source LX6R · Equivalent");
  expect(within(heading.parentElement!).getByText(supporting.text)).toBeInTheDocument();
  const exactHeading = screen.getByText("M1 / Q1 · Source exact · Exact match");
  expect(within(exactHeading.parentElement!).getByText(/Context flag/)).toBeInTheDocument();
  const unassessed = screen.getByText("M3 / Q3 · Source unassessed · Exact match");
  expect(within(unassessed.parentElement!).getByText("Context unassessed")).toBeInTheDocument();
});
