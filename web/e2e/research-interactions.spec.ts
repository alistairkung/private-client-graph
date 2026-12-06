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
