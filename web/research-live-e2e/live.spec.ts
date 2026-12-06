import { inspectMissingRelationship, openApprovedQuotation } from "../research-e2e/evidence-explorer";
import { test, expect, type Locator, type Page } from "@playwright/test";

async function authorizeAndObserve(page: Page, control: Locator, state: "stopped" | "complete") {
  const id = new URLSearchParams(new URL(page.url()).hash.slice(1)).get("plan");
  if (!id) throw new Error("Expected a frozen plan in the browser URL");
  const path = `/api/research/v1/plans/${encodeURIComponent(id)}`;

  // Let the real worker finish within the test budget, then check that its state renders.
  const terminalStatus = page.waitForResponse(async (response) =>
    response.ok() &&
    response.request().method() === "GET" &&
    new URL(response.url()).pathname === path &&
    (await response.json()).state === state,
  );
  await Promise.all([terminalStatus, control.click()]);
  await expect(page.getByRole("heading", { name: `Execution · ${state}`, exact: true })).toBeVisible();
}

test("failed freeze and start commands can be retried and unused runs can be removed", async ({ page }) => {
  await page.goto("/#new=1");
  await page.getByLabel("Experiment name", { exact: true }).fill("Execution recovery");
  await page.getByRole("button", { name: "Create experiment", exact: true }).click();
  const review = page.getByRole("dialog");
  const run = page.getByRole("button", { name: "Review run", exact: true });
  await run.click();

  const freeze = review.getByRole("button", { name: "Freeze Run", exact: true });
  await page.route("**/api/research/v2/experiments/*/runs", (route) =>
    route.fulfill({ status: 409, json: { detail: "Substituted freeze conflict" } }), { times: 1 });
  await freeze.click();
  await expect(review.getByRole("alert")).toContainText("Substituted freeze conflict");
  await freeze.click();

  const start = review.getByRole("button", { name: "Start Run", exact: true });
  await page.route("**/api/research/v2/experiments/*/runs/*/start", (route) =>
    route.fulfill({ status: 409, json: { detail: "Substituted worker error" } }));
  await start.click();
  await expect(review).toHaveCount(0);
  const execution = page.getByRole("region", { name: "Run execution" });
  await expect(execution.getByRole("alert")).toContainText("Substituted worker error");
  await execution.getByRole("button", { name: "Review and retry start" }).click();
  await expect(start).toBeEnabled();
  await review.getByRole("button", { name: "Close review" }).click();
  await execution.getByRole("button", { name: "Remove from history" }).click();
  await review.getByRole("button", { name: "Remove Run", exact: true }).click();
  await expect(execution).toHaveCount(0);
  await expect(page.getByText("0 Runs", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText("0 Runs", { exact: true })).toBeVisible();
});

test("explicit approval, checkpoint, continuation and exact Evidence with substituted provider", async ({
  page,
}, info) => {
  await page.goto("/#legacy-new=1");
  await page.getByRole("button", { name: /Extract relationships/ }).click();
  await page
    .getByRole("combobox", { name: "Execution mode", exact: true })
    .selectOption("live");
  await page.getByRole("button", { name: /Resolve aliases/ }).click();
  await page
    .getByRole("spinbutton", { name: "Resolver repetitions", exact: true })
    .fill("2");
  // Shared task survives every viewport's experiment; this is an explicit proposed cap, not a reset.
  await page
    .getByRole("spinbutton", {
      name: "Proposed total task call cap",
      exact: true,
    })
    .fill("20");
  await page.getByRole("button", { name: "Customize inputs" }).click();
  await page.getByRole("button", { name: "Clear selection" }).click();
  await page.getByRole("checkbox", { name: /case_03_fixture/ }).check();
  await page.getByRole("button", { name: "Apply inputs" }).click();
  await page.getByRole("button", { name: "Review frozen plan" }).click();
  const approve = page.getByRole("button", {
    name: "Authorize and start",
    exact: true,
  });
  await expect(approve).toBeDisabled();
  const budget = page.getByRole("region", {
    name: "Approve bounded live execution",
  });
  await expect(budget).toContainText("Substituted provider browser test task");
  await expect(budget).toContainText(
    "A call cap is not a guaranteed dollar cap",
  );
  await expect(
    page.getByRole("heading", { name: "Execution · frozen", exact: true }),
  ).toBeVisible();
  await page.reload();
  await expect(approve).toBeDisabled();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: `../.impeccable/review/research-live/approval-${info.project.name}.png`,
    fullPage: true,
  });
  const consent = page.getByRole("checkbox", {
    name: "I approve this task cap and bounded live invocation for the frozen plan.",
  });
  await consent.focus();
  await page.keyboard.press("Space");
  await authorizeAndObserve(page, approve, "stopped");
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Execution · stopped", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Review continuation" }).click();
  await expect(
    page.getByRole("button", { name: "Authorize and continue" }),
  ).toBeDisabled();
  await page.screenshot({
    path: `../.impeccable/review/research-live/continuation-${info.project.name}.png`,
    fullPage: true,
  });
  await consent.check();
  await authorizeAndObserve(page, page.getByRole("button", { name: "Authorize and continue" }), "complete");
  await expect(page.getByRole("heading", { name: "PCG Evaluation" })).toBeVisible();
  const observation = page.getByRole("combobox", { name: "Observation", exact: true });
  await observation.click();
  await page.getByRole("listbox", { name: "Observation" }).getByRole("option", { name: "Treatment · Repetition 2" }).click();
  await expect(observation).toContainText("Treatment · Repetition 2");
  await page.getByRole("link", { name: "Inspect persisted results" }).click();
  await expect(page.locator(".workspace-heading")).toContainText("Live experiment");
  await observation.click();
  await page.getByRole("listbox", { name: "Observation" }).getByRole("option", { name: "Baseline" }).click();
  await inspectMissingRelationship(page);
  await openApprovedQuotation(page);
});

