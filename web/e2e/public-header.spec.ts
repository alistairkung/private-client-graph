import { expect, test } from "@playwright/test";

for (const locale of ["en", "zh-CN"] as const) {
  test(`landing navigation keeps its language and keyboard controls in ${locale}`, async ({ page }, testInfo) => {
    await page.addInitScript(value => localStorage.setItem("pcg-locale", value), locale);
    await page.goto("/");
    const header = page.locator(".public-header");
    await expect(header).toBeVisible();
    await expect(header.getByRole("link", { name: "Private Client Graph" })).toHaveAttribute("href", "/");
    await expect(header.locator("select")).toHaveValue(locale);
    await expect(header.locator('a[aria-current="page"]')).toHaveCount(0);
    await header.locator("select").focus();
    await expect(header.locator("select")).toBeFocused();
    expect(await header.locator("select").evaluate(element => getComputedStyle(element).outlineStyle)).not.toBe("none");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`shared-header-${locale}.png`) });
  });
}

test("landing navigation remains usable at 280px", async ({ page }) => {
  await page.setViewportSize({ width: 280, height: 800 });
  await page.goto("/");
  const header = page.locator(".public-header");
  await header.locator("select").selectOption("zh-CN");
  await expect(header.getByRole("link", { name: "打开实务原型" })).toBeVisible();
  expect(await header.evaluate(element => {
    const width = window.innerWidth;
    return [...element.querySelectorAll("a, select")].every(control => {
      const rect = control.getBoundingClientRect();
      return rect.left >= 0 && rect.right <= width && rect.height >= 44;
    });
  })).toBe(true);
});
