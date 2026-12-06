import { expect, test } from "@playwright/test";

for (const reducedMotion of ["reduce", "no-preference"] as const) {
  test(`published Evidence opens a highlighted Source under ${reducedMotion}`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion });
    await page.goto("/research-results");
    await page.getByRole("figure", { name: "Combined Graph F1", exact: true })
      .getByRole("button", { name: /Hackathon Baseline, Combined Graph F1/ }).click();
    const disclosure = page.getByText("Cases & evidence", { exact: true });
    await disclosure.focus();
    await disclosure.press("Space");
    await expect(page.getByRole("heading", { name: "Family A · A0" })).toBeVisible();
    await expect(page.locator('[aria-label="Expected graph"]')).toBeVisible();
    const predicted = page.locator('[aria-label="Predicted graph"]');
    const graphSelector = page.getByRole("button", { name: "Predicted", exact: true });
    if (await graphSelector.isVisible()) await graphSelector.click();
    await expect(predicted).toBeVisible();
    await predicted.getByRole("button", { name: /Iona Brell — trustee of — Wrenhollow Settlement/ }).click();
    const selected = page.getByRole("region", { name: "Selected relationship evidence" });
    await expect(selected).toBeFocused();
    await selected.getByRole("button", { name: /Read Approved quotation from VJ3K/i }).click();
    const highlight = page.getByRole("region", { name: "Full quotation and frozen Source" }).locator("mark[data-current]");
    await expect(highlight).toBeVisible();
    await expect(highlight).toContainText(/Wrenhollow Settlement/i);
  });
}
