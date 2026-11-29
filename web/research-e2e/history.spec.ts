import { test, expect } from "@playwright/test";
import type { HistoryPage } from "../research/shared/contracts";
import { inspectMissingRelationship, openApprovedQuotation, openSamples } from "./evidence-explorer";

test("history through comparison, individual error and exact frozen Evidence", async ({
  page,
}) => {
  await page.goto("/#experiments=1");
  const collections = page.getByRole("navigation", { name: "Experiment collections" });
  await expect(collections.getByRole("link", { name: "Experiment runs" })).toHaveAttribute("aria-current", "page");
  const archive = collections.getByRole("link", { name: "Archived studies" });
  await archive.click();
  await expect(archive).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("region", { name: "Archived studies table" })).toBeVisible();
  await page
    .getByRole("searchbox", { name: "Search experiments" })
    .fill("issue-");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(
    page.getByRole("link", { name: "issue-92-pilot", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("checkbox", {
      name: "Compare issue-91-demonstration",
      exact: true,
    })
    .check();
  await page
    .getByRole("checkbox", { name: "Compare issue-92-pilot", exact: true })
    .check();
  await page
    .getByRole("link", { name: "Compare selected experiments" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Comparison coverage" }),
  ).toBeVisible();
  await expect(page.getByText(/Configuration differs/)).toBeVisible();
  await page
    .getByRole("row")
    .filter({ hasText: "case_03_fixture" })
    .filter({ hasText: "Baseline" })
    .getByRole("link", { name: "Inspect right" })
    .click();
  await expect(page.getByRole("heading", { name: "case_03", exact: true })).toBeVisible();
  await inspectMissingRelationship(page);
  const reader = await openApprovedQuotation(page);
  await expect(reader.getByRole("button", { name: "Close reader" })).toBeFocused();
  await expect(page.getByRole("button", { name: /^(start|authorize|stop|next run)/i })).toHaveCount(0);
  const observations = page.getByRole("combobox", { name: "Observation", exact: true });
  await observations.click();
  await page.getByRole("listbox", { name: "Observation" }).getByRole("option", { name: "Treatment · Repetition 1" }).click();
  await expect(observations).toContainText("Treatment · Repetition 1");
  await expect(reader).toHaveCount(0);
  await page
    .getByRole("link", { name: "Back to experiments", exact: true })
    .click();
  await expect(
    page.getByRole("searchbox", { name: "Search experiments", exact: true }),
  ).toHaveValue("issue-");
});

test("empty, incomplete and corrupt history remain explicit", async ({
  page,
}) => {
  await page.goto("/#q=not-a-real-experiment");
  await expect(
    page.getByRole("heading", { name: "No matching experiments" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Clear filters" }).click();
  await page
    .getByRole("link", { name: "incomplete-history", exact: true })
    .click();
  await expect(
    page.getByText(/Incomplete experiment\. Unattempted/),
  ).toBeVisible();
  const samples = await openSamples(page);
  await samples.getByRole("button", { name: /^case_03_fixture/ }).click();
  const observations = page.getByRole("combobox", { name: "Observation" });
  await observations.click();
  await page.getByRole("listbox", { name: "Observation" }).getByRole("option", { name: "Treatment · Repetition 3" }).click();
  await expect(page.getByRole("region", { name: "PCG Evaluation" })).toHaveCount(0);
  await expect(page.getByText("Prediction unavailable for this observation.")).toBeVisible();
  await page
    .getByRole("link", { name: "Back to experiments", exact: true })
    .click();
  await page
    .getByRole("link", { name: "corrupt-history", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Artifact cannot be inspected" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: /retry|run|start/i }),
  ).toHaveCount(0);
});

test("keyboard navigation, browser history and viewport reflow", async ({
  page,
}) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("link", { name: "Skip to workspace" }),
  ).toBeFocused();
  await page.getByRole("link", { name: "issue-92-pilot", exact: true }).click();
  const observations = page.getByRole("combobox", { name: "Observation", exact: true });
  await expect(observations).toContainText("Baseline");
  await observations.click();
  await page.getByRole("listbox", { name: "Observation" }).getByRole("option", { name: "Treatment · Repetition 1" }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    await page.evaluate(() => window.innerWidth),
  );
  await page.goBack();
  await expect(observations).toContainText("Baseline");
  await expect(page.getByRole("heading", { name: "PCG Evaluation" })).toBeVisible();
});

test("narrow back controls restore keyboard focus to the parent context", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "research-narrow", "Narrow navigation only");
  await page.goto("/");
  await page.getByRole("link", { name: "issue-92-pilot", exact: true }).click();
  const samples = await openSamples(page);
  await samples.getByRole("button", { name: /^case_03_fixture/ }).click();
  await expect(page.getByRole("button", { name: "Browse samples" })).toBeFocused();
  const row = await inspectMissingRelationship(page);
  await page.getByRole("button", { name: "Return to selected relationship" }).click();
  await expect(row).toBeFocused();
});

test("case outcome selection survives view changes", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "issue-92-pilot", exact: true }).click();
  const samples = await openSamples(page);
  const outcome = samples.getByRole("combobox", { name: "Samples with outcome" });
  await outcome.selectOption("missing");
  const view = page.getByRole("group", { name: "Comparison view" });
  await view.getByRole("button", { name: /^Relationships/ }).click();
  await view.getByRole("button", { name: "Graphs", exact: true }).click();
  await expect(outcome).toHaveValue("missing");
});

