import { expect, test } from "@playwright/test";
import { openSamples } from "./evidence-explorer";
import type { BenchmarkV4Comparison, BenchmarkV4Summary, EvidenceQuality, SemanticEvidenceReport, SemanticComparison, SemanticRunSummary } from "../research/shared/contracts";

const experiment = "e".repeat(32);
const control = "1".repeat(32);
const treatment = "2".repeat(32);
const reordered = "3".repeat(32);
const workspace = `/api/research/v2/experiments/${experiment}`;

test("read-only import exposes protocol metrics, proof, unavailable and empty graphs", async ({
  page,
  request,
}) => {
  await page.goto(`/#workspace=${experiment}&run=${control}`);
  await expect(page.getByRole("heading", { name: "PCG Evaluation" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Verified results" })).toHaveCount(0);
  const matrix = page.getByRole("table", { name: "Relationship confusion matrix · All conditions" });
  await page.getByRole("button", { name: "Relationship confusion matrix" }).click();
  await expect(matrix).toBeVisible();
  await page.getByText("Cases & evidence", { exact: true }).click();
  const samples = await openSamples(page);
  const natural = samples.getByRole("button", { name: /^F0/ });
  await expect(natural).toContainText("Proof Completion");
  await expect(natural).toHaveAttribute("aria-pressed", "true");
  await natural.click();
  const browse = page.getByRole("button", { name: "Browse samples", exact: true });
  if (await browse.isVisible()) await expect(browse).toBeFocused();
  await expect(matrix).toHaveCount(1);
  const expected = page.getByRole("region", {
    name: "Expected graph",
    exact: true,
  });
  await expected
    .getByRole("button", {
      name: /Morgan Example.*trustee of.*North Example Trust/i,
    })
    .press("Enter");
  const proof = page.getByRole("region", {
    name: "Sufficient Evidence Alternatives",
  });
  await expect(proof.getByText("Quotation differs")).toBeVisible();
  await expect(proof.getByText("Morgan was nominated earlier.")).toBeVisible();
  const member = proof.getByRole("button", {
    name: /Read approved quotation from register/i,
  });
  await member.press("Enter");
  const reader = page.getByRole("region", { name: "Source reader" });
  await expect(reader.locator("mark")).toHaveText(
    "Morgan is the current holder.",
  );
  await reader.getByRole("button", { name: "Close reader" }).press("Enter");
  await expect(member).toBeFocused();
  await proof.getByRole("button", { name: /Alternative 2,/ }).press("Enter");
  await expect(
    proof.getByText("Source missing from this relationship"),
  ).toBeVisible();

  await (await openSamples(page)).getByRole("button", { name: /^F1/ }).click();
  await page.getByRole("group", { name: "Comparison view" }).getByRole("button", { name: "Graphs" }).click();
  await expect(
    page.getByRole("heading", { name: "Predicted graph unavailable", exact: true }),
  ).toBeVisible();
  await expect(expected).toBeVisible();
  await expect(proof).toHaveCount(0);
  const failure = page.getByRole("region", { name: "Unavailable prediction" });
  await failure.getByText(/Retained candidates/).click();
  await expect(
    failure.getByRole("list", { name: "Parsed candidates" }),
  ).toContainText("Invalid quote absent from the Source.");
  await failure.getByText(/Frozen Sources/).click();
  await failure
    .getByRole("combobox", { name: "Source in retained order" })
    .selectOption("1");
  await expect(
    failure.getByRole("region", { name: "Full frozen Source" }),
  ).toContainText("Morgan was nominated earlier.");

  await (await openSamples(page)).getByRole("button", { name: /^G0/ }).click();
  const switchSide = page.getByRole("button", {
    name: "Predicted",
    exact: true,
  });
  if (await switchSide.isVisible()) await switchSide.click();
  await expect(
    page.getByRole("region", { name: "Predicted graph", exact: true }),
  ).toContainText(/graph constructed · 0 relationships/i);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(await page.evaluate(() => window.innerWidth + 1));
  await expect(page).toHaveURL(new RegExp(control + "$"));

  expect(
    (
      await request.post(`${workspace}/runs/${control}/start`, { data: {} })
    ).status(),
  ).toBe(404);
  expect((await request.put(`${workspace}/draft`, { data: {} })).status()).toBe(
    404,
  );
  await expect(
    page.getByRole("button", { name: "Use as next draft" }),
  ).toHaveCount(0);
});

test("graph comparison uses the available width and keeps the inspected view through reflow", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1560, height: 960 });
  await page.goto(`/#workspace=${experiment}&run=${control}`);
  await page.getByText("Cases & evidence", { exact: true }).click();

  const comparison = page.getByRole("region", {
    name: "Environment Condition F0 graph comparison",
  });
  const expected = comparison.getByRole("region", { name: "Expected graph" });
  const predicted = comparison.getByRole("region", { name: "Predicted graph", includeHidden: true });
  const canvas = expected.getByRole("region", { name: "Relationship graph" });
  const options = comparison.getByText("Graph options", { exact: true });
  await options.click();
  const isolated = comparison.getByRole("checkbox", { name: /Show isolated entities/ });
  const graphNodes = canvas.locator(".react-flow__node");
  await expect(graphNodes).toHaveCount(2);
  await expect(isolated).not.toBeChecked();
  await comparison.getByText(/Expected Matter roster/).click();
  const roster = comparison.getByRole("list", { name: "Expected entities" });
  await expect(roster).toContainText("Dakota Example");
  const rosterBox = (await roster.boundingBox())!;
  const graphBox = (await expected.boundingBox())!;
  expect(rosterBox.y + rosterBox.height).toBeLessThanOrEqual(graphBox.y);

  await isolated.check();
  await expect(graphNodes).toHaveCount(3);
  await expect(predicted.locator(".react-flow__node")).toHaveCount(2);
  await isolated.uncheck();
  await expect(graphNodes).toHaveCount(2);
  await options.click();

  const compositionWidth = () => comparison.evaluate((el) => el.getBoundingClientRect().width);
  const availableWidth = () => comparison.evaluate((el) => el.parentElement!.clientWidth);
  expect(await compositionWidth()).toBeGreaterThan(900);
  expect(await compositionWidth()).toBeCloseTo(await availableWidth(), 0);
  expect((await expected.boundingBox())?.width).toBeCloseTo((await predicted.boundingBox())!.width, 0);

  const zoom = () => canvas.locator(".react-flow__viewport").evaluate((el) =>
    new DOMMatrixReadOnly(getComputedStyle(el).transform).a,
  );
  await canvas.getByRole("button", { name: "Fit graph" }).click();
  const fittedZoom = await zoom();
  await canvas.getByRole("button", { name: "Zoom out" }).click();
  await expect.poll(zoom).toBeLessThan(fittedZoom);
  const inspectedZoom = await zoom();

  const edge = canvas.getByRole("button", { name: /Morgan Example.*trustee of.*North Example Trust/i });
  await edge.press("Enter");
  const evidence = comparison.getByRole("region", { name: "Selected relationship evidence", exact: true });
  await expect(evidence).toContainText("Morgan Example");
  const list = comparison.getByRole("region", { name: "Relationship list" });
  const selected = list.getByRole("button", { name: /Morgan Example.*trustee of/ });
  await expect(selected).toHaveAttribute("aria-pressed", "true");
  const label = selected.getByText("Morgan Example", { exact: true });
  const labelColor = await label.evaluate((element) => getComputedStyle(element).color);
  await selected.hover();
  await expect(label).toHaveCSS("color", labelColor);
  await list.getByRole("button", { name: /Locate Morgan Example/ }).click();
  await expect(edge).toBeFocused();

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(comparison.getByRole("button", { name: "Predicted", exact: true })).toBeVisible();
  await expect(predicted).toBeHidden();
  expect((await expected.boundingBox())?.width).toBeCloseTo(await compositionWidth(), 0);
  await expect.poll(zoom).toBeCloseTo(inspectedZoom, 3);
  await comparison.getByRole("button", { name: /^Relationships/ }).click();
  await expect(evidence).toContainText("Morgan Example");
  await comparison.getByRole("button", { name: "Graphs", exact: true }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth))
    .toBeLessThanOrEqual(391);

  await page.setViewportSize({ width: 1560, height: 960 });
  await expect(predicted).toBeVisible();
  await expect.poll(zoom).toBeCloseTo(inspectedZoom, 3);
  await canvas.getByRole("button", { name: "Fit graph" }).click();
  await expect.poll(zoom).toBeCloseTo(fittedZoom, 3);
});

