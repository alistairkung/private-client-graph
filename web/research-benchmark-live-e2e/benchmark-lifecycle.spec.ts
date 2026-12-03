import { mkdir, writeFile } from "node:fs/promises";
import { expect, test, type Page, type TestInfo } from "@playwright/test";

const stageWait = { timeout: 30_000, intervals: [500, 1_000] };

test("Benchmark authorizes canonical evaluation by default and exposes unresolved credit", async ({ page }, testInfo) => {
  test.setTimeout(90_000);
  await page.goto("/#new=1");
  await page.getByLabel("Experiment name", { exact: true }).fill("Canonical evaluation lifecycle");
  await page.getByRole("button", { name: "Create experiment", exact: true }).click();
  await page.getByLabel("Input origin").selectOption("benchmark-v4");
  await page.getByLabel("Agent Design").selectOption("extractor-v2");
  await expect(page.getByLabel("Benchmark evaluation")).toHaveValue("semantic");

  await page.getByRole("button", { name: "Review run", exact: true }).click();
  const review = page.getByRole("dialog");
  await expect(review).toContainText("Graph authorization ceiling");
  await expect(review).toContainText("Semantic authorization ceiling");
  await expect(review).toContainText("192 attempts");
  const authorized = page.waitForResponse(response => response.url().endsWith("/authorize-and-start"));
  await review.getByRole("button", { name: "Authorize and Run", exact: true }).click();
  const result = await authorized;
  expect(result.ok()).toBe(true);
  const { plan } = await result.json();
  expect(plan.preview.proposal.evaluation_mode).toBe("semantic");
  const summary = `/api/research/v2/semantic-evidence/runs/${plan.id}/summary`;
  await expect.poll(async () => {
    const response = await page.request.get(summary);
    return response.ok() ? (await response.json()).state : response.status();
  }, stageWait).toBe("complete_with_failures");
  const evidence = await (await page.request.get(summary)).json();
  expect([0, 3]).toContain(evidence.operations.reserved_attempts);
  if (evidence.operations.reserved_attempts === 0) {
    expect(evidence.operations.reused_judgments).toBe(2);
  }
  expect(evidence.score_bounds.proof_completion.determinate).toBe(false);
  await expect(page.getByText("Graph generation complete", { exact: true }).first()).toBeVisible();
  await expect(page.getByText(/Evaluation published with.*assessment failure/).first()).toBeVisible();
  await expect(page.getByText("98.59%–100.00%", { exact: true }).first()).toBeVisible();

  await page.getByRole("tab", { name: "Vs Cost" }).click();
  await page.getByRole("radio", { name: "Qualified" }).check();
  const graphPlot = page.getByRole("figure", { name: "Qualified Graph F1" });
  const point = graphPlot.getByRole("button", { name: /Run 1.*Qualified Graph F1/ });
  await expect(point).toBeVisible();
  await point.focus();
  await expect(graphPlot.getByRole("group", { name: "Inspected Run" })).toContainText(/USD 0\.00/);

  await retainCostResult(page, testInfo, plan.id);

  await page.getByRole("button", { name: "Next run", exact: true }).click();
  await page.getByRole("button", { name: "Copy Run 1 configuration", exact: true }).click();
  await page.getByLabel("Benchmark evaluation").selectOption("exact_only");
  await page.getByRole("button", { name: "Review run", exact: true }).click();
  await expect(review).toContainText("Exact-only diagnostic");
  await expect(review).toContainText("0 evidence judge");
  const diagnostic = page.waitForResponse(response => response.url().endsWith("/authorize-and-start"));
  await review.getByRole("button", { name: "Authorize and Run", exact: true }).click();
  const diagnosticResponse = await diagnostic;
  expect(diagnosticResponse.ok()).toBe(true);
  const { plan: exact } = await diagnosticResponse.json();
  expect(exact.preview.proposal.evaluation_mode).toBe("exact_only");
  await expect.poll(async () => {
    const response = await page.request.get(`/api/research/v2/semantic-evidence/runs/${exact.id}/summary`);
    return response.ok() ? (await response.json()).state : response.status();
  }, stageWait).toBe("exact_only");
  const evaluation = page.getByRole("region", { name: "PCG Evaluation" });
  await expect(evaluation.getByRole("status").filter({ hasText: "Exact-only diagnostic" })).toBeVisible();
  await retainCostResult(page, testInfo, exact.id);

  const comparator = page.getByRole("combobox", { name: "Compare with verified Run" });
  await comparator.selectOption(plan.id);
  const comparison = page.getByRole("table", { name: "PCG Evaluation comparison" });
  await expect(comparison.getByRole("row", { name: "Proof Completion" })).toContainText("98.59%–100.00%");
});

test("the architecture leaderboard shows canonical ranges and evaluation status", async ({ page }) => {
  await page.goto("/#architecture-baseline=1");
  const leaderboard = page.getByRole("region", { name: "Architecture leaderboard" });
  const bm25 = leaderboard.getByRole("row").filter({ hasText: "BM25 Hybrid Reconciliation" });
  await expect(bm25).toContainText("60.00%–70.00%");
  await expect(bm25).toContainText("Canonical evaluation settled with bounds");
  await expect(page.getByText("BM25 characterization settled with bounds · Q8 progression failed")).toBeVisible();
});

test("CI Benchmark results can be inspected in the Workbench cost plot", async ({ page }) => {
  await page.goto("/#architecture-baseline=1");
  const section = page.getByRole("region", { name: "CI Benchmark results" });
  const plot = section.getByRole("figure", { name: "Qualified Graph F1 vs cost" });
  const point = plot.getByRole("button", { name: /CI fixture.*85\.00%/ });
  await point.focus();
  await expect(plot.getByRole("group", { name: "Inspected Run" })).toContainText("USD 0.1200");
  await expect(section.getByRole("row", { name: /CI fixture/ })).toContainText("Substituted provider");
  await expect(section.getByRole("row", { name: /Missing usage/ })).toContainText("1 unpriced attempt");
  await expect(plot.getByRole("button", { name: /Missing usage/ })).toHaveCount(0);
});

async function retainCostResult(page: Page, testInfo: TestInfo, run: string) {
  const url = `/api/research/v2/benchmark-v4/cost-results/${run}`;
  await expect.poll(async () => (await page.request.get(url)).status(), stageWait).toBe(200);
  const result = await (await page.request.get(url)).json();
  expect(result.qualified_f1).toBeGreaterThan(0);
  expect(result.cost.estimated_cost).toBeGreaterThan(0);
  await mkdir(testInfo.outputPath("benchmark-cost-results"), { recursive: true });
  await writeFile(testInfo.outputPath("benchmark-cost-results", `${run}.json`), JSON.stringify({
    ...result, provider: "substituted",
  }));
}