test("retained Issue 92 shows recorded graphs, scores and exact source evidence", async ({ page }) => {
  await page.goto("/#q=issue-92");
  await page.getByRole("link", { name: "issue-92-pilot", exact: true }).click();
  const samples = await openSamples(page);
  await samples.getByRole("searchbox", { name: "Find a case or sample" }).fill("case_03");
  const sample = samples.getByRole("button", { name: /^case_03_fixture/ });
  await expect(sample).toContainText("Graph F1");
  await expect(sample).not.toContainText("Evidence-Adjusted F1");
  await sample.click();
  const expected = page.getByRole("region", { name: "Expected graph" });
  await expect(expected.getByRole("button", { name: /Rebecca Tan.*spouse of.*Jonathan Tan.*missing/i })).toBeVisible();
  await page.getByRole("button", { name: "Relationship confusion matrix" }).click();
  await expect(page.getByRole("table", { name: /Relationship confusion matrix.*case_03_fixture/ })).toBeVisible();
  const predictedTab = page.getByRole("button", { name: "Predicted", exact: true });
  if (await predictedTab.isVisible()) await predictedTab.click();
  await expect(page.getByRole("region", { name: "Predicted graph" })).toBeVisible();
  const observations = page.getByRole("combobox", { name: "Observation", exact: true });
  await observations.click();
  await page.getByRole("listbox", { name: "Observation" }).getByRole("option", { name: "Treatment · Repetition 3" }).click();
  await expect(observations).toContainText("Treatment · Repetition 3");
  await observations.click();
  await page.getByRole("listbox", { name: "Observation" }).getByRole("option", { name: "Baseline" }).click();
  await inspectMissingRelationship(page);
  await openApprovedQuotation(page);
  await page.reload();
  await expect(page.getByText("No predicted relationship", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^(start|authorize|stop|next run)/i })).toHaveCount(0);
});

test("archived execution links open the shared Run record", async ({ page, request }) => {
  const response = await request.get("/api/research/v1/experiments?q=issue-92");
  expect(response.ok()).toBe(true);
  const history: HistoryPage = await response.json();
  const archive = history.items.find(item => item.artifact_path === "issue-92-pilot");
  if (!archive) throw new Error("Archived Issue 92 fixture is missing.");
  await page.goto(`/#experiment=${archive.id}&view=execution`);
  const record = page.getByRole("region", { name: "Run controls" }).getByText("Run record", { exact: true });
  await expect(record.locator("..")).toHaveAttribute("open", "");
  await expect(page.getByText("Artifact identity and integrity", { exact: true })).toBeVisible();
});

test("read-only Workbench does not expose the New run form", async ({ page }) => {
  await page.goto("/#new-run=1");
  await expect(page.getByText(/This composition is read-only/)).toBeVisible();
  await expect(page.getByRole("form", { name: "New run setup" })).toHaveCount(0);
});
