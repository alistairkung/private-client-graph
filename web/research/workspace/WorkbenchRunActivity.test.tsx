import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { SemanticRunSummary } from "../shared/contracts";
import { WorkbenchRunActivity } from "./WorkbenchRunActivity";

it("switches from input coverage to settled evidence checks and never counts an in-flight call as finished", () => {
  const props = { number: 3, lifecycle: "running", delayed: false,
    coverage: { planned: 35, pending: 0, scored: 33, failed: 2, uncertain: 0, unavailable: 0 } };
  const { rerender } = render(<WorkbenchRunActivity {...props} />);
  expect(screen.getByRole("status")).toHaveTextContent("Processing benchmark inputs");
  expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "35 of 35 inputs processed");

  rerender(<WorkbenchRunActivity {...props} assessing />);
  expect(screen.getByRole("status")).toHaveTextContent("Preparing evidence checks");
  expect(screen.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
  const summary = {
    state: "pending", operations: { planned_attempts: 28, reserved_attempts: 8, completed_attempts: 7, reused_judgments: 20 },
  } as SemanticRunSummary;
  rerender(<WorkbenchRunActivity {...props} assessing assessment={{ summary }} />);
  expect(screen.getByRole("status")).toHaveTextContent("Assessing evidence");
  expect(screen.getByRole("progressbar", { name: "Evidence checks finished" }))
    .toHaveAttribute("aria-valuetext", "7 of 28 evidence checks finished");
  expect(screen.queryByText(/35 \/ 35/)).not.toBeInTheDocument();
  rerender(<WorkbenchRunActivity {...props} assessing assessment={{ summary: { ...summary, state: "complete" } }} />);
  expect(screen.getByRole("status")).toHaveTextContent("Publishing evaluation");
  expect(screen.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
});
