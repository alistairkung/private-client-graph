import { expect, test } from "@playwright/test";
import type { WorkspaceDetail } from "../research/shared/contracts";

for (const reducedMotion of ["reduce", "no-preference"] as const) {
  test(`chart selection stays synchronized with the inspected Run under ${reducedMotion}`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion });
    const { workspace }: { workspace: WorkspaceDetail } = await (
      await page.request.get("/api/research-results/showcase")
    ).json();
    const firstNumber = workspace.run_numbers![workspace.run_ids[0]];
    const secondNumber = workspace.run_numbers![workspace.run_ids[1]];
    const lastNumber = workspace.run_numbers![workspace.run_ids.at(-1)!];
    const requests = new Set<string>();
    page.on("request", request => {
      if (new URL(request.url()).pathname.startsWith("/api/")) requests.add(`${request.method()} ${new URL(request.url()).pathname}`);
    });
    await page.goto("/research-results");
    const evaluation = page.getByRole("region", { name: "PCG Evaluation" });
    const plot = page.getByRole("figure", { name: "Combined Graph F1", exact: true });
    const first = plot.getByRole("button", { name: new RegExp(`^Run ${firstNumber} ·`) });
    const second = plot.getByRole("button", { name: new RegExp(`^Run ${secondNumber} ·`) });
    await expect(evaluation.getByText(`Run ${lastNumber}`, { exact: true })).toBeVisible();
    await second.focus();
    await second.press("Space");
    await expect(second).toHaveAttribute("aria-pressed", "true");
    await expect(evaluation.getByText(`Run ${secondNumber}`, { exact: true })).toBeVisible();
    await expect(evaluation.getByText("Evidence-Focused Extraction", { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: `Run ${secondNumber} details` })).toBeVisible();
    await page.getByRole("link", { name: "Skip to research results" }).press("Enter");
    await expect(page.getByRole("main", { name: "Research results" })).toBeFocused();
    await page.reload();
    await expect(second).toHaveAttribute("aria-pressed", "true");
    await page.getByLabel("Compare with verified Run").selectOption({ index: 1 });
    await expect(page.getByText("Comparable benchmark scope", { exact: false })).toBeVisible();
    await first.click();
    await expect(evaluation.getByText(`Run ${firstNumber}`, { exact: true })).toBeVisible();
    expect([...requests].every(path => path.startsWith("GET /api/research-results/showcase"))).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}

test("phone readers select Runs from exact scores above the chart", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Touch navigation is exercised in the phone project.");
  await page.goto("/research-results");
  const evaluation = page.getByRole("region", { name: "PCG Evaluation" });
  const history = page.getByRole("region", { name: "Run history and performance" });
  const legend = history.locator('[aria-label="Agent Designs"]');
  const summary = history.getByText("Exact run scores", { exact: true });
  const plot = history.getByRole("figure", { name: "Combined Graph F1", exact: true });
  await expect(legend.getByText("Parallel Discovery + Reflector + Evidence Completeness", { exact: true })).toBeVisible();
  await expect(legend.getByText("Hackathon Baseline", { exact: true })).toBeHidden();
  expect((await summary.boundingBox())!.y).toBeLessThan((await plot.boundingBox())!.y);

  await summary.tap();
  const baseline = history.getByRole("table", { name: "Run scores and cost estimates" })
    .getByRole("button", { name: /Run 6.*Hackathon Baseline/ });
  await expect(baseline).toBeVisible();
  const tapTarget = (await baseline.boundingBox())!;
  expect(tapTarget.width).toBeGreaterThanOrEqual(44);
  expect(tapTarget.height).toBeGreaterThanOrEqual(44);
  await baseline.tap();
  await expect(legend.getByText("Hackathon Baseline", { exact: true })).toBeVisible();
  await expect(evaluation.locator(".evaluation-run-label")).toHaveText("Run 6 · Hackathon Baseline");
  await expect(plot.getByRole("button", { name: /^Run 6 ·/ })).toHaveAttribute("aria-pressed", "true");
});
