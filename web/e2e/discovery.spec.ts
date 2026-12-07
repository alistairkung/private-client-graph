import { expect, test, type Locator, type Page } from "@playwright/test";

// Private search responses and review tokens must stay out of recorded traces.
test.use({ trace: "off", screenshot: "off", video: "off" });

function typography(locator: Locator) {
  return locator.evaluate((element) => {
    const { fontFamily, fontSize, fontWeight, lineHeight } = getComputedStyle(element);
    return { fontFamily, fontSize, fontWeight, lineHeight };
  });
}

async function dragSource(page: Page, handle: Locator, destination: Locator, viaTouch: boolean) {
  await handle.scrollIntoViewIfNeeded();
  await destination.scrollIntoViewIfNeeded();
  const [origin, target] = await Promise.all([handle.boundingBox(), destination.boundingBox()]);
  if (!origin || !target) throw new Error("The drag handle and destination must be visible");
  const x = origin.x + origin.width / 2;
  const startY = origin.y + origin.height / 2;
  const endY = target.y + target.height / 2;
  if (viaTouch) {
    const touch = await page.context().newCDPSession(page);
    try {
      await touch.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y: startY }] });
      await touch.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: endY }] });
      await touch.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    } finally {
      await touch.detach();
    }
  } else {
    await page.mouse.move(x, startY);
    await page.mouse.down();
    await page.mouse.move(x, endY, { steps: 8 });
    await page.mouse.up();
  }
}

