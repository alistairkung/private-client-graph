import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { DraftEditor } from "./DraftEditor";
import * as api from "./api";
import type { Capabilities, RunDetail, RunDraft, Preview } from "../shared/contracts";
vi.mock("./api", () => ({
  saveDraft: vi.fn(),
  getRun: vi.fn(),
  previewDraft: vi.fn(),
  freezeDraft: vi.fn(),
}));
vi.mock("../configuration/PlanSummary", () => ({
  PlanSummary: () => <p>Server preview</p>,
}));
const draft: RunDraft = {
  revision: 3,
  copied_from_run: null,
  configuration: {
    retained_experiment_id: null,
    retained_run_id: null,
    input_ids: ["case_01_fixture", "case_03_fixture"],
    input_mode: "saved",
    execution_mode: "recorded",
    resolver: "generative",
    extraction_samples: 1,
    resolver_repetitions: 1,
    invocation_cap: 1,
    task_call_cap: 0,
    temperature: null,
    timeout_seconds: 90,
    model: "deepseek-flash",
  },
};
const capabilities: Capabilities = {
  api_version: "1",
  inputs: [],
  fresh_input_id: "case_03_fixture",
  maximum_extraction_samples: 5,
  maximum_resolver_repetitions: 3,
  models: ["deepseek-flash"],
  provider: "Recorded",
  live_enabled: false,
  live_reason: "Disabled",
  live_task: null,
};
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.previewDraft).mockResolvedValue({
    proposal: draft.configuration,
  } as Preview);
  vi.mocked(api.saveDraft).mockImplementation(async (_id, command) => ({
    revision: command.expected_revision + 1,
    configuration: command.configuration,
    copied_from_run: null,
  }));
});
it("opening a persisted draft is read-only; changing input mode preserves selected cases and saves the next draft only", async () => {
  render(
    <DraftEditor
      id="experiment"
      draft={draft}
      cases={[]}
      capabilities={capabilities}
      saved={() => {}}
      saving={() => {}}
      frozen={() => {}}
    />,
  );
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Review run" })).toBeEnabled(),
  );
  expect(api.saveDraft).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: /Extract relationships/ }),
  );
  fireEvent.change(screen.getByRole("combobox", { name: "Input mode" }), {
    target: { value: "fresh" },
  });
  await waitFor(() =>
    expect(api.saveDraft).toHaveBeenCalledWith(
      "experiment",
      expect.objectContaining({
        expected_revision: 3,
        configuration: expect.objectContaining({
          input_mode: "fresh",
          input_ids: draft.configuration.input_ids,
        }),
      }),
    ),
  );
  expect(api.freezeDraft).not.toHaveBeenCalled();
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Review run" })).toBeEnabled(),
  );
  fireEvent.click(screen.getByRole("button", { name: "Review run" }));
  expect(screen.getByRole("dialog", { name: "Review next Run" })).toBeVisible();
  expect(api.freezeDraft).not.toHaveBeenCalled();
});

it("dismisses the compact insertion menu with Escape or outside click and preserves expanded resolver fields", async () => {
  render(
    <DraftEditor
      id="experiment"
      draft={{
        ...draft,
        configuration: { ...draft.configuration, resolver: "none" },
      }}
      cases={[]}
      capabilities={capabilities}
      saved={() => {}}
      saving={() => {}}
      frozen={() => {}}
    />,
  );
  const add = screen.getByRole("button", {
    name: "Add alias resolution",
  });
  fireEvent.click(add);
  const insert = screen.getByRole("button", {
    name: "Add generative resolver",
  });
  expect(screen.queryByText("After extraction")).not.toBeInTheDocument();
  fireEvent.keyDown(insert, { key: "Escape" });
  expect(add).toHaveFocus();
  expect(
    screen.queryByRole("button", {
      name: "Add generative resolver",
    }),
  ).not.toBeInTheDocument();
  fireEvent.click(add);
  fireEvent.pointerDown(document.body);
  expect(add).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(add);
  fireEvent.click(
    screen.getByRole("button", {
      name: "Add generative resolver",
    }),
  );
  expect(
    screen.getByRole("region", { name: "Resolve aliases settings" }),
  ).toBeVisible();
  expect(screen.getByRole("combobox", { name: "Model" })).toBeVisible();
  expect(
    screen.getByRole("spinbutton", { name: "Temperature (optional)" }),
  ).toBeVisible();
  expect(
    screen.getByRole("spinbutton", { name: "Provider timeout (seconds)" }),
  ).toBeVisible();
  expect(
    screen.getByRole("spinbutton", { name: "Invocation attempt cap" }),
  ).toBeVisible();
});

