import { expect, test } from "@playwright/test";

const showcase = "/api/research-results/showcase";

test("the landing page opens only the approved read-only Workbench", async ({ page, request }) => {
  const published = await request.get(showcase);
  expect(published.ok()).toBe(true);
  const snapshot = await published.json();
  expect(snapshot.workspace.name).toBe("PCG — Architecture Evaluation Showcase");
  expect(snapshot.programme).toHaveLength(12);
  expect(snapshot.runs.length).toBeGreaterThan(0);
  const baseline = snapshot.runs.find((run: { agent_design: { name: string } }) =>
    run.agent_design.name === "Hackathon Baseline");
  expect(snapshot.workspace.run_numbers[baseline.id]).toBe(6);
  for (const run of snapshot.runs) {
    expect(run.observations).toHaveLength(35);
    expect(run).not.toHaveProperty("provenance");
    expect(run).not.toHaveProperty("authorized_invocations");
  }
  await page.goto("/");
  await page.locator(".landing-research").getByRole("link").click();
  await expect(page).toHaveURL(/\/research-results$/);
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  const brand = page.getByRole("banner").getByRole("link", { name: "Private Client Graph" });
  await expect(brand).toBeVisible();
  await expect(nav.getByRole("link", { name: "Open practitioner prototype" })).toHaveAttribute("href", "/app");
  await expect(nav.locator('[aria-current="page"]')).toHaveAttribute("href", "/research-results");
  await expect(page.getByRole("heading", { name: "Research results", level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: snapshot.workspace.name })).toHaveCount(0);
  await nav.getByRole("combobox", { name: "Language" }).selectOption("zh-CN");
  await expect(page.getByRole("heading", { name: "研究结果", level: 1 })).toBeVisible();
  await page.getByRole("combobox", { name: "语言" }).selectOption("en");
  const evaluation = page.getByRole("region", { name: "PCG Evaluation" });
  await expect(evaluation).toBeVisible();
  await expect(evaluation).toHaveCSS("border-radius", "16px");
  await expect(evaluation.locator(".evaluation-run-label")).toHaveText(`Run 17 · ${snapshot.runs.at(-1).agent_design.name}`);
  await expect(evaluation.getByText("34 qualified Conditions", { exact: true })).toBeVisible();
  await expect(evaluation.getByText(/possible credit from unresolved checks/)).toBeVisible();
  await evaluation.getByText("How to read these scores", { exact: true }).click();
  await expect(evaluation.getByText(/Qualified Conditions have frozen documentary reference keys/)).toBeVisible();
  const workbenchFonts = await page.evaluate(async () => {
    await document.fonts.ready;
    return [...document.fonts].filter(font => font.family === "Public Sans" && font.status === "loaded")
      .map(font => font.weight).sort();
  });
  expect(workbenchFonts).toEqual(["400", "600"]);
  await expect(page.getByRole("heading", { name: "Run history & performance" })).toBeVisible();
  await expect(page.getByText("12 Runs retained · Runs 6–17", { exact: true })).toBeVisible();
  await expect(page.getByRole("tablist", { name: "Performance metrics" })).toHaveCSS("border-radius", "22px");
  await expect(page.getByText("Cases & evidence", { exact: true })).toBeVisible();
  await expect(page.locator(".case-evidence-disclosure")).toHaveCSS("border-radius", "16px");
  await expect(page.getByLabel("Compare with verified Run")).toBeVisible();
  await expect(page.getByRole("button", { name: /Next run|Refresh status|Review additional judging/ })).toHaveCount(0);
  await expect(page.locator(".experiment-sidebar, .workbench-run-bar")).toHaveCount(0);
  expect((await request.post(showcase)).status()).toBe(405);
  expect((await request.get(`${showcase}/evaluations/00000000000000000000000000000000`)).status()).toBe(404);
  expect((await request.get("/api/research-results")).status()).toBe(410);
  expect((await request.get("/api/research-results/download")).status()).toBe(410);
  await page.reload();
  await expect(page.getByRole("heading", { name: "PCG Evaluation", exact: true })).toBeVisible();
  await brand.click();
  await expect(page).toHaveURL(/\/$/);
});

test("an unavailable showcase displays an error with no substitute scores", async ({ page }) => {
  await page.route(`**${showcase}`, route => route.fulfill({ status: 503 }));
  await page.goto("/research-results/");
  await expect(page.getByRole("alert")).toContainText("Verified showcase results are not available yet");
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "PCG Evaluation", exact: true })).toHaveCount(0);
});
