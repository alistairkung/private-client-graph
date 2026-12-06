import { expect, test } from "@playwright/test";

test("write home reviews and freezes a new experiment, then reuses it from Experiments", async ({ page, request }, info) => {
  const experimentName = `Workbench home replay ${info.project.name}`;
  const writes: string[] = [];
  page.on("request", sent => {
    if (sent.method() !== "GET" && sent.url().includes("/api/research/v2/")) writes.push(new URL(sent.url()).pathname);
  });
  await page.goto("/");
  const navigation = page.getByRole("navigation", { name: "Workbench navigation" });
  await expect(navigation.getByRole("link", { name: "New run" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("heading", { name: "New run", exact: true })).toBeVisible();

  const form = page.getByRole("form", { name: "New run setup" });
  await expect(form.getByRole("combobox")).toHaveCount(2);
  await form.getByRole("combobox", { name: "Experiment", exact: true }).selectOption("new");
  const name = form.getByRole("textbox", { name: "Experiment name" });
  await name.fill(experimentName);
  await expect(form.getByRole("combobox", { name: "Input origin" })).toHaveValue("fixtures");
  const review = form.getByRole("button", { name: "Review run" });
  await review.click();
  const dialog = page.getByRole("dialog", { name: "Review run" });
  await expect(dialog).toContainText(experimentName);
  await expect(dialog).toContainText("Provider-free replay");
  expect(writes).toEqual(["/api/research/v2/preview"]);

  await dialog.getByRole("button", { name: "Back to setup" }).click();
  await expect(review).toBeFocused();
  await review.click();
  await dialog.getByRole("button", { name: "Freeze Run" }).click();
  await expect(page.getByRole("dialog", { name: "Ready to start Run 1" })).toBeVisible();
  expect(writes.filter(path => path.endsWith("/experiments"))).toHaveLength(1);
  expect(writes.filter(path => path.endsWith("/runs"))).toHaveLength(1);
  expect(writes.filter(path => /\/(start|authorize)$/.test(path))).toHaveLength(0);

  const experimentId = new URLSearchParams(new URL(page.url()).hash.slice(1)).get("workspace");
  expect(experimentId).toBeTruthy();
  const path = `/api/research/v2/experiments/${experimentId}`;
  const before = await (await request.get(path)).json();
  await page.goto("/#experiments=1");
  await expect(navigation.getByRole("link", { name: "Experiments", exact: true })).toHaveAttribute("aria-current", "page");
  await page.getByRole("searchbox", { name: "Search experiments" }).fill(experimentName);
  const row = page.getByRole("row").filter({ hasText: experimentName });
  await expect(row.getByText("frozen", { exact: true })).toBeVisible();
  await row.getByRole("link", { name: `Use ${experimentName} for new run` }).click();
  await expect(form.getByRole("combobox", { name: "Experiment", exact: true })).toHaveValue(experimentId!);
  await review.click();
  await expect(dialog).toContainText(experimentName);
  const afterReview = await (await request.get(path)).json();
  expect(afterReview.draft.revision).toBe(before.draft.revision);
  await dialog.getByRole("button", { name: "Freeze Run" }).click();
  await expect(page.getByRole("dialog", { name: "Ready to start Run 2" })).toBeVisible();
  expect(writes.filter(write => write.endsWith("/experiments"))).toHaveLength(1);
  expect(writes.filter(write => /\/(start|authorize)$/.test(write))).toHaveLength(0);
});

test("a lost freeze response can be retried without creating another experiment or run", async ({ page, request }) => {
  let received: string | undefined;
  await page.route("**/api/research/v2/experiments/*/runs", async route => {
    if (route.request().method() !== "POST" || received) return route.continue();
    const response = await route.fetch();
    expect(response.ok()).toBeTruthy();
    received = (await response.json()).id;
    await route.fulfill({ status: 502, json: { detail: "The freeze response was interrupted." } });
  });
  await page.goto("/");
  const form = page.getByRole("form", { name: "New run setup" });
  await form.getByRole("combobox", { name: "Experiment", exact: true }).selectOption("new");
  await form.getByRole("textbox", { name: "Experiment name" }).fill("Recovered home replay");
  await form.getByRole("button", { name: "Review run" }).click();
  const dialog = page.getByRole("dialog", { name: "Review run" });
  await dialog.getByRole("button", { name: "Freeze Run" }).click();
  await expect(dialog.getByRole("alert")).toContainText("response was interrupted");
  await dialog.getByRole("button", { name: "Freeze Run" }).click();
  await expect(page.getByRole("dialog", { name: "Ready to start Run 1" })).toBeVisible();
  const params = new URLSearchParams(new URL(page.url()).hash.slice(1));
  expect(params.get("run")).toBe(received);
  const result = await (await request.get(`/api/research/v2/experiments/${params.get("workspace")}`)).json();
  expect(result.run_ids).toEqual([received]);
});

test("Agent Design selection keeps the frozen scope and filters verified extraction origins", async ({ page }) => {
  const experiment = "e".repeat(32);
  const verified = "a".repeat(32);
  const otherScope = "b".repeat(32);
  const incompatible = "f".repeat(32);
  const discoveryOrigin = "1".repeat(32);
  const reflectorOrigin = "2".repeat(32);
  const historicalReflector = "3".repeat(32);
  const commitment = "c".repeat(64);
  const inputs = Array.from({ length: 35 }, (_, index) => ({ sample_id: `sample_${index}` }));
  await page.route("**/api/research/v1/capabilities", async route => {
    const response = await route.fetch();
    await route.fulfill({ json: { ...await response.json(), live_enabled: true, live_task: { task_id: "fixture-task", cap: 72 } } });
  });
  await page.route("**/api/research/v2/benchmark-v4", route =>
    route.fulfill({ json: { sha256: commitment, definition: { input_count: 35 }, inputs } }),
  );
  const title = "Verified extractor example";
  const runIds = [verified, otherScope, incompatible, discoveryOrigin, reflectorOrigin, historicalReflector];
  await page.route("**/api/research/v2/experiments", route => route.fulfill({
    json: { items: [{ id: experiment, name: title, integrity: "verified", read_only_import: false, run_ids: runIds }] },
  }));
  await page.route(`**/api/research/v2/experiments/${experiment}`, route => route.fulfill({
    json: { id: experiment, name: title, read_only_import: false, run_ids: runIds,
      run_numbers: { [verified]: 1, [discoveryOrigin]: 4, [reflectorOrigin]: 5, [historicalReflector]: 6 } },
  }));
  await page.route(`**/api/research/v2/experiments/${experiment}/runs`, route => route.fulfill({
    json: runIds.map(id => ({
      id, experiment_id: experiment, lifecycle: "complete", benchmark_v4: { state: "complete" },
      agent_design: id === discoveryOrigin ? { id: "parallel-discovery", name: "Parallel Discovery", version: 1 }
        : id === reflectorOrigin || id === historicalReflector
          ? { id: "parallel-discovery-reflector", name: "Parallel Discovery + Reflector", version: id === reflectorOrigin ? 2 : 3 }
          : { id: id === incompatible ? "extractor-v2" : "extractor-v1",
              name: id === incompatible ? "Evidence-Focused Extraction" : "Hackathon Baseline" },
      plan: { task_id: id === reflectorOrigin ? "retained-task" : "fixture-task", preview: { proposal: {
        execution_mode: "live", benchmark_v4_sha256: id === otherScope ? "d".repeat(64) : commitment,
        input_mode: "fresh", resolver: "none", model: "deepseek-flash", temperature: 0.25, timeout_seconds: 70,
      } } },
    })),
  }));
  await page.route("**/api/research/v2/preview", route =>
    route.fulfill({ status: 422, json: { detail: "No private workload in this browser fixture." } }),
  );

  await page.goto("/");
  const design = page.getByRole("combobox", { name: "Agent Design" });
  await expect(design).toHaveValue("extractor-v1");
  await expect(design.getByRole("option")).toHaveText([
    "Hackathon Baseline", "Evidence-Focused Extraction", "Extraction + Name Resolution", "Parallel Discovery",
    "Reasoned Reconciliation", "Hybrid Reconciliation", "BM25 Hybrid Reconciliation", "Dense Hybrid Reconciliation",
    "Lexical–Dense Hybrid Reconciliation", "Parallel Discovery + Reflector",
    "Parallel Discovery + Reflector + Evidence Recovery", "Parallel Discovery + Reflector + Evidence Completeness",
  ]);
  await design.selectOption("extractor-v2");
  await expect(page.getByText("Single-pass extraction prioritising comprehensive documentary evidence.")).toBeVisible();
  const [freshPreview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(freshPreview.postDataJSON()).toMatchObject({
    input_ids: inputs.map(item => item.sample_id), input_mode: "fresh", execution_mode: "live",
    agent_design_id: "extractor-v2", retained_run_id: null, invocation_cap: 35,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");

  await design.selectOption("parallel-discovery");
  await expect(page.getByText("Independent Graph and Evidence Workers with deterministic merging.")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Verified extraction origin" })).toHaveCount(0);
  const [discoveryPreview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(discoveryPreview.postDataJSON()).toMatchObject({
    input_ids: inputs.map(item => item.sample_id), input_mode: "fresh", execution_mode: "live",
    agent_design_id: "parallel-discovery", retained_run_id: null,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");

  await design.selectOption("hybrid-reconciliation");
  await expect(page.getByText("Independent Graph and Evidence Workers followed by LLM-supported relationship selection and deterministic candidate accounting.")).toBeVisible();
  const workerOrigin = page.getByRole("combobox", { name: "Verified Parallel Discovery origin" });
  await expect(workerOrigin.getByRole("option")).toHaveText(["Run 4 · Parallel Discovery"]);
  await expect(workerOrigin).toHaveValue(discoveryOrigin);
  const [hybridPreview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(hybridPreview.postDataJSON()).toMatchObject({
    input_ids: inputs.map(item => item.sample_id), input_mode: "saved", execution_mode: "live",
    agent_design_id: "hybrid-reconciliation", retained_experiment_id: experiment, retained_run_id: discoveryOrigin,
    temperature: null, timeout_seconds: 90,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");

  await design.selectOption("bm25-hybrid-reconciliation");
  await expect(workerOrigin.getByRole("option")).toHaveText(["Run 4 · Parallel Discovery"]);
  await expect(workerOrigin).toHaveValue(discoveryOrigin);
  const [retrievalPreview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(retrievalPreview.postDataJSON()).toMatchObject({
    input_ids: inputs.map(item => item.sample_id), input_mode: "saved", execution_mode: "live",
    agent_design_id: "bm25-hybrid-reconciliation", retained_experiment_id: experiment, retained_run_id: discoveryOrigin,
    temperature: null, timeout_seconds: 90,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");

  await design.selectOption("dense-hybrid-reconciliation");
  const judgmentAttempts = page.getByRole("spinbutton", { name: "Maximum semantic judgment attempts" });
  await expect(judgmentAttempts).toHaveValue("192");
  await expect(page.getByRole("button", { name: "Review run" })).toBeEnabled();
  await judgmentAttempts.fill("12");
  const [densePreview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(densePreview.postDataJSON()).toMatchObject({
    agent_design_id: "dense-hybrid-reconciliation", retained_run_id: discoveryOrigin,
    evaluation_mode: "semantic", judge_attempt_limit: 12,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");

  await design.selectOption("lexical-dense-hybrid-reconciliation");
  await expect(judgmentAttempts).toHaveValue("192");
  await expect(page.getByRole("button", { name: "Review run" })).toBeEnabled();
  const [combinedPreview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(combinedPreview.postDataJSON()).toMatchObject({
    agent_design_id: "lexical-dense-hybrid-reconciliation", retained_run_id: discoveryOrigin,
    evaluation_mode: "semantic", judge_attempt_limit: 192,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");

  await design.selectOption("parallel-discovery-reflector");
  await expect(workerOrigin.getByRole("option")).toHaveText(["Run 4 · Parallel Discovery"]);
  await expect(workerOrigin).toHaveValue(discoveryOrigin);
  const [reflectorPreview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(reflectorPreview.postDataJSON()).toMatchObject({
    input_ids: inputs.map(item => item.sample_id), input_mode: "saved", execution_mode: "live",
    agent_design_id: "parallel-discovery-reflector", retained_experiment_id: experiment, retained_run_id: discoveryOrigin,
    temperature: null, timeout_seconds: 90,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");

  await design.selectOption("parallel-discovery-reflector-evidence-recovery");
  const recoveryOrigin = page.getByRole("combobox", { name: "Verified Exact-Edge v2 origin" });
  await expect(recoveryOrigin.getByRole("option")).toHaveText(["Run 5 · Parallel Discovery + Reflector"]);
  await expect(recoveryOrigin).toHaveValue(reflectorOrigin);
  const [recoveryPreview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(recoveryPreview.postDataJSON()).toMatchObject({
    input_ids: inputs.map(item => item.sample_id), input_mode: "saved", execution_mode: "live",
    agent_design_id: "parallel-discovery-reflector-evidence-recovery", retained_experiment_id: experiment,
    retained_run_id: reflectorOrigin, temperature: null, timeout_seconds: 90,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");

  await design.selectOption("parallel-discovery-reflector-evidence-completeness");
  await expect(recoveryOrigin.getByRole("option")).toHaveText(["Run 5 · Parallel Discovery + Reflector"]);
  const context = page.getByRole("combobox", { name: "Evidence context" });
  await expect(context).toHaveValue("search");
  await context.selectOption("full_context");
  const [completenessPreview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(completenessPreview.postDataJSON()).toMatchObject({
    input_ids: inputs.map(item => item.sample_id), input_mode: "saved", execution_mode: "live",
    agent_design_id: "parallel-discovery-reflector-evidence-completeness", retained_experiment_id: experiment,
    retained_run_id: reflectorOrigin, completeness_mode: "full_context", temperature: null, timeout_seconds: 90,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");

  await design.selectOption("extractor-v1-generative-resolver");
  await expect(page.getByText("Baseline extraction followed by generative name resolution.")).toBeVisible();
  const origin = page.getByRole("combobox", { name: "Verified extraction origin" });
  await expect(origin.getByRole("option")).toHaveText(["Run 1 · Hackathon Baseline"]);
  await expect(origin).toHaveValue(verified);
  const [preview] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === "/api/research/v2/preview"),
    page.getByRole("button", { name: "Review run" }).click(),
  ]);
  expect(preview.postDataJSON()).toMatchObject({
    input_ids: inputs.map(item => item.sample_id), input_mode: "saved", execution_mode: "live",
    agent_design_id: "extractor-v1-generative-resolver", retained_experiment_id: experiment, retained_run_id: verified,
    invocation_cap: 35, task_call_cap: 72, temperature: 0.25, timeout_seconds: 70,
  });
  await expect(page.getByRole("alert")).toContainText("No private workload in this browser fixture.");
  await page.getByRole("combobox", { name: "Experiment", exact: true }).selectOption("new");
  await expect(design).toHaveValue("extractor-v1-generative-resolver");
  await expect(origin).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Review run" })).toBeDisabled();
});

test("Benchmark v4 confirms the whole Run with one approval", async ({ page }) => {
  const experiment = "e".repeat(32);
  const run = "a".repeat(32);
  const commitment = "c".repeat(64);
  const inputs = Array.from({ length: 35 }, (_, index) => ({ sample_id: `sample_${index}` }));
  const workspace = { id: experiment, name: "Unified evaluation", draft: { revision: 0 },
    read_only_import: false, integrity: "verified", run_ids: [] };
  let preview: Record<string, unknown>;
  await page.route("**/api/research/v1/capabilities", async route => {
    const response = await route.fetch();
    await route.fulfill({ json: { ...await response.json(), live_enabled: true, live_task: { task_id: "fixture-task", cap: 120 } } });
  });
  await page.route("**/api/research/v2/benchmark-v4", route =>
    route.fulfill({ json: { sha256: commitment, definition: { input_count: 35 }, inputs } }),
  );
  await page.route("**/api/research/v2/experiments", route => route.fulfill({ json: { items: [workspace] } }));
  await page.route(`**/api/research/v2/experiments/${experiment}`, route => route.fulfill({ json: workspace }));
  await page.route("**/api/research/v2/preview", async route => {
    preview = {
      proposal: { ...route.request().postDataJSON(), task_call_cap: 206 },
      inputs: [], matrix_call_maximum: 35, planned_observations: 35, invocation_cap: 35,
      extraction_call_maximum: 35, resolution_call_maximum: 0, evidence_call_maximum: 71,
      evidence_judge_model: "deepseek-v4-pro", total_call_maximum: 106, maximum_cost_usd: 13.61,
      task_id: "fixture-task", task_paid_usage: 100, task_paid_allowance: 120, task_paid_remaining: 20,
      agent_token_limits: [1048576, 8192], evidence_token_limits: [12000, 4000],
    };
    await route.fulfill({ json: preview });
  });
  await page.route(`**/api/research/v2/experiments/${experiment}/draft`, route =>
    route.fulfill({ json: { revision: 1 } }),
  );
  await page.route(`**/api/research/v2/experiments/${experiment}/runs`, route =>
    route.fulfill({ json: route.request().method() === "POST" ? { id: run, digest: commitment, preview } : [] }),
  );
  const approvals: unknown[] = [];
  await page.route(`**/api/research/v2/experiments/${experiment}/runs/${run}/authorize-and-start`, async route => {
    approvals.push(route.request().postDataJSON());
    await route.fulfill({ json: { state: "running" } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Review run", exact: true }).click();
  const review = page.getByRole("dialog", { name: "Review run" });
  await expect(review.getByText("106 calls · USD $13.61 estimated maximum")).toBeVisible();
  await expect(review.getByText("100 used · cap 120 → 206")).toBeVisible();
  await expect(review.getByText("deepseek-v4-pro")).toBeVisible();
  await review.getByRole("button", { name: "Authorize and Run" }).click();
  await expect.poll(() => approvals.length).toBe(1);
  expect(approvals[0]).toMatchObject({ approved: true, continuation: false, plan_digest: commitment,
    task_id: "fixture-task", expected_task_usage: 100, expected_task_cap: 120, task_cap: 206 });
  await expect(page.getByRole("button", { name: "Start Run", exact: true })).toHaveCount(0);
});

test("starting the next Benchmark Run selects its loading evaluation immediately", async ({ page }) => {
  await page.goto("/#new=1");
  await page.getByLabel("Experiment name", { exact: true }).fill("Next Run selection fixture");
  await page.getByRole("button", { name: "Create experiment", exact: true }).click();
  await page.getByRole("button", { name: "Review run", exact: true }).click();
  await page.getByRole("button", { name: "Freeze Run", exact: true }).click();
  await page.getByRole("dialog", { name: "Ready to start Run 1" })
    .getByRole("button", { name: "Start Run", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Run 1, F1 .*, complete,/ })).toBeVisible();

  let nextRunId = "";
  let started = false;
  let preview: Record<string, unknown>;
  await page.route("**/api/research/v2/preview", async route => {
    const response = await route.fetch();
    preview = {
      ...await response.json(), task_id: "fixture-task", task_paid_usage: 0, task_paid_allowance: 120,
      evidence_call_maximum: 71, total_call_maximum: 106, maximum_cost_usd: 13.61,
    };
    await route.fulfill({ json: preview });
  });
  await page.route("**/api/research/v2/status", async route => {
    if (!started) return route.continue();
    await route.fulfill({ json: { active_run_id: nextRunId, task_budget: null, accounting_reason: null } });
  });
  await page.route("**/api/research/v2/experiments/*/runs", async route => {
    if (route.request().method() !== "POST") return route.continue();
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    const plan = await response.json();
    nextRunId = plan.id;
    const path = new URL(route.request().url()).pathname + "/" + nextRunId;
    await page.route(`**${path}`, async detail => {
      if (!started) return detail.continue();
      const frozen = await (await detail.fetch()).json();
      await detail.fulfill({ json: {
        ...frozen, lifecycle: "running", artifact_digest: "running-fixture",
        plan: { ...frozen.plan, preview },
        agent_design: { id: "extractor-v2", name: "Extractor v2" },
        benchmark_v4: {
          state: "provisional", observation_origin: "live",
          combined: { f1: 0.42, valid_graphs: 2 }, conditions: [],
        },
        execution_progress: { planned: 5, pending: 3, scored: 2, failed: 0, uncertain: 0, unavailable: 0 },
      } });
    });
    await page.route(`**${path}/authorize-and-start`, approval => {
      started = true;
      return approval.fulfill({ json: { state: "running" } });
    });
    await route.fulfill({ json: { ...plan, preview } });
  });

  await page.reload();
  const selection = page.getByRole("combobox", { name: "Selected Run" });
  await page.getByRole("button", { name: "Next run", exact: true }).click();
  await page.getByRole("button", { name: "Review run", exact: true }).click();
  await page.getByRole("button", { name: "Authorize and Run" }).click();
  const progress = page.getByRole("region", { name: "Run progress" });
  await expect(progress).toContainText("Run 2");
  await expect(progress.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "2 of 5 inputs processed");
  await expect(page).toHaveURL(new RegExp(`&run=${nextRunId}$`));
  await expect(selection).toContainText("Run 2 · Extractor v2");
  await expect(page.getByRole("region", { name: "PCG Evaluation" }).getByText("Loading…", { exact: true })).toHaveCount(5);

  await selection.click();
  await page.getByRole("listbox", { name: "Selected Run" }).getByRole("option", { name: "Run 1", exact: true }).click();
  await expect(selection).toHaveAccessibleDescription("Run 1 complete");
  await expect(progress).toContainText("Run 2");
});