test("compatible imports compare the full roster and changed order withholds deltas", async ({
  page,
  request,
}) => {
  const compared = await request.get(
    `${workspace}/comparison?left=${control}&right=${treatment}`,
  );
  expect(compared.ok()).toBeTruthy();
  const compatible = await compared.json();
  expect(compatible.comparable_scope).toBe(true);
  expect(
    compatible.benchmark.conditions.map(
      (row: { condition: string }) => row.condition,
    ),
  ).toEqual(["F0", "F1", "G0"]);
  expect(compatible.benchmark.conditions[1]).toMatchObject({
    left_outcome: "validation_failure",
    right_outcome: "not_attempted",
    fn: 0,
  });

  await page.goto(`/#workspace=${experiment}&run=${control}`);
  const comparator = page.getByRole("combobox", {
    name: /Compare with (?:verified )?Run/,
  });
  await comparator.selectOption(treatment);
  await expect(
    page.getByRole("heading", { name: /Condition-aligned comparison/ }),
  ).toBeVisible();
  await expect(
    page.getByText(
      /validation failure.*not attempted|not attempted.*validation failure/i,
    ),
  ).toBeVisible();
  await comparator.selectOption(reordered);
  await expect(
    page.getByText(/order of the planned Conditions differs/i),
  ).toBeVisible();
  await expect(page.getByText(/deltas withheld/i)).toBeVisible();
});

