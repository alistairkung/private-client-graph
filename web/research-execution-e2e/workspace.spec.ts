import { test, expect } from "@playwright/test";

test("persistent Experiment: changed and repeated Runs retain frozen Evidence and independent draft", async ({
  page,
}, info) => {
  await page.goto("/#new=1");
  const form = page.getByRole("form", { name: "New experiment details" });
  await expect(form.getByRole("button", { name: "Create experiment" })).toBeDisabled();
  await expect(form).toHaveCSS("border-radius", "16px");
  await page
    .getByLabel("Experiment name", { exact: true })
    .fill("Does alias resolution improve identity consistency?");
  await page
    .getByLabel("Hypothesis (optional)")
    .fill("Aliases should resolve without losing Evidence.");
  await page
    .getByRole("button", { name: "Create experiment", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Next run", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("region", { name: "Run history and performance" })).toHaveCount(0);
  await expect(page.getByText("5 benchmark inputs selected")).toBeVisible();
  const chooseCases = page.getByRole("button", { name: "Choose cases" });
  await chooseCases.click();
  const caseDialog = page.getByRole("dialog", { name: "Benchmark cases" });
  await expect(caseDialog).toHaveCSS("border-radius", "16px");
  await page.keyboard.press("Escape");
  await expect(chooseCases).toBeFocused();
  await chooseCases.click();
  await page.getByRole("button", { name: "Clear selection" }).click();
  await page.getByRole("checkbox", { name: /case_03_fixture/ }).check();
  await page.getByRole("button", { name: "Apply cases" }).click();
  const nextRun = page.getByRole("button", { name: "Next run", exact: true });
  const setup = page.getByRole("dialog", { name: "Next run", exact: true });
  const reviewRun = page.getByRole("button", { name: "Review run", exact: true });
  async function openSetup() {
    if (!(await setup.isVisible())) await nextRun.click();
  }
  let created = 0;
  const selectedRunHeading = page.locator(".run-inspection > .section-heading h2");
  async function run() {
    const previousHeading = created ? await selectedRunHeading.innerText() : null;
    if (created) await openSetup();
    const review = page.getByRole("dialog", { name: "Review next Run" });
    const setupElement = created ? await setup.elementHandle() : null;
    await reviewRun.click();
    await expect(review).toBeVisible();
    await expect(page.locator("dialog[open]")).toHaveCount(1);
    if (setupElement) expect(await setupElement.evaluate(element => element.matches("dialog[open]"))).toBe(true);
    await expect(
      review.getByRole("button", { name: "Freeze Run", exact: true }),
    ).toBeInViewport();
    await review
      .getByRole("button", { name: "Freeze Run", exact: true })
      .focus();
    await page.keyboard.press("Tab");
    await expect(
      review.getByRole("button", { name: created ? "Close next run" : "Close review" }),
    ).toBeFocused();
    if (created) {
      await review.getByRole("button", { name: "Back", exact: true }).click();
      await expect(setup.getByRole("heading", { name: "Next run" })).toBeFocused();
      expect(await setupElement?.evaluate(element => element.matches("dialog[open]"))).toBe(true);
    }
    await page.keyboard.press("Escape");
    await expect(created ? nextRun : reviewRun).toBeFocused();
    if (created) await openSetup();
    await reviewRun.click();
    if (info.project.name !== "research-compact")
      await review.screenshot({
        path: `../.impeccable/review/flow-review-${info.project.name}.png`,
      });
    await page
      .getByRole("button", { name: "Freeze Run", exact: true })
      .dblclick();
    const frozen = page.getByRole("dialog", {
      name: /Ready to start Run \d+/,
      exact: true,
    });
    await expect(frozen).toBeVisible();
    created++;
    await expect(frozen).toHaveAccessibleName(`Ready to start Run ${created}`);
    if (previousHeading) await expect(selectedRunHeading).toHaveText(previousHeading);
    if (created === 2 && info.project.name !== "research-compact") {
      await frozen.screenshot({
        path: `../.impeccable/review/flow-frozen-${info.project.name}.png`,
      });
      await page.screenshot({
        path: `../.impeccable/review/flow-distinct-${info.project.name}.png`,
        fullPage: true,
      });
    }
    await page.keyboard.press("Escape");
    await page
      .getByRole("button", { name: "Review frozen Run", exact: true })
      .click();
    await expect(frozen).toBeVisible();
    await expect(
      frozen.getByRole("button", { name: "Start Run", exact: true }),
    ).toBeInViewport();
    await page.getByRole("button", { name: "Start Run", exact: true }).click();
    await expect(page.getByRole("button", { name: new RegExp(`^Run ${created}, F1 .*, complete,`) })).toBeVisible();
    await expect(selectedRunHeading).toHaveText(`Run ${created} · ${created === 1 ? "No resolver" : "Generative resolver"}`);
    await expect(page.getByRole("region", { name: "Run controls" })).toBeVisible();
  }
  await run();
  const firstUrl = page.url();
  const firstId = new URLSearchParams(firstUrl.split("#")[1]).get("run");
  const experiment = new URLSearchParams(firstUrl.split("#")[1]).get(
    "workspace",
  );
  const original = await (
    await page.request.get(
      `/api/research/v2/experiments/${experiment}/runs/${firstId}`,
    )
  ).json();
  await nextRun.focus();
  const resultsPosition = () => page.locator(".run-chart").evaluate(element => ({
    top: element.getBoundingClientRect().top,
    scroll: window.scrollY,
  }));
  const beforeSetup = await resultsPosition();
  await openSetup();
  await expect(setup).toBeVisible();
  expect(await resultsPosition()).toEqual(beforeSetup);
  const setupBounds = (await setup.boundingBox())!;
  if (info.project.name === "research-narrow") {
    expect(setupBounds.width).toBe(page.viewportSize()?.width);
    expect(setupBounds.height).toBe(page.viewportSize()?.height);
  }
  await setup.getByRole("button", { name: "Choose cases" }).click();
  const inlineCases = setup.getByRole("group", { name: "Benchmark cases" });
  await expect(inlineCases).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(1);
  await expect(reviewRun).toBeDisabled();
  await inlineCases.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(setup.getByRole("button", { name: "Choose cases" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(nextRun).toBeFocused();
  expect(await resultsPosition()).toEqual(beforeSetup);
  await openSetup();
  await page
    .getByRole("button", { name: "Add alias resolution", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  const addResolver = setup.getByRole("button", { name: "Add generative resolver", exact: true });
  await addResolver.press("Escape");
  await expect(addResolver).toBeHidden();
  await expect(setup).toBeVisible();
  await setup.getByRole("button", { name: "Add alias resolution", exact: true }).click();
  await addResolver.click();
  await page.keyboard.press("Escape");
  await expect(setup).toBeHidden();
  await expect.poll(async () => {
    const response = await page.request.get(`/api/research/v2/experiments/${experiment}`);
    return (await response.json()).draft.configuration.resolver;
  }).toBe("generative");
  await run();
  await run();
  await expect(page.locator(".chart-point")).toHaveCount(3);
  await openSetup();
  const pipeline = setup.locator(".pipeline-workspace");
  const expandedResolver = pipeline.getByRole("button", { name: /Resolve aliases/ });
  if (await expandedResolver.getAttribute("aria-expanded") === "true") await expandedResolver.click();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.evaluate(() => document.fonts.ready);
  await pipeline.locator(".pipeline-viewport").evaluate(element => { element.scrollLeft = 0; });
  await expect(pipeline.locator(".pipeline-node").first()).toHaveCSS("width", "240px");
  await expect(pipeline.locator(".node-header").first()).toHaveCSS("height", "140px");
  await page.mouse.move(0, 0);
  await pipeline.screenshot({ path: info.outputPath("shared-pipeline-workbench.png") });
  await page.keyboard.press("Escape");
  await expect(setup).toBeHidden();
  await page.locator(".run-chart").screenshot({ path: info.outputPath("shared-chart-workbench.png") });
  const history = await (
    await page.request.get(`/api/research/v2/experiments/${experiment}/runs`)
  ).json();
  expect(history).toHaveLength(3);
  expect(history[0].plan).toEqual(original.plan);
  expect(history[0].observations).toEqual(original.observations);
  await page.locator(".chart-point").first().click();
  await expect(
    page.getByRole("heading", { name: "Run 1 · No resolver", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Selected Run evaluation" }),
  ).toBeFocused();
  await expect(
    page.getByRole("heading", { name: "Run 1 · No resolver", exact: true }),
  ).toBeInViewport();
  await expect(page.locator(".run-inspection")).toHaveCount(1);
  await expect(page.locator(".chart-inspection details")).toHaveCount(0);
  await openSetup();
  const resolverNode = setup.getByRole("button", { name: /Resolve aliases/ });
  if ((await resolverNode.getAttribute("aria-expanded")) === "false")
    await resolverNode.click();
  await expect(
    setup.getByRole("region", { name: "Resolve aliases settings" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(setup).toBeHidden();
  await expect(page.getByLabel("Relationship outcome")).not.toBeVisible();
  await page.getByText("Observations & Evidence", { exact: true }).click();
  await page.getByLabel("Relationship outcome").selectOption("missing");
  await page
    .locator(".observation-bench .relationship-list button")
    .first()
    .click();
  if (info.project.name === "research-narrow") {
    const evidence = page.getByRole("region", {
      name: "Selected relationship Evidence",
    });
    await expect(evidence).toBeFocused();
    await expect(evidence).toBeInViewport();
    await page.getByRole("link", { name: "Back to relationships" }).click();
    await expect(
      page.locator(".observation-bench .relationship-list button").first(),
    ).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(evidence).toBeFocused();
  }
  await expect(
    page.getByText("No predicted relationship", { exact: true }),
  ).toBeVisible();
  const expected = await page
    .locator(".evidence-group blockquote")
    .first()
    .innerText();
  await page
    .getByRole("button", { name: "View expected in Source" })
    .first()
    .click();
  await expect(
    page
      .getByRole("article", { name: "Frozen Source" })
      .locator("mark")
      .first(),
  ).toHaveText(expected);
  await openSetup();
  const copyDialog = await setup.elementHandle();
  const copy = setup.getByRole("button", { name: "Copy Run 1 configuration" });
  await copy.click();
  await expect(
    page.getByRole("button", { name: "Add alias resolution", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Review run", exact: true }),
  ).toBeEnabled();
  expect(await copyDialog?.evaluate(element => element.matches("dialog[open]"))).toBe(true);
  await page.reload();
  await expect(page.locator(".chart-point")).toHaveCount(3);
  await openSetup();
  await expect(
    page.getByRole("button", { name: "Add alias resolution", exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(setup).toBeHidden();
  await page.getByRole("tab", { name: "F1 vs Cost" }).click();
  await expect(page.locator(".chart-point")).toHaveCount(3);
  await page.getByRole("tab", { name: "F1 by Run" }).click();
  await page.getByText("Cost and comparison", { exact: true }).click();
  await page.getByLabel("Compare with Run").selectOption(history[1].id);
  await expect(page.getByText(/Comparable benchmark scope/)).toBeVisible();
  await page.getByText("Cost and comparison", { exact: true }).click();
  await openSetup();
  await expect(
    page.getByRole("button", { name: "Review run", exact: true }),
  ).toBeEnabled();
  await expect(page.getByText("Checking draft…", { exact: true })).toHaveCount(
    0,
  );
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("navigation", {
      name: "Experiments",
      exact: true,
      includeHidden: true,
    }),
  ).toBeAttached();
  await page.evaluate(() => window.scrollTo(0, 0));
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  if (info.project.name !== "research-compact")
    await page.screenshot({
      path: `../.impeccable/review/flow-${info.project.name}.png`,
      fullPage: true,
      animations: "disabled",
    });
});

test("an active Run exposes progress and execution controls above the results", async ({ page }) => {
  await page.goto("/#new=1");
  await page.getByLabel("Experiment name", { exact: true }).fill("Active Run progress fixture");
  await page.getByRole("button", { name: "Create experiment", exact: true }).click();
  await page.getByRole("button", { name: "Review run", exact: true }).click();
  await page.getByRole("button", { name: "Freeze Run", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Ready to start Run 1" })).toBeVisible();
  await page.keyboard.press("Escape");

  const params = new URLSearchParams(new URL(page.url()).hash.slice(1));
  const id = params.get("run");
  const endpoint = `/api/research/v2/experiments/${params.get("workspace")}/runs/${id}`;
  const frozen = await (await page.request.get(endpoint)).json();
  await page.route("**/api/research/v2/status", route => route.fulfill({ json: {
    active_run_id: id, task_budget: null, accounting_reason: null,
  } }));
  await page.route(`**${endpoint}`, route => route.fulfill({ json: {
    ...frozen, lifecycle: "running", artifact_digest: "active-fixture",
    evaluation: { ...frozen.evaluation, aggregate: {
      ...frozen.evaluation.aggregate,
      coverage: { planned: 5, pending: 3, scored: 2, failed: 0, uncertain: 0, unavailable: 0 },
    } },
  } }));

  const execution = page.getByRole("region", { name: "Run progress" });
  await expect(execution.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "2 of 5 inputs processed");
  await execution.getByText("Execution details", { exact: true }).click();
  await expect(execution.getByRole("button", { name: "Stop after current attempt" })).toBeEnabled();
  await execution.getByText("Execution details", { exact: true }).click();
  const results = page.locator(".run-chart");
  await expect(results).toBeVisible();
  const executionBox = await execution.boundingBox();
  const resultsBox = await results.boundingBox();
  expect(executionBox!.y + executionBox!.height).toBeLessThan(resultsBox!.y);

  await page.getByRole("button", { name: "Next run", exact: true }).click();
  await page.getByRole("button", { name: "Review run", exact: true }).click();
  await page.getByRole("button", { name: "Freeze Run", exact: true }).click();
  const nextRun = page.getByRole("dialog", { name: "Ready to start Run 2" });
  await expect(nextRun.getByRole("button", { name: "Start Run", exact: true })).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "2");
  await execution.getByText("Execution details", { exact: true }).click();
  await expect(execution.getByRole("button", { name: "Stop after current attempt" })).toBeEnabled();
});

test("sidebar preserves wide preference and traps focus in narrow drawer", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/#new=1");
  const collapse = page.getByRole("button", { name: "Collapse experiments" });
  const expand = page.getByRole("button", { name: "Expand experiments" });
  const create = page.getByRole("link", { name: "New experiment", exact: true });
  for (const width of [1440, 1024, 760]) {
    await page.setViewportSize({ width, height: 1000 });
    await expect(create).toBeVisible();
    const iconBox = (await collapse.boundingBox())!;
    const createBox = (await create.boundingBox())!;
    expect(iconBox.width).toBeGreaterThanOrEqual(44);
    expect(iconBox.y + iconBox.height).toBeLessThanOrEqual(createBox.y);
  }
  await collapse.press("Enter");
  await expect(page.locator("#experiment-sidebar")).not.toBeVisible();
  await expect(expand).toBeFocused();
  const rail = (await page.locator(".experiment-sidebar").boundingBox())!;
  const workspace = (await page.getByRole("main").boundingBox())!;
  expect(rail.x + rail.width).toBeLessThanOrEqual(workspace.x);
  await page.reload();
  await expect(expand).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  const trigger = page.getByRole("button", {
    name: "Experiments",
    exact: true,
  });
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: "Experiments", exact: true });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Close experiments" }).click();
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await dialog.getByRole("link", { name: "Experiments", exact: true }).focus();
  await page.keyboard.press("Tab");
  expect(
    await dialog.evaluate((element) =>
      element.contains(document.activeElement),
    ),
  ).toBe(true);
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await trigger.click();
  await dialog.getByRole("link", { name: "New experiment", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(trigger).toBeFocused();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await expect(expand).toHaveAttribute("aria-expanded", "false");
  await expand.press("Space");
  await expect(collapse).toBeFocused();
  await expect(create).toBeVisible();
});

test("compact insertion preserves rail height and keeps its option visible", async ({
  page,
}, info) => {
  await page.goto("/#new=1");
  await page
    .getByLabel("Experiment name", { exact: true })
    .fill("Compact insertion review");
  await page
    .getByRole("button", { name: "Create experiment", exact: true })
    .click();
  await page.getByRole("button", { name: "Review run", exact: true }).waitFor();
  const rail = page.locator(".pipeline-rail");
  const before = await rail.boundingBox();
  await page
    .getByRole("button", { name: "Add alias resolution", exact: true })
    .click();
  const menu = page.locator(".resolver-menu");
  await expect(menu).toBeVisible();
  expect((await rail.boundingBox())!.height).toBeLessThanOrEqual(
    Math.max(before!.height, 210),
  );
  await expect(menu.getByRole("button")).toHaveCount(1);
  const popup = (await menu.boundingBox())!;
  const frame = (await page.locator(".pipeline-viewport").boundingBox())!;
  expect(popup.x).toBeGreaterThanOrEqual(frame.x);
  expect(popup.x + popup.width).toBeLessThanOrEqual(frame.x + frame.width);
  if (info.project.name !== "research-compact")
    await page.locator(".pipeline-viewport").screenshot({
      path: `../.impeccable/review/flow-insert-${info.project.name}.png`,
    });
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
});

test("opens the frozen Run review when polling arrives before its freeze response", async ({
  page,
}) => {
  await page.goto("/#new=1");
  await page
    .getByLabel("Experiment name", { exact: true })
    .fill("Freeze response ordering");
  await page
    .getByRole("button", { name: "Create experiment", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Next run", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Choose cases" }).click();
  await page.getByRole("button", { name: "Clear selection" }).click();
  await page.getByRole("checkbox", { name: /case_01_fixture/ }).check();
  await page.getByRole("button", { name: "Apply cases" }).click();
  await page.getByRole("button", { name: "Review run", exact: true }).click();
  await expect(
    page.getByRole("dialog", { name: "Review next Run" }),
  ).toBeVisible();

  await page.route("**/api/research/v2/experiments/*/runs", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const response = await route.fetch();
    // Publish the Run, then let ordinary polling mount it before acknowledging freeze.
    await expect(
      page.getByRole("heading", {
        name: "Run 1 · Execution · frozen",
        exact: true,
      }),
    ).toBeVisible();
    await route.fulfill({ response });
  });
  // The route deliberately waits for a polling/render cycle. Start the dialog
  // assertion after that response, so its timeout measures the UI transition.
  const freezeResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      /\/api\/research\/v2\/experiments\/[^/]+\/runs$/.test(response.url()),
  );
  await page.getByRole("button", { name: "Freeze Run", exact: true }).click();
  await freezeResponse;

  const review = page.getByRole("dialog", {
    name: "Ready to start Run 1",
    exact: true,
  });
  await expect(review).toBeVisible();
  await expect(
    review.getByRole("heading", {
      name: "Ready to start Run 1",
      exact: true,
    }),
  ).toBeFocused();
  await expect(
    review.getByRole("button", { name: "Start Run", exact: true }),
  ).toBeEnabled();
});
