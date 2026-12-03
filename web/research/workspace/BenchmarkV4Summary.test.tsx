import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import type { BenchmarkStageUsage } from "../shared/contracts";
import { PipelineUsage } from "./BenchmarkV4Summary";

it("shows Reflector usage separately from inherited worker and evidence judge usage", () => {
  const reflector: BenchmarkStageUsage = {
    attempts: 2, estimated_cost: 0.13, currency: "USD", unpriced_attempts: 0,
    provider_seconds: 3.5, tokens: { input_tokens: 120, cached_tokens: 85, output_tokens: 15 },
  };
  render(<PipelineUsage complete usage={{
    origin_run_id: "parent", incremental: { ...reflector, attempts: 6 }, reflection: reflector,
    evidence_assessment: { ...reflector, attempts: 4 }, inherited_extraction: { ...reflector, attempts: 70 },
    full_pipeline: { ...reflector, attempts: 76 }, full_pipeline_seconds: 200,
  }} />);

  expect(screen.getByRole("columnheader", { name: "Cached input tokens" })).toBeVisible();
  const row = within(screen.getByRole("row", { name: /Reflector \(included in this Run\)/ }));
  expect(row.getByRole("cell", { name: "2" })).toBeVisible();
  expect(row.getByRole("cell", { name: "85" })).toBeVisible();
  expect(row.getByRole("cell", { name: "3.50 s" })).toBeVisible();
  expect(screen.getByRole("row", { name: /Reused Parallel Discovery workers 70/ })).toBeVisible();
  expect(screen.getByRole("row", { name: /Evidence judge \(included in this Run\) 4/ })).toBeVisible();
});

it("attributes Completeness and its inherited Reflector attempts to separate Runs", () => {
  const stage: BenchmarkStageUsage = {
    attempts: 2, estimated_cost: 0.05, currency: "USD", unpriced_attempts: 0,
    provider_seconds: 1, tokens: { input_tokens: 30, cached_tokens: 0, output_tokens: 5 },
  };
  render(<PipelineUsage complete usage={{
    origin_run_id: "reflector", incremental: stage, completeness: stage,
    reflection: { ...stage, attempts: 3 }, inherited_extraction: { ...stage, attempts: 8 },
    full_pipeline: { ...stage, attempts: 13 }, full_pipeline_seconds: 6,
  }} />);

  expect(screen.getByRole("row", { name: /Inherited Reflector 3/ })).toBeVisible();
  expect(screen.getByRole("row", { name: /Evidence Completeness \(included in this Run\) 2/ })).toBeVisible();
});