test("sixth original email leads to an approved PDF and publicly reopened Evidence", async ({
  page,
  browser,
  baseURL,
}, info) => {
  const reference = "ALDER/" + info.project.name + "/" + crypto.randomUUID();
  const reader = await browser.newContext({
    ignoreHTTPSErrors: true,
    baseURL,
  });
  try {
    await page.goto("/auth/login?next=/app/matter-proposals/new");
    const upload = page.getByRole("radio", { name: "Upload PDFs" });
    const workspace = page.getByRole("radio", { name: "Search Workspace" });
    const sourceMethods = page.getByRole("group", {
      name: "How would you like to add Sources?",
    });
    await expect(upload).toBeChecked();
    await page.evaluate(() => document.fonts.ready);
    const methodBounds = await sourceMethods.boundingBox();
    const pdfBounds = await page.locator(".intake-form").boundingBox();
    const pdfHeading = await typography(page.getByText("Matter identity", { exact: true }));
    const pdfReference = page.getByLabel("External Matter reference", { exact: true });
    const pdfField = await typography(pdfReference);
    await pdfReference.fill(reference);
    await upload.focus();
    await page.keyboard.press("ArrowRight");
    await expect(workspace).toBeChecked();
    const searchHeading = page.getByRole("heading", { name: "Search Workspace" });
    await expect(searchHeading).toBeVisible();
    expect(await typography(searchHeading)).toEqual(pdfHeading);
    expect(await typography(page.getByLabel("Matter or document"))).toEqual(pdfField);
    expect(await sourceMethods.boundingBox()).toMatchObject({
      x: methodBounds?.x,
      width: methodBounds?.width,
      height: methodBounds?.height,
    });
    expect(await page.locator(".discovery-setup").boundingBox()).toMatchObject({
      x: pdfBounds?.x,
      width: pdfBounds?.width,
    });
    await workspace.press("ArrowLeft");
    await expect(upload).toBeChecked();
    await expect(page.getByLabel("External Matter reference", { exact: true })).toHaveValue(reference);
    await workspace.check();
    // Hold only the second batch so we can interact with the first results deterministically.
    let releaseBatch!: () => void;
    const gate = new Promise<void>(resolve => { releaseBatch = resolve; });
    await page.route("**/discovery/inspect", async route => {
      await gate;
      await route.continue();
    });
    await page.getByRole("searchbox", { name: "Matter or document" }).fill("Alder Trust");
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Alder Trust", exact: true })).toBeFocused();
    await expect(page.getByText("Still searching emails and PDFs…")).toBeVisible();
    await expect(page.getByText("Checked 5 of 5 emails for leads.")).toBeVisible();
    await expect(page.getByRole("button", { name: "All results" })).toBeInViewport();
    const suggestions = page.getByRole("button", { name: /Suggested follow-up searches/ });
    if (info.project.name === "phone") {
      await expect(page.getByRole("button", { name: "Search for Alice Reed" })).toBeHidden();
      await suggestions.click();
    }
    await page.getByRole("button", { name: "Search for Alice Reed" }).click();
    const uninspected = page.getByRole("button", { name: "Read Uninspected email 6" });
    await uninspected.click();
    const email = page.getByRole("dialog", { name: "Alice Reed dispatch" });
    await expect(email).toContainText("Cora Patel will circulate the signed deed.");
    await expect(email.getByText("corpus@example.invalid")).toBeVisible();
    await expect(email.getByText("synthetic@example.test")).toBeVisible();
    await expect(email.getByText("Sent", { exact: true })).toBeVisible();
    await expect(email.locator("time")).toBeVisible();
    await expect(email.getByText("Bcc", { exact: true })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(email).toHaveCount(0);
    await expect(uninspected).toBeFocused();
    await expect(page.getByRole("button", { name: /^Preview \d+ Sources?$/ })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Search for Mara Voss" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Search for Cora Patel" })).toHaveCount(0);
    await page.getByRole("button", { name: "Select all 6 results" }).click();
    const dispatch = page.getByLabel("Uninspected email 6 · Email", { exact: true });
    await dispatch.uncheck();
    releaseBatch();
    await expect(page.getByText("Original search complete.")).toBeVisible();
    await expect(page.getByRole("blockquote").first()).toHaveText(
      "Mara Voss will circulate the executed appointment separately.",
    );
    await page.getByRole("button", { name: "Search for Mara Voss" }).click();
    await page.getByRole("button", { name: "Show results for Mara Voss" }).click();
    await expect(page.getByRole("heading", { name: "Found via Mara Voss" })).toBeFocused();
    await page.getByRole("button", { name: "Add 4 new results" }).click();
    await page.getByLabel("Alder Trust parking minutes · PDF").uncheck();
    await expect(page.getByText("8 selected", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Selected (8)" }).click();
    const moveUp = page.getByRole("button", { name: "Move Mara Voss appointment up" });
    const appointmentRow = page.locator(".discovery-row").filter({ has: moveUp });
    const originalPosition = Number(await appointmentRow.getAttribute("data-source-position"));
    await moveUp.press("Enter");
    await expect(moveUp).toBeFocused();
    await expect(appointmentRow).toHaveAttribute("data-source-position", String(originalPosition - 1));
    await page.getByRole("button", { name: "Move Mara Voss appointment down" }).click();
    await expect(appointmentRow).toHaveAttribute("data-source-position", String(originalPosition));

    const order = page.getByRole("list", { name: "Publication order" });
    const precedingRow = order.locator(".discovery-row").nth(originalPosition - 1);
    await dragSource(page, appointmentRow.locator(".discovery-grip"), precedingRow, info.project.name === "phone");
    await expect(appointmentRow).toHaveAttribute("data-source-position", String(originalPosition - 1));
    await expect(page.getByText(/Mara Voss appointment moved to position/)).toBeAttached();
    const previewButton = page.getByRole("button", { name: "Preview 8 Sources" });
    await page.getByRole("heading", { name: "Select Sources" }).evaluate(heading => heading.scrollIntoView());
    await expect(previewButton).toBeInViewport();
    await previewButton.click();
    const readerIndex = page.getByRole("list", { name: "Publication order" });
    const indexButtons = readerIndex.getByRole("button");
    const article = page.locator(".discovery article");
    await expect(indexButtons).toHaveCount(8);
    await expect(article).toHaveCount(1);
    await expect(page.getByRole("button", { name: "Previous Source" })).toBeDisabled();
    const titles: string[] = [];
    const preview: string[] = [];
    for (let index = 0; index < 8; index++) {
      if (index) await page.getByRole("button", { name: "Next Source" }).click();
      await expect(indexButtons.nth(index)).toHaveAttribute("aria-pressed", "true");
      titles.push(await article.locator("h3").innerText());
      preview.push((await article.locator("pre").textContent()) ?? "");
    }
    await expect(page.getByRole("button", { name: "Next Source" })).toBeDisabled();
    const appointment = titles.indexOf("Mara Voss appointment");
    expect(appointment).toBe(originalPosition - 1);
    expect(appointment).toBeGreaterThanOrEqual(5);
    expect(preview[appointment]).toBe("Alice Example is the parent of Ben Example.");
    await page.getByLabel("External Matter reference").fill(reference);
    await page.getByLabel("Matter title").fill("Alder Trust review");
    await expect(
      page.getByRole("button", { name: "Create public proposal" }),
    ).toBeDisabled();
    const listed = await (
      await reader.request.get("/api/matter-proposals")
    ).json();
    expect(
      listed.some(
        (p: { external_reference: string }) =>
          p.external_reference === reference,
      ),
    ).toBe(false);
    await page.getByLabel("I approve publishing these 8 synthetic Sources in this order.").check();
    await page.getByRole("button", { name: "Create public proposal" }).click();
    await expect(page).toHaveURL(/\/app\/matter-proposals\/[a-f0-9-]+$/);
    const proposal = await (
      await reader.request.get(page.url().replace("/app/", "/api/"))
    ).json();
    const sources = titles.map((title, index) => ({
      id: "source_" + String(index + 1).padStart(3, "0"), title, text: preview[index],
    }));
    expect(proposal.state.sources).toEqual(sources);
    expect(proposal.state.evidence).toContainEqual(expect.objectContaining({
      source_id: sources[appointment].id, supporting_text: preview[appointment],
    }));
    expect(JSON.stringify(proposal)).not.toMatch(
      /folder-1|alder-label|parking minutes|Cora Patel will circulate|synthetic@example|shortlist/,
    );
    await page
      .getByRole("button", { name: "Confirm proposal", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Confirm and create Matter" })
      .click();
    await expect(page).toHaveURL(/\/app\/matters\/[a-f0-9-]+$/);
    const reopened = await reader.newPage();
    await reopened.goto(page.url());
    await expect(
      reopened.getByRole("heading", { name: "Alder Trust review" }),
    ).toBeVisible();
    await reopened.getByRole("tab", { name: "List", exact: true }).click();
    await reopened.locator("#relationship-0").click();
    await reopened.locator(".source-tabs button").filter({ hasText: "Mara Voss appointment" }).click();
    await expect(reopened.locator(".source-text mark")).toHaveText(preview[appointment]);
    await expect(
      reopened.locator(".source-tabs button[aria-pressed=true]"),
    ).toContainText("Mara Voss appointment");
    const matter = await (
      await reader.request.get(page.url().replace("/app/", "/api/"))
    ).json();
    expect(matter.state.sources).toEqual(proposal.state.sources);
    expect(matter.state.evidence).toEqual(proposal.state.evidence);
  } finally {
    await reader.close();
  }
});

test("inline reconnection after expiry opens a fresh search", async ({
  page,
}) => {
  let generation = 0;
  let expires = 0;
  let searches = 0;
  const root = "**/api/matter-proposals/discovery/";
  await page.clock.install();
  await page.route("**/api/access", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), workspace_connection: true },
    });
  });
  await page.route(root + "connect", async (route) => {
    generation++;
    expires = await page.evaluate(() => Date.now() / 1000 + 300);
    await route.fulfill({
      json: { url: "/app/matter-proposals/new?workspace=ready" },
    });
  });
  await page.route(root + "connection", async (route) => {
    const now = await page.evaluate(() => Date.now());
    await route.fulfill({
      json: {
        connected: expires > now / 1000,
        generation: String(generation),
        expires: expires > now / 1000 ? expires : null,
        account: "synthetic@example.test",
        label: "alder-label",
        folder: "folder-1",
        label_name: "Alder correspondence",
        folder_name: "Alder Trust",
      },
    });
  });
  page.on("request", (request) => {
    if (request.url().endsWith("/discovery/start")) searches++;
  });

  await page.goto("/auth/login?next=/app/matter-proposals/new");
  await page
    .getByRole("radio", { name: "Search Workspace" })
    .click();
  const connect = page.getByRole("button", { name: "Continue to Google" });
  await expect(connect).toBeVisible();
  await expect(page.getByRole("radio", { name: "Search Workspace" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(connect).toBeFocused();
  await connect.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Workspace connected" }),
  ).toBeFocused();
  expect(searches).toBe(0);
  await page.getByRole("searchbox", { name: "Matter or document" }).fill("Alder Trust");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  const deed = page.getByRole("checkbox", { name: /· PDF/ }).first();
  await deed.check();
  await page.getByRole("button", { name: /^Preview \d+ Sources?$/ }).click();
  await expect(page.getByLabel(/I approve publishing/)).toBeVisible();

  const workspace = page.getByRole("radio", { name: "Search Workspace" });
  const upload = page.getByRole("radio", { name: "Upload PDFs" });
  const reference = page.getByRole("textbox", { name: "External Matter reference" });
  await reference.fill("PRIVATE-DRAFT");
  await workspace.press("ArrowLeft");
  await expect(upload).toBeChecked();
  await expect(reference).toHaveValue("");
  await upload.press("ArrowRight");
  await expect(reference).toHaveValue("PRIVATE-DRAFT");
  await expect(page.getByLabel(/I approve publishing/)).toBeVisible();
  await workspace.press("ArrowLeft");
  await page.clock.fastForward(301_000);
  await upload.press("ArrowRight");
  const reconnect = page.getByRole("button", {
    name: "Reconnect",
    exact: true,
  });
  await expect(reconnect).toBeVisible();
  await expect(page.getByLabel(/I approve publishing/)).toHaveCount(0);
  await reconnect.click();
  await expect(
    page.getByRole("searchbox", { name: "Matter or document" }),
  ).toHaveValue("");
  await expect(deed).toHaveCount(0);
  expect(searches).toBe(1);
});