test("unified evaluation shows both F1 scores and compares completed evidence assessments", async ({ page }, testInfo) => {
  const graph = (inputs: number) => ({
    inputs, valid_graphs: inputs, without_graph: 0, exact_graphs: 0,
    precision: 105 / 115, recall: 105 / 113, f1: 210 / 228, counts: { tp: 105, fp: 10, fn: 8 }, outcomes: {},
  });
  const combinedGraph = {
    ...graph(35),
    counts: { tp: 110, fp: 11, fn: 9 }, precision: 110 / 121, recall: 110 / 119, f1: 220 / 240,
  };
  const quality: EvidenceQuality = {
    version: "deterministic_evidence_quality_v1", state: "complete",
    scope_sha256: "fixture", scoring_sha256: "fixture", qualified_reference_sha256: "fixture",
    observation_origin: "live",
    planned_inputs: 35, observed_inputs: 35, qualified_inputs: 34, observed_qualified_inputs: 34,
    expected_relationships: 113, observed_proof_targets: 71, observed_joint_targets: 30,
    combined_graph: combinedGraph, qualified_graph: graph(34),
    complete_proof: { complete: 11, targets: 71, rate: 11 / 71 },
    joint_only_complete_proof: { complete: 1, targets: 30, rate: 1 / 30 },
    joint_only_coverage: { targets: 30, mean: 0.4 },
  };
  const summary: BenchmarkV4Summary = {
    scope_sha256: quality.scope_sha256, scoring_sha256: quality.scoring_sha256,
    observation_origin: quality.observation_origin, state: quality.state,
    combined: quality.combined_graph, qualified: quality.qualified_graph,
    consensus: graph(1), by_matter: {},
    consensus_evidence: { adjudicated_relationships: 6, reference_citations: 8, matched_citations: 4, assessed: true },
  };
  let activity: "idle" | "running" | "delayed" | "advanced" = "idle";
  await page.route("**/api/research/v2/status", route => route.fulfill({ json: {
    active_run_id: activity === "idle" ? null : treatment, task_budget: null, accounting_reason: null,
  } }));
  // The browser server retains the v3 fixture. Add a v4 reporting payload
  // to its real reads so this test can exercise viewport and keyboard behavior.
  await page.route(`**${workspace}/runs/*`, async (route) => {
    const response = await route.fetch();
    if (!response.ok() || ![control, treatment].some((id) => new URL(route.request().url()).pathname.endsWith(id))) {
      await route.fulfill({ response });
      return;
    }
    const runId = new URL(route.request().url()).pathname.split("/").at(-1);
    const reference_cost = { total: runId === control ? 0.0157 : 0.0369, currency: "USD",
      source_url: "https://example.test/pricing", retrieved_at: "2026-11-27" };
    const agent_design = {
      id: runId === control ? "extractor-v1" : "extractor-v2",
      name: runId === control ? "Extractor v1" : "Extractor v2",
      description: "Benchmark fixture design",
      version: 1,
      reuse_extraction_from: null,
    };
    let detail = { ...await response.json(), benchmark_v4: summary, quality, reference_cost, agent_design };
    if (runId === treatment && activity !== "idle") {
      if (activity === "delayed") {
        await route.fulfill({ status: 409, json: { detail: "Run artifacts changed during inspection" } });
        return;
      }
      detail = {
        ...detail, lifecycle: "running", benchmark_v4: { ...summary, state: "provisional" },
        artifact_digest: activity,
        execution_progress: {
          planned: 35, scored: activity === "advanced" ? 18 : 16,
          pending: activity === "advanced" ? 16 : 18, failed: 1, uncertain: 0, unavailable: 0,
        },
      };
    }
    await route.fulfill({ response, json: detail });
  });
  await page.route(`**${workspace}/comparison?*`, async (route) => {
    const response = await route.fetch();
    const comparison: BenchmarkV4Comparison = {
      left: summary, right: summary, left_proofs: null, right_proofs: null,
      left_usage: null, right_usage: null, shared_extraction_run_id: null,
      left_quality: quality, right_quality: quality,
      quality_delta: { combined_graph: 0, qualified_graph: 0, complete_proof: 0, joint_only_coverage: 0 },
    };
    await route.fulfill({ response, json: { ...await response.json(), benchmark_v4: comparison } });
  });

  const exactAdjustment = {
    f1: 0.7979152656355077, incomplete_recovered_proofs: 56,
    weight_numerator: 71, weight_denominator: 113, proofs_completed_by_equivalence: 0,
    penalty_units: 35.1858407079646,
  };
  const comparedEdge: SemanticComparison["transitions"][number]["edge"] = ["Morgan Example", "trustee_of", "North Example Trust"];
  const assessment: SemanticEvidenceReport = {
    methodology: "Ground-Truth-Aligned Evidence Evaluation", state: "complete", run_id: control, plan_sha256: "fixture", graph_f1: graph(34),
    evidence_adjusted_f1: {
      ...exactAdjustment, f1: 0.7998247328861775, incomplete_recovered_proofs: 55,
      proofs_completed_by_equivalence: 1, penalty_units: 34.557522123893804,
    },
    proof_population: { true_positives_without_formal_targets: 38, unrecovered_formal_targets: 4 },
    scope_note: "Approved members define the comparison. Preserve stated dates, timing and authority.",
    evaluator: { version: "pcg-semantic-evidence-equivalence", prompt_sha256: "prompt", model: "deepseek-v4-pro",
      observation_origin: "offline_fixture",
      settings: { model: "deepseek-v4-pro", temperature: 0, timeout_seconds: 90, max_retries: 0, thinking: "disabled" } },
    target_summary: { formal_targets: 71, pair_verdicts: { Equivalent: 1, "Partially Equivalent": 1 },
      semantic_outcomes: { judged: 1, invalid_judgment: 1, deterministic_delivery_failure: 4, no_eligible_comparison: 65 },
      candidate_pairs: 3,
      evidence_support: { count: 21, targets: 71, rate: 21 / 71 },
      proof_completion: { count: 12, targets: 71, rate: 12 / 71 },
      multi_source_evidence_coverage: { targets: 30, matched_target_equivalents: 13, mean: 13 / 30 },
      exact_matched_members: 25, unmatched_required_members: 100, targets_with_added_matches: 1, additional_matched_members: 1, newly_completed_proofs: 1 },
    operations: { planned_attempts: 2, reserved_attempts: 2, reused_judgments: 0,
      known_estimated_peak_usd: 0.013, reserved_attempts_without_usage: 0, mean_latency_seconds: 2.5 },
    targets: [],
  };
  let evaluationReads = 0;
  let failEvaluationRefresh = false;
  let selectedState: SemanticEvidenceReport["state"] = "exact_only";
  let matchingJudge = true;
  let useSealedComparison = false;
  function selectedReport(): SemanticEvidenceReport {
    if (selectedState === "complete") return {
      ...assessment,
      target_summary: { ...assessment.target_summary, candidate_pairs: 2,
        semantic_outcomes: { judged: 1, deterministic_delivery_failure: 4, no_eligible_comparison: 66 },
      },
    };
    const exact = selectedState === "exact_only";
    return {
      ...assessment, state: selectedState, plan_sha256: exact ? null : assessment.plan_sha256,
      evidence_adjusted_f1: exactAdjustment,
      operations: exact ? null : assessment.operations,
      target_summary: {
        ...assessment.target_summary,
        evidence_support: { count: 16, targets: 71, rate: 16 / 71 },
        proof_completion: { count: 11, targets: 71, rate: 11 / 71 },
        multi_source_evidence_coverage: { targets: 30, matched_target_equivalents: 12, mean: 0.4 },
      },
    };
  }

  const treatmentReport: SemanticEvidenceReport = {
    ...selectedReport(),
    run_id: treatment,
    evidence_adjusted_f1: { ...exactAdjustment, f1: 0.8125 },
  };
  let releaseTreatmentReport!: () => void;
  const treatmentReportGate = new Promise<void>(resolve => { releaseTreatmentReport = resolve; });
  await page.route(`**/semantic-evidence/runs/${treatment}`, async route => {
    await treatmentReportGate;
    await route.fulfill({ json: treatmentReport });
  });
  await page.route("**/semantic-evidence/runs/*/summary", route => {
    const runId = new URL(route.request().url()).pathname.split("/").at(-2);
    if (runId === control) {
      evaluationReads += 1;
      if (failEvaluationRefresh) return route.fulfill({ status: 409, json: { detail: "Evaluation artifacts changed" } });
    }
    const { graph_f1, plan_sha256, state, target_summary, operations, evidence_adjusted_f1, proof_population } =
      runId === control ? selectedReport() : treatmentReport;
    return route.fulfill({ json: {
      run_id: runId, graph_f1, plan_sha256, state, target_summary, operations, evidence_adjusted_f1, proof_population,
    } });
  });
  await page.route("**/semantic-evidence/comparison?*", (route) => {
    const comparable = matchingJudge && selectedState === "complete";
    const bounds = (lower: number, upper = lower) => ({ lower, upper, determinate: lower === upper });
    const semantic: SemanticComparison = {
      methodology: assessment.methodology, scope_note: assessment.scope_note, comparable,
      evaluator: matchingJudge ? assessment.evaluator : null, formal_targets: 71, paired_valid_targets: 1,
      left: { ...assessment, run_id: treatment, evidence_adjusted_f1: exactAdjustment, target_summary: {
        ...assessment.target_summary, evidence_support: { count: 20, targets: 71, rate: 20 / 71 },
        proof_completion: { count: 11, targets: 71, rate: 11 / 71 }, newly_completed_proofs: 0,
      } }, right: selectedReport(),
      transitions: comparable ? [{ id: "first", condition: "F0", edge: comparedEdge,
        left: { status: "judged", exact_outcome: "incomplete", complete: false, reused: false },
        right: { status: "judged", exact_outcome: "incomplete", complete: true, reused: false },
        changed_members: [{ member_id: "M2", source_id: "deed", quotation: "The appointment took effect on 1 June.",
          left: "unmatched", right: "semantic" }],
      }] : [],
    };
    if (useSealedComparison) semantic.sealed_projection = {
      left_state: "complete_with_failures", right_state: "complete_with_failures", paired_report_sha256: "a".repeat(64),
      left_bounds: { evidence_adjusted_f1: bounds(0.80), evidence_support: bounds(0.60),
        proof_completion: bounds(0.45), multi_source_coverage: bounds(0.4) },
      right_bounds: { evidence_adjusted_f1: bounds(0.81, 0.82), evidence_support: bounds(0.61),
        proof_completion: bounds(0.46, 0.47), multi_source_coverage: bounds(0.42) },
      paired_bounds: { evidence_adjusted_f1: bounds(0.01, 0.02), evidence_support: bounds(0.01),
        proof_completion: bounds(0.01, 0.02), multi_source_coverage: bounds(0.02) },
    };
    return route.fulfill({ json: semantic });
  });

  await page.goto(`/#workspace=${experiment}&run=${control}`);
  const evaluation = page.getByRole("region", { name: "PCG Evaluation", exact: true });
  await page.getByText("Run history and selection", { exact: true }).click();
  const history = page.getByRole("region", { name: "Run history and performance" });
  await expect(history).toHaveCSS("border-radius", "16px");
  const scope = evaluation.getByRole("radiogroup", { name: "Graph scope" });
  const combined = scope.getByRole("radio", { name: "Combined" });
  const qualified = scope.getByRole("radio", { name: "Qualified" });
  await expect(page.getByRole("radiogroup", { name: "Graph scope" })).toHaveCount(1);
  await expect(combined).toBeChecked();
  await expect(evaluation.getByText("Combined Graph F1", { exact: true })).toBeVisible();
  await expect(evaluation.getByText("91.67%", { exact: true })).toBeVisible();
  await expect(history.getByRole("figure", { name: "Combined Graph F1" })).toBeVisible();
  await combined.press("ArrowRight");
  await expect(qualified).toBeChecked();
  const graphPoint = page.getByRole("tabpanel", { name: "By Run" }).getByRole("button", {
    name: /^Run 1 · Extractor v1, Qualified Graph F1/, pressed: true,
  });
  await graphPoint.focus();
  await expect(graphPoint).toBeFocused();
  await page.getByRole("tab", { name: "By Run" }).press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Vs Cost" })).toBeFocused();
  await expect(qualified).toBeChecked();
  const graphPlot = history.getByRole("figure", { name: "Qualified Graph F1" });
  const adjustedPlot = history.getByRole("figure", { name: "Evidence-Adjusted F1" });
  await expect(graphPlot.getByRole("button", { pressed: true })).toBeVisible();
  await expect(adjustedPlot.getByRole("button", { name: /79\.79%.*Exact-only/, pressed: true })).toBeVisible();
  await history.getByText("Exact run scores", { exact: true }).click();
  await expect(history.getByRole("table", { name: "Run scores and cost estimates" })).toBeVisible();
  await expect(history).not.toContainText(control);
  await expect(history).not.toContainText("fixture:fixture:live");
  const [graphBox, adjustedBox] = await Promise.all([graphPlot.boundingBox(), adjustedPlot.boundingBox()]);
  if (!graphBox || !adjustedBox) throw new Error("Expected both performance plots");
  if (testInfo.project.name === "research-desktop") expect(adjustedBox.y).toBe(graphBox.y);
  if (testInfo.project.name === "research-narrow") expect(adjustedBox.y).toBeGreaterThan(graphBox.y);
  await expect(page).toHaveURL(new RegExp(control + "$"));
  const historyTabs = history.getByRole("tablist", { name: "Performance metrics" });
  const supportTab = historyTabs.getByRole("tab", { name: "Evidence Support" });
  await supportTab.click();
  const supportPlot = history.getByRole("figure", { name: "Evidence Support" });
  await expect(supportPlot.getByRole("button", { name: /22\.54%.*16 of 71/, pressed: true })).toBeVisible();
  await expect(supportPlot.getByText("Exact-only evaluation")).toBeVisible();
  await expect(history.getByRole("tab", { name: "Vs Cost" })).toHaveAttribute("aria-selected", "true");
  await supportTab.press("ArrowRight");
  const proofTab = historyTabs.getByRole("tab", { name: "Proof Completion" });
  await expect(proofTab).toBeFocused();
  await expect(history.getByRole("figure", { name: "Proof Completion" })
    .getByRole("button", { name: /15\.49%.*11 of 71/, pressed: true })).toBeVisible();
  await proofTab.press("ArrowRight");
  await expect(history.getByRole("figure", { name: "Multi-Source Evidence Coverage" })
    .getByRole("button", { name: /40\.00%.*12 of 30 target-equivalents/, pressed: true })).toBeVisible();
  await historyTabs.getByRole("tab", { name: "F1 scores" }).click();
  await expect(qualified).toBeChecked();
  await expect(graphPlot.getByRole("button", { pressed: true })).toBeVisible();

  await expect(evaluation.getByRole("heading", { name: "PCG Evaluation" })).toBeVisible();
  await expect(evaluation.getByText("Run 1", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Verified results", exact: true })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Selected Run evaluation" }).getByRole("group", { name: "Performance metrics" })).toHaveCount(0);
  expect((await evaluation.boundingBox())!.y).toBeLessThan((await history.boundingBox())!.y);
  await expect(evaluation.getByText("Exact-only baseline · evidence equivalence pending", { exact: true })).toBeVisible();
  await expect(evaluation.getByText("Evidence diagnostics", { exact: true })).toHaveCount(0);
  const performance = evaluation.getByRole("group", { name: "Performance metrics" });
  const evidence = evaluation.locator("dl[aria-label='Supporting evidence metrics']");
  const performanceLabels = performance.getByRole("term").filter({ hasText: /^(Qualified Graph F1|Evidence-Adjusted F1)$/ });
  await expect(performanceLabels).toHaveText(["Qualified Graph F1", "Evidence-Adjusted F1"]);
  await expect(evidence.locator("dt")).toHaveText(["Evidence Support", "Proof Completion", "Multi-Source Evidence Coverage"]);
  await expect(performance.getByText("92.11%", { exact: true })).toBeVisible();
  await expect(performance.getByText("79.79%", { exact: true })).toBeVisible();
  await expect(performance.getByText("56 incomplete recovered proofs · Exact-only")).toBeVisible();
  await expect(evidence.getByText("22.54%", { exact: true })).toBeVisible();
  await expect(evidence.getByText("15.49%", { exact: true })).toBeVisible();
  await expect(evidence.getByText("40.00%", { exact: true })).toBeVisible();
  const graphToggle = performance.getByText("Relationship confusion matrix", { exact: true });
  const adjustedToggle = performance.getByText("Evidence-aware confusion matrix", { exact: true });
  const graphMatrix = performance.getByRole("table", { name: "Relationship confusion matrix · 34 qualified Conditions", exact: true });
  const matrix = performance.getByRole("table", { name: "Evidence-aware confusion matrix · 34 qualified Conditions", exact: true });
  await expect(graphMatrix).toBeHidden();
  await expect(matrix).toBeHidden();
  await graphToggle.press("Enter");
  await expect(graphMatrix.getByRole("cell", { name: /105 TP/ })).toBeVisible();
  await expect(graphMatrix.getByText("Incomplete formal proof")).toBeHidden();
  await expect(matrix).toBeHidden();
  await adjustedToggle.click();
  await expect(matrix).toBeVisible();
  await expect(graphMatrix).toBeVisible();
  await graphToggle.press("Space");
  await expect(graphMatrix).toBeHidden();
  await expect(matrix).toBeVisible();
  const truePositives = matrix.getByRole("cell", { name: /105 TP/ });
  const penalty = evaluation.getByRole("region", { name: "Evidence-Adjusted F1 calculation" });
  await expect(truePositives.getByRole("term")).toHaveText([
    "Complete approved proof", "Incomplete formal proof", "No formal proof target",
  ]);
  await expect(truePositives.getByRole("definition")).toHaveText(["11", "56", "38"]);
  const countRows = await truePositives.getByRole("definition").evaluateAll((items) =>
    items.map((item) => item.getBoundingClientRect().top));
  expect(new Set(countRows).size).toBe(3);
  await expect(matrix.getByRole("cell", { name: /10 FP/ })).toBeVisible();
  await expect(matrix.getByRole("cell", { name: /8 FN/ })).toBeVisible();
  const formula = penalty.getByText("Formula and counting rules", { exact: true });
  await expect(penalty.getByText("35.19 units")).toBeVisible();
  await expect(penalty.getByText("2TP / (2TP + FP + FN + αU)")).toBeHidden();
  await formula.press("Enter");
  await expect(penalty.getByText("α = 71/113 ≈ 0.6283")).toBeVisible();
  await expect(penalty.getByText("4 of 71 formal targets were unrecovered and count as false negatives.")).toBeVisible();
  await formula.press("Enter");
  await expect(penalty.getByText("2TP / (2TP + FP + FN + αU)")).toBeHidden();

  const controls = page.getByRole("region", { name: "Run controls" });
  const selection = controls.getByRole("combobox", { name: "Selected Run" });
  await expect(selection).toContainText("Run 1 · Extractor v1");
  await expect(controls.getByRole("button", { name: "Next run", exact: true })).toHaveCount(0);
  const record = controls.getByText("Run record", { exact: true });
  await record.press("Enter");
  await expect(controls.getByText("Accounting and verified provenance")).toBeVisible();
  await expect(controls.getByText("Agent Design · Extractor v1", { exact: true })).toBeVisible();
  await expect(controls.getByText("Extractor v1", { exact: true })).toHaveCount(0);
  await record.press("Enter");
  await selection.press("Enter");
  const picker = page.getByRole("listbox", { name: "Selected Run" });
  await expect(picker).toBeVisible();
  const run1Option = picker.getByRole("option", { name: "Run 1 · Extractor v1" });
  const run2Option = picker.getByRole("option", { name: "Run 2 · Extractor v2" });
  await expect(run1Option).toHaveAttribute("aria-selected", "true");
  await expect(run1Option).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(run2Option).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(picker).toBeHidden();
  await expect(selection).toBeFocused();
  await expect(selection).toContainText("Run 1 · Extractor v1");

  const cases = page.getByText("Cases & evidence", { exact: true });
  const samples = page.getByRole("complementary", { name: "Samples" });
  await expect(samples).toBeHidden();
  await cases.press("Enter");
  const comparisonView = page.getByRole("group", { name: "Comparison view" });
  const graphs = comparisonView.getByRole("button", { name: "Graphs", exact: true });
  const relationships = comparisonView.getByRole("button", { name: /^Relationships/ });
  await expect(graphs).toHaveAttribute("aria-pressed", "true");
  const expected = page.getByRole("region", { name: "Expected graph" });
  const browse = page.getByRole("button", { name: "Browse samples" });
  const wide = testInfo.project.name === "research-desktop";
  await expect(expected).toBeVisible();
  if (wide) {
    await expect(samples).toBeVisible();
    await expect(browse).toBeHidden();
    const predicted = page.getByRole("region", { name: "Predicted graph" });
    await expect(predicted).toBeVisible();
    const [sidebar, expectedGraph, predictedGraph] = await Promise.all(
      [samples, expected, predicted].map(region => region.boundingBox()),
    );
    expect(sidebar!.x + sidebar!.width).toBeLessThan(expectedGraph!.x);
    expect(expectedGraph!.y).toBe(predictedGraph!.y);
    expect(expectedGraph!.width).toBeCloseTo(predictedGraph!.width, 0);
  } else {
    await expect(samples).toBeHidden();
    await browse.click();
  }

  const search = samples.getByRole("searchbox", { name: "Find a family or condition" });
  const natural = samples.getByRole("button", { name: /^F0/ });
  const matched = samples.getByRole("button", { name: /^F1/ });
  await expect(page.getByText("Natural condition", { exact: true })).toHaveCount(0);
  await expect(matched).not.toContainText("Matched condition");
  await expect(page.getByText("Read the register alongside the terms that define the office.")).toBeVisible();
  await expect(natural).toContainText("Graph F1 1.000");
  await expect(natural).toContainText("Proof Completion 0/1");
  await expect(natural.getByText("1.000", { exact: true })).toHaveCSS("color", "rgb(29, 101, 70)");
  await expect(natural.getByText("0/1", { exact: true })).toHaveAttribute("data-score-tone", "imperfect");
  await expect(natural.getByText("0/1", { exact: true })).toHaveCSS("--sample-score-position", "0%");
  await expect(matched).not.toContainText("Graph F1");
  await expect(samples.getByRole("button", { name: /^G0/ })).not.toContainText("Proof Completion");
  await search.fill("does not exist");
  await expect(samples.getByText("No samples match your search.")).toBeVisible();
  await search.fill("F1");
  await expect(natural).toHaveCount(0);
  await matched.press("Enter");
  await expect(graphs).toHaveAttribute("aria-pressed", "true");
  await expect(expected).toBeVisible();
  await expect(page.getByRole("heading", { name: "Family F · F1" })).toBeVisible();
  await expect(page.getByText("Matched condition", { exact: true })).toHaveCount(0);
  await relationships.press("Enter");
  await expect(relationships).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Family F · F1" })).toBeVisible();
  if (!wide) await browse.click();
  await expect(search).toHaveValue("F1");
  await expect(matched).toHaveAttribute("aria-pressed", "true");
  await expect(matched).not.toContainText("Graph F1");
  await search.fill("F0");
  await samples.getByRole("button", { name: /^F0/ }).click();
  const filters = page.getByRole("group", { name: "Filter relationships" });
  await filters.getByRole("button", { name: /^Correct/ }).click();
  await expect(page.getByRole("region", { name: "Selected relationship evidence" })).toContainText("Morgan Example");
  await cases.press("Enter");

  const comparator = page.getByRole("combobox", { name: "Compare with verified Run" });
  await comparator.selectOption(treatment);
  const table = page.getByRole("table", { name: "PCG Evaluation comparison" });
  await expect(table.getByRole("row", { name: /Evidence Support/ })).toContainText("22.54%");
  await expect(table.getByRole("columnheader", { name: /Selected Run.*Exact-only baseline/ })).toBeVisible();
  const graphRow = table.getByRole("row", { name: /^Qualified Graph F1/ });
  const adjustedRow = table.getByRole("row", { name: /^Evidence-Adjusted F1/ });
  await expect(graphRow.getByRole("cell").last()).toHaveText("0.00 pp");
  await expect(adjustedRow.getByRole("cell").last()).toHaveText("Unavailable");
  await qualified.press("ArrowLeft");
  await expect(combined).toBeChecked();
  await expect(table.getByRole("row", { name: /^Combined Graph F1/ })).toBeVisible();
  await expect(table.getByRole("row", { name: /^Combined Graph F1/ }).getByRole("cell").first()).toContainText("91.67%");
  await expect(matrix).toBeVisible();
  await combined.press("ArrowRight");
  await expect(graphRow).toBeVisible();

  const actions = evaluation.getByRole("button", { name: "Evaluation actions" });
  const refreshEvaluation = page.getByRole("menuitem", { name: "Refresh evaluation" });
  await expect(refreshEvaluation).toBeHidden();
  await actions.press("Enter");
  await expect(refreshEvaluation).toBeFocused();
  await refreshEvaluation.press("Escape");
  await expect(actions).toBeFocused();
  failEvaluationRefresh = true;
  await actions.click();
  await refreshEvaluation.click();
  await expect(evaluation.getByRole("status")).toHaveText("Refresh delayed. Showing the last verified evaluation.");
  await expect(matrix).toBeVisible();
  await expect(performance.getByText("79.79%", { exact: true })).toBeVisible();
  await expect(evidence.getByText("15.49%", { exact: true })).toBeVisible();

  failEvaluationRefresh = false;
  selectedState = "pending";
  await actions.click();
  await refreshEvaluation.click();
  await expect(evaluation.getByText("Canonical semantic evaluation pending", { exact: true })).toBeVisible();
  await expect(performance.getByText("56 incomplete recovered proofs · Canonical evaluation pending")).toBeVisible();
  await expect(performance.getByText("79.79%", { exact: true })).toBeVisible();
  await expect(truePositives.getByRole("definition")).toHaveText(["11", "56", "38"]);
  await expect(penalty.getByText("35.19 units")).toBeVisible();
  await expect(evidence.getByText("15.49%", { exact: true })).toBeVisible();
  await expect(evidence.getByText("16.90%", { exact: true })).toHaveCount(0);

  selectedState = "complete";
  await actions.click();
  await refreshEvaluation.click();
  await expect(evaluation.getByRole("status")).toHaveCount(0);
  await expect(refreshEvaluation).toHaveCount(0);
  await expect(performance.getByText("92.11%", { exact: true })).toBeVisible();
  await expect(performance.getByText("79.98%", { exact: true })).toBeVisible();
  await expect(truePositives.getByRole("definition")).toHaveText(["12", "55", "38"]);
  await expect(matrix.getByRole("cell", { name: /10 FP/ })).toBeVisible();
  await expect(matrix.getByRole("cell", { name: /8 FN/ })).toBeVisible();
  await expect(penalty.getByText("34.56 units")).toBeVisible();
  await expect(penalty.getByText("55 incomplete proofs × 0.6283")).toBeVisible();
  await formula.press("Enter");
  await expect(penalty.getByText("1 proof completed through equivalence.")).toBeVisible();
  await expect(evidence.getByText("29.58%", { exact: true })).toBeVisible();
  await expect(evidence.getByText("16.90%", { exact: true })).toBeVisible();
  await expect(evidence.getByText("43.33%", { exact: true })).toBeVisible();
  expect(evaluationReads).toBe(4);
  if (testInfo.project.name === "research-desktop") {
    const tops = await performanceLabels.evaluateAll((items) => items.map((item) => item.getBoundingClientRect().top));
    expect(new Set(tops).size).toBe(1);
  }

  await page.getByRole("button", { name: "Refresh comparison" }).click();
  const supportRow = table.getByRole("row", { name: /Evidence Support/ });
  await expect(graphRow.getByRole("cell").last()).toHaveText("0.00 pp");
  await expect(adjustedRow.getByRole("cell").last()).toHaveText("+0.19 pp");
  await expect(supportRow.getByRole("cell").nth(0)).toContainText("28.17%");
  await expect(supportRow.getByRole("cell").nth(1)).toContainText("29.58%");
  await expect(supportRow.getByRole("cell").nth(2)).toContainText("+1.41 pp");
  await page.getByText("Evidence comparison diagnostics").press("Enter");
  await page.getByText("F0 · Morgan Example · trustee of · North Example Trust", { exact: true }).press("Enter");
  await expect(page.getByText("M2 · unmatched → semantic")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);

  selectedState = "complete_with_failures";
  await page.getByRole("button", { name: "Refresh comparison" }).click();
  await expect(page.getByText(/Published evidence scores are descriptive/)).toBeVisible();
  await expect(supportRow.getByRole("cell").nth(2)).toHaveText("Unavailable");
  await expect(graphRow.getByRole("cell").last()).toHaveText("0.00 pp");
  selectedState = "complete";
  matchingJudge = false;
  await page.getByRole("button", { name: "Refresh comparison" }).click();
  await expect(page.getByText(/These Runs have different evidence-judge commitments/)).toBeVisible();
  await expect(supportRow.getByRole("cell").nth(2)).toHaveText("Unavailable");
  await expect(graphRow.getByRole("cell").last()).toHaveText("0.00 pp");
  useSealedComparison = true;
  await page.getByRole("button", { name: "Refresh comparison" }).click();
  await expect(page.getByText(/verified sealed canonical scores/)).toBeVisible();
  const sealedProof = table.getByRole("row", { name: /^Proof Completion/ }).getByRole("cell");
  await expect(sealedProof.nth(0)).toContainText("45.00%");
  await expect(sealedProof.nth(1)).toContainText("46.00%–47.00%");
  await expect(sealedProof.nth(0)).toContainText("Sealed canonical evaluation");
  await expect(sealedProof.nth(0)).not.toContainText("11/71");
  await expect(sealedProof.nth(2)).toContainText("+1.00 pp to +2.00 pp");
  useSealedComparison = false;
  matchingJudge = true;

  const firstRunPoint = graphPlot.getByRole("button", { name: /^Run 1 · Extractor v1, Qualified Graph F1/ });
  const secondRunPoint = graphPlot.getByRole("button", { name: /^Run 2 · Extractor v2, Qualified Graph F1/ });
  try {
    await secondRunPoint.click();
    await expect(evaluation.getByText("Run 2", { exact: true })).toBeVisible();
    await expect(performance.getByText("81.25%", { exact: true })).toBeVisible({ timeout: 1500 });
    await expect(evaluation.getByText("Loading evaluation", { exact: true })).toHaveCount(0);
    await expect(adjustedToggle).toHaveAttribute("aria-expanded", "true");
    await expect(matrix).toBeVisible();
    await firstRunPoint.click();
    await expect(evaluation.getByText("Run 1", { exact: true })).toBeVisible();
    await expect(performance.getByText("79.98%", { exact: true })).toBeVisible();
    await expect(matrix).toBeVisible();
    expect(evaluationReads).toBe(4);
  } finally {
    releaseTreatmentReport();
  }

  await page.route("**/api/research/v1/capabilities", route => route.fulfill({ json: {
    api_version: "1", live_enabled: false, live_reason: "", live_task: null,
    inputs: [], models: [], provider: "recorded", fresh_input_id: "fresh",
    maximum_extraction_samples: 3, maximum_resolver_repetitions: 3,
  } }));
  await page.route(`**${workspace}`, async route => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), read_only_import: false } });
  });
  activity = "running";
  await page.reload();
  await expect(history).toHaveCSS("border-radius", "16px");
  const nextRun = controls.getByRole("button", { name: "Next run", exact: true });
  await expect(nextRun).toHaveAttribute("aria-haspopup", "dialog");
  const setup = page.getByRole("dialog", { name: "Next run", exact: true });
  await expect(setup).toBeHidden();
  await nextRun.press("Enter");
  await expect(setup.getByRole("button", { name: "Copy Run 1 configuration" })).toBeVisible();
  await setup.getByRole("button", { name: "Close", exact: true }).click();
  await expect(setup).toBeHidden();
  await expect(nextRun).toBeFocused();
  const progress = controls.getByRole("region", { name: "Run progress" });
  const bar = progress.getByRole("progressbar");
  await expect(progress.getByRole("status")).toContainText("Processing benchmark inputs");
  await expect(progress.getByRole("status")).toContainText("Run 2");
  await expect(bar).toHaveAttribute("aria-valuenow", "17");
  await progress.getByText("Execution details", { exact: true }).click();
  await expect(progress.getByRole("button", { name: "Stop after current attempt" })).toBeEnabled();
  await progress.getByText("Execution details", { exact: true }).click();
  await evaluation.getByText("Evidence-aware confusion matrix", { exact: true }).click();
  await expect(matrix).toBeVisible();
  await history.getByText("Exact run scores", { exact: true }).click();
  const chartTable = history.getByRole("table", { name: "Run scores and cost estimates" });
  await expect(chartTable).toBeVisible();
  const pendingScore = chartTable.getByRole("row", { name: /Run 2/ }).getByText("Loading…", { exact: true });
  await expect(pendingScore).toBeVisible();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(pendingScore.locator("i")).toHaveCSS("animation-name", "none");
  await cases.click();
  await expect(expected).toBeVisible();
  const mounted = await Promise.all([matrix.elementHandle(), chartTable.elementHandle(), expected.elementHandle()]);
  await graphs.focus();
  const graphTop = () => expected.evaluate(node => node.getBoundingClientRect().top + window.scrollY);
  const top = await graphTop();

  activity = "delayed";
  await expect(progress.getByText("Refresh delayed. Showing the last verified update.", { exact: true })).toBeVisible();
  await expect(bar).toHaveAttribute("aria-valuenow", "17");
  expect(await graphTop()).toBeCloseTo(top, 0);
  await expect(graphs).toBeFocused();
  activity = "advanced";
  await expect(bar).toHaveAttribute("aria-valuenow", "19");
  for (const node of mounted) expect(await node?.evaluate(element => element.isConnected)).toBe(true);
  await expect(evaluation).toHaveCount(1);
  await expect(evaluation.getByText("Evidence diagnostics", { exact: true })).toHaveCount(0);
  await expect(matrix).toBeVisible();
  await expect(chartTable).toBeVisible();
  await expect(expected).toBeVisible();
  await expect(graphs).toBeFocused();

  await selection.press("Enter");
  await expect(run1Option).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(run2Option).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(selection).toContainText("Run 2 · Extractor v2");
  await expect(evaluation.getByText("Run 2", { exact: true })).toBeVisible();
  await expect(performance.getByText("Loading…", { exact: true }).first()).toBeVisible();
  await cases.click();
  if (!wide) await browse.click();
  await expect(matched).toContainText("Graph F1 Pending");
  await expect(matched).toContainText("Proof Completion Pending");
  await expect(samples.getByRole("button", { name: /^G0/ })).not.toContainText("Proof Completion");
  await matched.click();
  const sampleContext = page.locator(".sample-context");
  await expect(sampleContext.getByText("Pending", { exact: true })).toHaveCount(2);

  activity = "idle";
  await expect(progress).toBeHidden();
  await expect(sampleContext).not.toContainText("Graph F1");
  await expect(sampleContext.getByText("Pending", { exact: true })).toHaveCount(0);
});