it("selecting retained outputs saves exact observed identities as a zero-call control", async () => {
  vi.mocked(api.getRun).mockResolvedValue({
    lifecycle: "complete",
    plan: { preview: { proposal: { input_mode: "fresh", resolver: "none" } } },
    observations: [{ sample_id: "case_01_fixture_fresh_01" }],
  } as Awaited<ReturnType<typeof api.getRun>>);
  render(<DraftEditor id="experiment" draft={draft} cases={[]} capabilities={capabilities}
    runIds={["baseline"]} saved={() => {}} saving={() => {}} frozen={() => {}} />);
  fireEvent.change(screen.getByRole("combobox", { name: "Input origin" }), {
    target: { value: "baseline" },
  });
  await waitFor(() => expect(api.saveDraft).toHaveBeenCalledWith("experiment",
    expect.objectContaining({ configuration: expect.objectContaining({
      retained_run_id: "baseline", retained_experiment_id: "experiment",
      input_ids: ["case_01_fixture_fresh_01"], input_mode: "saved",
      resolver: "none", execution_mode: "replay", invocation_cap: 0,
    }) })));
  expect(api.freezeDraft).not.toHaveBeenCalled();
});

it("rejects an unfinished retained Run without replacing the saved draft", async () => {
  vi.mocked(api.getRun).mockResolvedValue({
    lifecycle: "running",
    plan: { preview: { proposal: { input_mode: "fresh", resolver: "none" } } },
    observations: [{ sample_id: "case_01_fixture_fresh_01" }],
  } as Awaited<ReturnType<typeof api.getRun>>);
  render(<DraftEditor id="experiment" draft={draft} cases={[]} capabilities={capabilities}
    runIds={["unfinished"]} saved={() => {}} saving={() => {}} frozen={() => {}} />);
  fireEvent.change(screen.getByRole("combobox", { name: "Input origin" }), {
    target: { value: "unfinished" },
  });
  await screen.findByText("Select a completed fresh no-resolution Run.");
  expect(api.saveDraft).not.toHaveBeenCalled();
  expect(api.freezeDraft).not.toHaveBeenCalled();
});


