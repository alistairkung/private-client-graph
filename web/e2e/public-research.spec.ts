import { expect, test } from "@playwright/test";

const showcase = "/api/research-results/showcase";

test("the landing page opens only the approved read-only Workbench", async ({ page, request }) => {
  const published = await request.get(showcase);
  expect(published.ok()).toBe(true);
  const snapshot = await published.json();
  expect(snapshot.workspace.name).toBe("PCG — Architecture Evaluation Showcase");
  expect(snapshot.programme).toHaveLength(12);
  expect(snapshot.runs.length).toBeGreaterThan(0);
  for (const run of snapshot.runs) {
    expect(run.observations).toHaveLength(35);
    expect(run).not.toHaveProperty("provenance");
    expect(run).not.toHaveProperty("authorized_invocations");
  }
  await page.goto("/");
  await page.locator(".landing-research").getByRole("link").click();
  await expect(page).toHaveURL(/\/research-results$/);
  await expect(page.getByRole("heading", { name: "PCG Evaluation", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Run history & performance" })).toBeVisible();
  await expect(page.getByText("Cases & evidence", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Compare with verified Run")).toBeVisible();
  await expect(page.getByRole("button", { name: /Next run|Refresh status|Review additional judging/ })).toHaveCount(0);
  await expect(page.locator(".workbench-run-bar, .public-header")).toHaveCount(0);
  expect((await request.post(showcase)).status()).toBe(405);
  expect((await request.get(`${showcase}/evaluations/00000000000000000000000000000000`)).status()).toBe(404);
  expect((await request.get("/api/research-results")).status()).toBe(410);
  expect((await request.get("/api/research-results/download")).status()).toBe(410);
  await page.reload();
  await expect(page.getByRole("heading", { name: "PCG Evaluation", exact: true })).toBeVisible();
});

test("an unavailable showcase displays an error with no substitute scores", async ({ page }) => {
  await page.route(`**${showcase}`, route => route.fulfill({ status: 503 }));
  await page.goto("/research-results/");
  await expect(page.getByRole("alert")).toContainText("Verified showcase results are not available yet");
  await expect(page.getByRole("heading", { name: "PCG Evaluation", exact: true })).toHaveCount(0);
});