test("read-only progress preserves the open graph and table through a transient Run read failure", async ({ page, request }) => {
  const detail = await (await request.get(workspace)).json();
  const retained = await (await request.get(`${workspace}/runs/${control}`)).json();
  let phase: "initial" | "retry" | "advanced" = "initial";
  let runIds = [control];
  await page.route(`**${workspace}`, route => route.fulfill({ json: { ...detail, run_ids: runIds, read_only_import: false } }));
  await page.route("**/api/research/v2/status", route => route.fulfill({ json: {
    active_run_id: control, task_budget: null, accounting_reason: null,
  } }));
  await page.route(`**${workspace}/runs/${control}`, route => {
    if (phase === "retry") return route.fulfill({ status: 409, json: { detail: "Run artifacts changed during inspection" } });
    const advanced = phase === "advanced";
    return route.fulfill({ json: {
      ...retained, lifecycle: "running", artifact_digest: phase,
      execution_progress: { planned: 5, pending: advanced ? 2 : 3, scored: advanced ? 2 : 1, failed: 1, uncertain: 0, unavailable: 0 },
    } });
  });
  await page.goto(`/#workspace=${experiment}`);
  const progress = page.getByRole("region", { name: "Run progress" });
  const bar = progress.getByRole("progressbar");
  await expect(bar).toHaveAttribute("aria-valuenow", "2");
  await expect(page.getByRole("button", { name: "Stop after current attempt" })).toHaveCount(0);
  await expect(page.getByText("Next run setup", { exact: true })).toHaveCount(0);
  const evaluation = page.getByRole("region", { name: "Selected Run evaluation" });
  const cases = evaluation.getByText("Cases & evidence", { exact: true });
  await cases.click();
  await page.getByRole("button", { name: "Relationship confusion matrix" }).click();
  const graphs = evaluation.locator(".condition-graphs");
  await expect(graphs).toBeVisible();
  const table = page.getByRole("table", { name: "Relationship confusion matrix · All conditions" });
  const handles = await Promise.all([graphs.elementHandle(), table.elementHandle()]);
  await cases.focus();
  const documentTop = () => graphs.evaluate(node => node.getBoundingClientRect().top + window.scrollY);
  const graphTop = await documentTop();
  phase = "retry";
  await expect(progress.getByText("Refresh delayed. Showing the last verified update.", { exact: true })).toBeVisible();
  await expect(bar).toHaveAttribute("aria-valuenow", "2");
  await expect(page.locator(".case-evidence-disclosure")).toHaveAttribute("open", "");
  await expect(cases).toBeFocused();
  expect(await documentTop()).toBeCloseTo(graphTop, 0);

  phase = "advanced";
  await expect(bar).toHaveAttribute("aria-valuenow", "3");
  await expect(cases).toBeFocused();
  for (const handle of handles) expect(await handle?.evaluate(node => node.isConnected)).toBe(true);

  runIds = [control, treatment];
  await expect(page.locator(".workspace-heading")).toContainText("2 Runs");
  await expect(cases).toBeFocused();
  await expect(page.locator(".case-evidence-disclosure")).toHaveAttribute("open", "");
});