it("selects a Benchmark v4 Agent Design and offers only compatible origins for the frozen roster", async () => {
  const v1 = { id: "extractor-v1", version: 1, name: "Extractor v1",
    description: "Original single-pass relationship extraction.", reuse_extraction_from: null };
  const resolver = { id: "extractor-v1-generative-resolver", version: 1,
    name: "Extractor v1 + Generative Resolver", description: "Original extraction followed by entity-name resolution.",
    reuse_extraction_from: v1.id };
  const discovery = { id: "parallel-discovery", version: 1, name: "Parallel Discovery",
    description: "Independent Graph and Evidence Workers with deterministic merging.", reuse_extraction_from: null };
  const live: Capabilities = { ...capabilities, agent_designs: [v1, resolver, discovery], live_enabled: true,
    live_task: { task_id: "task", label: "Test task", used: 35, cap: 70, remaining: 35 } };
  const roster = Array.from({ length: 35 }, (_, index) => `input_${index}`);
  const configuration: RunDraft["configuration"] = {
    ...draft.configuration, benchmark_v4_sha256: "a".repeat(64), input_ids: roster,
    input_mode: "fresh", execution_mode: "live", resolver: "none", invocation_cap: 35, task_call_cap: 70,
  };
  const extractor = (id: string, timeout_seconds: number) => ({
    id, agent_design: id === "incompatible" ? { ...v1, id: "extractor-v2" } : v1,
    benchmark_v4: { state: "complete" }, plan: { task_id: "task", preview: { proposal: { ...configuration, timeout_seconds } } },
  }) as RunDetail;
  render(
    <DraftEditor id="experiment" draft={{
      ...draft, configuration: { ...configuration, agent_design_id: discovery.id, invocation_cap: 70 },
      copied_from_run: "copied",
    }} cases={[]}
      capabilities={live} runIds={["copied", "other", "incompatible"]}
      extractorRuns={[extractor("copied", 120), extractor("other", 180), extractor("incompatible", 90)]}
      saved={() => {}} saving={() => {}} frozen={() => {}} />,
  );
  fireEvent.change(screen.getByRole("combobox", { name: "Agent Design" }), {
    target: { value: resolver.id },
  });
  const origin = screen.getByRole("combobox", { name: "Verified extraction origin" });
  expect(origin).toHaveValue("copied");
  expect(screen.getByText(resolver.description)).toBeVisible();
  expect(origin.querySelector('option[value="incompatible"]')).toBeNull();
  await waitFor(() => expect(api.saveDraft).toHaveBeenCalledWith("experiment",
    expect.objectContaining({ configuration: expect.objectContaining({
      input_ids: roster, input_mode: "saved", agent_design_id: resolver.id,
      retained_experiment_id: "experiment", retained_run_id: "copied",
      execution_mode: "live", invocation_cap: 35, timeout_seconds: 120,
    }) })));
  expect(screen.getByRole("spinbutton", { name: "Provider timeout (seconds)", hidden: true })).toBeDisabled();
  fireEvent.change(origin, { target: { value: "other" } });
  await waitFor(() => expect(api.saveDraft).toHaveBeenLastCalledWith("experiment",
    expect.objectContaining({ configuration: expect.objectContaining({
      retained_run_id: "other", timeout_seconds: 180, input_ids: roster,
    }) })));
  const designSelect = screen.getByRole("combobox", { name: "Agent Design" });
  fireEvent.change(designSelect, { target: { value: discovery.id } });
  expect(designSelect).toHaveAccessibleDescription(discovery.description);
  expect(screen.queryByRole("combobox", { name: "Verified extraction origin" })).not.toBeInTheDocument();
  await waitFor(() => expect(api.saveDraft).toHaveBeenLastCalledWith("experiment",
    expect.objectContaining({ configuration: expect.objectContaining({
      agent_design_id: discovery.id, input_mode: "fresh", retained_run_id: null, timeout_seconds: 90,
    }) })));
});

