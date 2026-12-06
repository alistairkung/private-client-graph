import { expect, test } from "@playwright/test";

for (const reducedMotion of ["reduce", "no-preference"] as const) {
  test(`chart selection stays synchronized with the inspected Run under ${reducedMotion}`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion });
    const requests = new Set<string>();
    page.on("request", request => {
      if (new URL(request.url()).pathname.startsWith("/api/")) requests.add(`${request.method()} ${new URL(request.url()).pathname}`);
    });
    await page.goto("/research-results");
    const evaluation = page.getByRole("region", { name: "PCG Evaluation" });
    const plot = page.getByRole("figure", { name: "Combined Graph F1", exact: true });
    const first = plot.getByRole("button", { name: /^Run 1 ·/ });
    const second = plot.getByRole("button", { name: /^Run 2 ·/ });
    await expect(first).toHaveAttribute("aria-pressed", "true");
    await second.focus();
    await second.press("Space");
    await expect(second).toHaveAttribute("aria-pressed", "true");
    await expect(evaluation.getByText("Run 2", { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "Run 2 details" })).toBeVisible();
    await page.getByLabel("Compare with verified Run").selectOption({ index: 1 });
    await expect(page.getByText("Comparable benchmark scope", { exact: false })).toBeVisible();
    await first.click();
    await expect(evaluation.getByText("Run 1", { exact: true })).toBeVisible();
    expect([...requests].every(path => path.startsWith("GET /api/research-results/showcase"))).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}
