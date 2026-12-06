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

test("an unavailable prediction still leads to Evidence and a verified comparison", async ({ page }) => {
  await page.goto("/research-results");
  await expect(page.getByText(/Evidence Completeness/, { exact: false }).first()).toBeVisible();
  const cases = page.getByText("Cases & evidence", { exact: true });
  await cases.press("Enter");
  const unavailable = page.getByRole("region", { name: "Unavailable prediction" });
  await expect(unavailable.getByRole("heading", { name: "Predicted graph unavailable" })).toBeVisible();
  await expect(unavailable.getByText("The model response could not be read as relationship data.")).toBeVisible();
  const expected = page.getByRole("region", { name: "Expected graph", exact: true });
  await expect(expected).toBeVisible();
  expect((await unavailable.boundingBox())!.y).toBeLessThan((await expected.boundingBox())!.y);
  await unavailable.getByRole("button", { name: "Inspect expected relationships" }).press("Enter");
  await expect(page.getByRole("region", { name: "Relationship list" })).toBeFocused();

  const comparison = page.getByRole("combobox", { name: "Compare with verified Run" });
  await expect(comparison).toBeEnabled();
  await page.getByRole("button", { name: "Jump to Run comparison" }).press("Enter");
  await expect(comparison).toBeFocused();
  await comparison.selectOption({ label: "Run 6 · Hackathon Baseline" });
  await expect(page.getByText(/Comparable benchmark scope/)).toBeVisible();
  await expect(page.getByRole("table", { name: "PCG Evaluation comparison" })).toBeVisible();
  await expect(cases.locator("..")).toHaveAttribute("open", "");
});
