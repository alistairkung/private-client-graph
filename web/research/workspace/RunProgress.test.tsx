import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { RunProgress } from "./RunProgress";
import { WorkbenchRunActivity } from "./WorkbenchRunActivity";

it("uses frozen inputs processed, including failed outcomes", () => {
  const coverage = { planned: 5, pending: 3, scored: 1, failed: 1, uncertain: 0, unavailable: 0 };
  const { rerender } = render(<RunProgress coverage={coverage} delayed={false} />);
  const progress = screen.getByRole("progressbar", { name: "Benchmark inputs processed" });
  expect(progress).toHaveAttribute("aria-valuemax", "5");
  expect(progress).toHaveAttribute("aria-valuenow", "2");
  expect(screen.getByText("1 scored · 1 failed · 3 pending")).toBeVisible();
  rerender(<RunProgress coverage={coverage} delayed />);
  expect(progress).toHaveAttribute("aria-valuenow", "2");
  expect(screen.getByRole("status")).toHaveTextContent("Showing the last verified update.");
});

it("has no numeric value until the frozen input count is available", () => {
  render(<RunProgress delayed={false} />);
  expect(screen.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
});

it("shows saved Evidence verification after execution ends", () => {
  render(<WorkbenchRunActivity number={12} lifecycle="complete" assessing verifying delayed={false} />);
  expect(screen.getByRole("status")).toHaveTextContent("Verifying saved evidence");
  expect(screen.getByRole("progressbar", { name: "Evidence checks finished" })).not.toHaveAttribute("aria-valuenow");
});

it("uses native progress when the active Run's full evidence cannot be read", () => {
  const coverage = { planned: 35, pending: 28, scored: 0, failed: 7, uncertain: 0, unavailable: 0 };
  render(<WorkbenchRunActivity number={13} lifecycle="running" coverage={coverage} delayed={false}
    executionStatus={{ message: "Executing the Agent Design and constructing graphs.",
      completed_observations: 27, planned_observations: 35 }} />);
  expect(screen.getByRole("progressbar", { name: "Benchmark inputs processed" })).toHaveAttribute("aria-valuenow", "27");
  expect(screen.getByRole("status")).toHaveTextContent("Executing the Agent Design and constructing graphs.");
});
