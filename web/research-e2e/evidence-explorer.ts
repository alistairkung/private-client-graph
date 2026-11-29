import { expect, type Page } from "@playwright/test";

export async function openSamples(page: Page) {
  const samples = page.getByRole("complementary", { name: "Samples" });
  const browse = page.getByRole("button", { name: "Browse samples" });
  await expect(samples.or(browse).filter({ visible: true }).first()).toBeVisible();
  if (!(await samples.isVisible())) await browse.click();
  return samples;
}

export async function inspectMissingRelationship(page: Page) {
  await page.getByRole("group", { name: "Comparison view" }).getByRole("button", { name: /^Relationships/ }).click();
  const filters = page.getByRole("group", { name: "Filter relationships" });
  await filters.getByRole("button", { name: /^Missing/ }).click();
  const row = page.getByRole("list", { name: "Relationship outcomes" }).getByRole("button", { name: /Missing/ }).first();
  await row.click();
  await expect(page.getByText("No predicted relationship", { exact: true })).toBeVisible();
  return row;
}

export async function openApprovedQuotation(page: Page) {
  const evidence = page.getByRole("region", { name: "Selected relationship evidence" });
  const quote = evidence.getByRole("button", { name: /^Read Approved quotation/ }).first();
  const text = await quote.locator("q").innerText();
  await quote.click();
  const reader = page.getByRole("region", { name: "Source reader" });
  await expect(reader.locator("mark").first()).toHaveText(text);
  return reader;
}