test("workspace authorizes before separate start and explicitly continues provisional coverage", async ({
  page,
}) => {
  await page.goto("/#new=1");
  await page
    .getByLabel("Experiment name", { exact: true })
    .fill("Bounded resolver investigation");
  await page
    .getByRole("button", { name: "Create experiment", exact: true })
    .click();
  await page.getByRole("button", { name: "Choose cases" }).click();
  await page.getByRole("button", { name: "Clear selection" }).click();
  await page.getByRole("checkbox", { name: /case_03_fixture/ }).check();
  await page.getByRole("button", { name: "Apply cases" }).click();
  await page.getByRole("button", { name: /Extract relationships/ }).click();
  await page
    .getByRole("combobox", { name: "Execution mode", exact: true })
    .selectOption("live");
  await page.getByRole("button", { name: /Resolve aliases/ }).click();
  await page
    .getByRole("spinbutton", { name: "Resolver repetitions", exact: true })
    .fill("2");
  await page
    .getByRole("spinbutton", { name: "Proposed total task call cap" })
    .fill("20");
  await page.getByRole("button", { name: "Review run", exact: true }).click();
  await page.getByRole("button", { name: "Freeze Run", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Authorize invocation" }),
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "Start Run", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("checkbox", { name: /I approve this task cap/ }).check();
  await page.getByRole("button", { name: "Authorize invocation" }).click();
  await expect(
    page.getByRole("dialog", { name: "Ready to start Run 1", exact: true }),
  ).toBeVisible();
  const frozen = await (
    await page.request.get(
      `/api/research/v2/experiments/${new URLSearchParams(page.url().split("#")[1]).get("workspace")}/runs`,
    )
  ).json();
  expect(frozen[0].attempts).toHaveLength(0);
  await page.getByRole("button", { name: "Start Run", exact: true }).click();
  await expect(
    page.getByRole("heading", {
      name: "Run 1 · Execution · stopped",
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.locator(".chart-point.provisional")).toHaveCount(1);
  await expect(
    page.getByText("Provisional evaluation", { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("button", { name: "Review continuation" }).click();
  await page.getByRole("checkbox", { name: /I approve this task cap/ }).check();
  await page.getByRole("button", { name: "Authorize invocation" }).click();
  await page.getByRole("button", { name: "Continue Run", exact: true }).click();
  await expect(page.getByRole("region", { name: "Run controls" }).getByText("complete", { exact: true })).toBeVisible();
  await expect(page.locator(".chart-point")).toHaveCount(1);
  await expect(page.locator(".chart-point.provisional")).toHaveCount(0);
  await page.getByRole("button", { name: "Next run", exact: true }).click();
  await page.getByRole("button", { name: "Copy Run 1 configuration" }).click();
  await page.getByRole("button", { name: "Review run", exact: true }).click();
  await page.getByRole("button", { name: "Freeze Run", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Authorize invocation" }),
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "Start Run", exact: true }),
  ).toHaveCount(0);
});