test("active unified Run publishes all five scores with an evaluation warning", async ({ page, request }, testInfo) => {
  const detail = await (await request.get(workspace)).json();
  const retained = await (await request.get(`${workspace}/runs/${control}`)).json();
  const graph = { inputs: 35, valid_graphs: 35, without_graph: 0, exact_graphs: 1,
    counts: { tp: 85, fp: 15, fn: 15 }, f1: 0.85, precision: 0.85, recall: 0.85, outcomes: {} };
  const quality = { state: "complete", scope_sha256: "fixture", scoring_sha256: "fixture",
    observation_origin: "live", qualified_inputs: 34, combined_graph: graph, qualified_graph: graph,
    complete_proof: { complete: 14, targets: 71, rate: 14 / 71 }, joint_only_coverage: { targets: 30, mean: 0.09 } };
  let stage: "inputs" | "preparing" | "judging" | "complete" = "inputs";
  await page.route(`**${workspace}`, route => route.fulfill({ json: {
    ...detail, read_only_import: false, run_ids: [control],
  } }));
  await page.route("**/api/research/v2/status", route => route.fulfill({ json: {
    active_run_id: stage === "complete" ? null : control, task_budget: null, accounting_reason: null,
  } }));
  await page.route(`**${workspace}/runs/${control}`, route => route.fulfill({ json: {
    ...retained, lifecycle: stage === "complete" ? "complete" : "running",
    artifact_digest: stage === "judging" ? "preparing" : stage,
    plan: { ...retained.plan, preview: { ...retained.plan.preview, evidence_call_maximum: 71 } },
    benchmark_v4: { ...quality, state: stage === "inputs" ? "provisional" : "complete",
      combined: graph, qualified: graph, consensus: null,
      consensus_evidence: { adjudicated_relationships: 0, reference_citations: 0, matched_citations: 0, assessed: false } },
    quality,
    execution_progress: { planned: 35, pending: stage === "inputs" ? 11 : 0,
      scored: stage === "inputs" ? 24 : 35, failed: 0, uncertain: 0, unavailable: 0 },
  } }));
  await page.route(`**/api/research/v2/semantic-evidence/runs/${control}/summary`, route => route.fulfill({ json: {
    run_id: control, state: stage === "complete" ? "complete_with_failures" : "pending", plan_sha256: "fixture",
    graph_f1: graph,
    proof_population: { true_positives_without_formal_targets: 30, unrecovered_formal_targets: 10 },
    evidence_adjusted_f1: { f1: 0.8, incomplete_recovered_proofs: 9, penalty_units: 5.65,
      weight_numerator: 71, weight_denominator: 113, proofs_completed_by_equivalence: 22 },
    target_summary: {
      formal_targets: 71, semantic_outcomes: stage === "complete" ? { invalid_judgment: 1 } : {},
      pair_verdicts: {}, candidate_pairs: 48,
      exact_matched_members: 16, unmatched_required_members: 40, targets_with_added_matches: 22,
      additional_matched_members: 22, newly_completed_proofs: 22,
      proof_completion: { count: 36, targets: 71, rate: 36 / 71 },
      evidence_support: { count: 55, targets: 71, rate: 55 / 71 },
      multi_source_evidence_coverage: { targets: 30, matched_target_equivalents: 6, mean: 0.2 },
    },
    operations: stage === "preparing" ? null : {
      planned_attempts: 28, reserved_attempts: stage === "complete" ? 28 : 18,
      completed_attempts: stage === "complete" ? 28 : 17, reused_judgments: 20,
      known_estimated_peak_usd: null, reserved_attempts_without_usage: 0, mean_latency_seconds: null,
    },
  } satisfies SemanticRunSummary }));

  await page.goto(`/#workspace=${experiment}&run=${control}`);
  const progress = page.getByRole("region", { name: "Run progress" });
  const evaluation = page.getByRole("region", { name: "PCG Evaluation" });
  await expect(progress.getByRole("status")).toContainText("Processing benchmark inputs");
  await expect(progress.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "24 of 35 inputs processed");
  await expect(evaluation.getByText("Loading…", { exact: true })).toHaveCount(5);
  await expect(evaluation.getByText("85.00%", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("figure", { name: "Combined Graph F1" }).getByRole("status"))
    .toHaveText("Loading Combined Graph F1 scores…");
  await page.getByText("Cases & evidence", { exact: true }).click();
  await expect(page.locator(".sample-context").getByText("Pending", { exact: true })).toHaveCount(2);

  stage = "preparing";
  await expect(progress.getByRole("status")).toContainText("Preparing evidence checks");
  await expect(progress.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
  stage = "judging";
  await expect(progress.getByRole("status")).toContainText("Assessing evidence");
  await expect(progress.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "17 of 28 evidence checks finished");
  await expect(evaluation.getByText("Loading…", { exact: true })).toHaveCount(5);
  const progressBox = await progress.boundingBox();
  const evaluationBox = await evaluation.boundingBox();
  expect(progressBox!.y + progressBox!.height).toBeLessThan(evaluationBox!.y);
  expect(progressBox!.width / evaluationBox!.width).toBeGreaterThan(0.9);
  await progress.scrollIntoViewIfNeeded();
  await testInfo.attach("active-evidence-progress", { body: await page.screenshot(), contentType: "image/png" });

  stage = "complete";
  await expect(progress).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "Selected Run" })).toContainText("Completed with evaluation warnings");
  await expect(evaluation.getByText("Evaluation published with 1 evidence assessment failure", { exact: true })).toBeVisible();
  await expect(evaluation.getByText("36/71 formal targets", { exact: true })).toBeVisible();
  await expect(evaluation.getByText("85.00%", { exact: true })).toBeVisible();
  await expect(evaluation.getByText("Loading…", { exact: true })).toHaveCount(0);
});
