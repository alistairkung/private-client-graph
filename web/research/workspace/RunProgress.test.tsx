import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { RunProgress } from "./RunProgress";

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