it.each([
  ["reasoned-reconciliation", "Reasoned Reconciliation", undefined],
  ["hybrid-reconciliation", "Hybrid Reconciliation", undefined],
  ["lexical-dense-hybrid-reconciliation", "Lexical–Dense Hybrid Reconciliation", undefined],
  ["parallel-discovery-reflector", "Parallel Discovery + Reflector", undefined],
  ["parallel-discovery-reflector", "Parallel Discovery + Reflector", 3],
] as const)("starts a %s draft from an eligible Parallel Discovery parent (%s, previous version %s)", async (designId, designName, version) => {
  const baseline = { id: "extractor-v1", version: 1, name: "Hackathon Baseline",
    description: "Original single-pass relationship extraction.", reuse_extraction_from: null };
  const discovery = { id: "parallel-discovery", version: 1, name: "Parallel Discovery",
    description: "Independent discovery followed by deterministic merging.", reuse_extraction_from: null };
  const isReflector = designId === "parallel-discovery-reflector";
  const childDesign = { id: designId, version: isReflector ? 2 : 1, name: designName,
    description: isReflector ? "Reviews relationships in the published graph." : "Reconciles retained Graph and Evidence Worker outputs.",
    reuse_extraction_from: discovery.id };
  const live: Capabilities = { ...capabilities, agent_designs: [baseline, discovery, childDesign], live_enabled: true,
    live_task: { task_id: "task", label: "Test task", used: 70, cap: 200, remaining: 130 } };
  const configuration: RunDraft["configuration"] = {
    ...draft.configuration, benchmark_v4_sha256: "a".repeat(64), agent_design_id: version ? childDesign.id : baseline.id,
    input_ids: Array.from({ length: 35 }, (_, index) => `input_${index}`),
    input_mode: "fresh", execution_mode: "live", invocation_cap: 35,
    ...(version ? { agent_design_version: version, retained_run_id: "first-parent", retained_experiment_id: "experiment",
      input_mode: "saved" as const } : {}),
  };
  const origin = (id: string, layout: { design?: typeof discovery; lifecycle?: string; task?: string } = {}) => ({
    id, lifecycle: layout.lifecycle ?? "complete", agent_design: layout.design ?? discovery,
    benchmark_v4: { state: "complete" }, plan: { task_id: layout.task ?? "task", preview: { proposal: configuration } },
  }) as RunDetail;
  const runs = [origin("parallel"), origin("baseline", { design: baseline }),
    origin("other-task", { task: "other" }), origin("not-complete", { lifecycle: "stopped" })];
  if (version) runs.push(origin("first-parent"));
  const reviewedDesign = { ...childDesign, version: version ?? childDesign.version };
  vi.mocked(api.previewDraft).mockImplementation(async proposal => ({
    proposal,
    agent_design: childDesign,
    extraction_call_maximum: 0,
    resolution_call_maximum: 0,
    ...(isReflector ? { reflection_call_maximum: 30, eligible_reflection_inputs: 30 }
      : { reconciliation_call_maximum: 30, eligible_reconciliation_inputs: 30 }),
    evidence_call_maximum: 71,
    total_call_maximum: 101,
    maximum_cost_usd: 12,
    planned_observations: 35,
  }) as Preview);
  render(<DraftEditor id="experiment" draft={{ ...draft, configuration, agent_design: version ? reviewedDesign : undefined }} cases={[]}
    capabilities={live} extractorRuns={runs} runIds={runs.map(run => run.id)}
    saved={() => {}} saving={() => {}} frozen={() => {}} />);

  if (!version) {
    fireEvent.change(screen.getByRole("combobox", { name: "Agent Design" }), { target: { value: childDesign.id } });
  }

  const picker = screen.getByRole("combobox", { name: "Verified Parallel Discovery origin" });
  if (version) {
    expect(picker).toHaveValue("first-parent");
    fireEvent.change(picker, { target: { value: "parallel" } });
  }
  expect(picker).toHaveValue("parallel");
  expect(picker).toHaveTextContent("Run 1 · Parallel Discovery");
  expect(picker.querySelectorAll("option")).toHaveLength(version ? 2 : 1);
  if (designId === "lexical-dense-hybrid-reconciliation") {
    expect(screen.getByRole("button", { name: "Review run" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Benchmark evaluation" })).toBeDisabled();
    fireEvent.change(screen.getByRole("spinbutton", { name: "Maximum semantic judgment attempts" }),
      { target: { value: "32" } });
  }
  await waitFor(() => expect(api.saveDraft).toHaveBeenCalledWith("experiment",
    expect.objectContaining({ configuration: expect.objectContaining({
      agent_design_id: childDesign.id, input_mode: "saved", retained_run_id: "parallel",
      retained_experiment_id: "experiment", resolver: "none", invocation_cap: 35,
      ...(designId === "lexical-dense-hybrid-reconciliation" ? { evaluation_mode: "semantic", judge_attempt_limit: 32 } : {}),
    }) })));
  await waitFor(() => expect(screen.getByRole("button", { name: "Review run" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "Review run" }));
  expect(screen.getByText(isReflector ? "Reflect on published parent graph → Build graph"
    : "Reconcile retained worker outputs → Build graph")).toBeVisible();
  expect(screen.getByText("Verified parent Run")).toBeVisible();
  expect(screen.getByText("parallel", { selector: "code" })).toBeVisible();
  expect(screen.getByText(`0 extraction · 30 ${isReflector ? "Reflector" : "reconciliation"} · 71 evidence judge`)).toBeVisible();
  expect(screen.getByText("30 / 35")).toBeVisible();
  if (version) {
    expect(vi.mocked(api.previewDraft).mock.calls.every(([proposal]) => proposal.agent_design_version === undefined)).toBe(true);
  }
});
