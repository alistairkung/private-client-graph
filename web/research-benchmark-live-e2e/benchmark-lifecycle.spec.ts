import { expect, test } from "@playwright/test";

test("Benchmark authorizes canonical evaluation by default and exposes unresolved credit", async ({ page }) => {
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
  }).toBe("complete_with_failures");
  const evidence = await (await page.request.get(summary)).json();
  expect([0, 3]).toContain(evidence.operations.reserved_attempts);
  if (evidence.operations.reserved_attempts === 0) {
    expect(evidence.operations.reused_judgments).toBe(2);
  }
  expect(evidence.score_bounds.proof_completion.determinate).toBe(false);
  await expect(page.getByText("Graph generation complete", { exact: true }).first()).toBeVisible();
  await expect(page.getByText(/Evaluation published with.*assessment failure/).first()).toBeVisible();
  await expect(page.getByText("98.59%–100.00%", { exact: true }).first()).toBeVisible();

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
  }).toBe("exact_only");
  const evaluation = page.getByRole("region", { name: "PCG Evaluation" });
  await expect(evaluation.getByRole("status").filter({ hasText: "Exact-only diagnostic" })).toBeVisible();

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
