import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { LocaleProvider } from "../../shared/locale";
import Observatory from "./Observatory";
import { freshness, type LiveSnapshot } from "./live";

function openObservatory(path = "/rsi-observatory") {
  window.history.replaceState({}, "", path);
  render(<LocaleProvider><Observatory /></LocaleProvider>);
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test("replay narrates a blocked campaign and shows scores only for a paired experiment", async () => {
  const user = userEvent.setup();
  openObservatory();
  expect(screen.getByText("Recorded campaign")).toBeVisible();
  expect(screen.getAllByText("Untested")).toHaveLength(2);
  expect(screen.queryByText("Candidate", { exact: true })).toBeNull();

  await user.click(screen.getByRole("button", { name: "Start replay" }));
  expect(screen.getByText("Event 1 of 9")).toBeVisible();
  const journal = within(screen.getByRole("region", { name: "Research activity" }));
  expect(journal.getByText(/half of the assessed proofs were complete/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByText("Event 2 of 9")).toBeVisible();

  await user.selectOptions(screen.getByRole("combobox", { name: "Campaign" }), "paired-prompt");
  expect(await screen.findByText("Disconfirmed", { exact: true })).toBeVisible();
  expect(screen.getByText("0.8134")).toBeVisible();
});

test("substituted publication shows live updates separately from historical replay", async () => {
  const now = new Date().toISOString();
  const snapshot: LiveSnapshot = { observed_at: now, state: "open", resources: { receipt_usd: 0.3, ledger_usd: 28.02 },
    events: [{ code: "rfi", at: now }] };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => snapshot }));
  openObservatory("/rsi-observatory#live");
  expect(await screen.findByText("Running")).toBeVisible();
  const progress = within(screen.getByRole("region", { name: "Research progress" }));
  expect(progress.getByText("Coding raises a request for information")).toBeVisible();
  expect(progress.getByRole("button", { name: "Implementation", current: "step", pressed: true })).toBeVisible();
  expect(progress.getByText("Conservative ledger charges")).toBeVisible();
  expect(progress.getByText("$28.02")).toBeVisible();
  expect(screen.queryByText("Estimated provider spend")).toBeNull();
  await userEvent.click(progress.getByRole("button", { name: "Evaluation" }));
  expect(progress.getByText("No activity recorded")).toBeVisible();
  expect(progress.getByRole("button", { name: "Implementation", current: "step" })).toBeVisible();
  expect(screen.queryByText("Recorded campaign")).toBeNull();
  expect(freshness(snapshot, Date.parse(now) + 60_001, "connected")).toBe("Telemetry stale");
  expect(freshness(snapshot, Date.parse(now), "failed")).toBe("Telemetry stale");
  await userEvent.click(screen.getByRole("link", { name: "Historical replay" }));
  await waitFor(() => expect(screen.getByText("Recorded campaign")).toBeVisible());
});

test.each([
  ["advisory-readiness-opencode", "0.5167", "Untested",
    "Round limit reached with the second treatment untested"],
  ["advisory-readiness-deep-agents", "0.8640", "Draft only",
    "Rolling wallet blocks the next request before commitment"],
])("archive link %s shows the paired result and its own second-cycle stop", (id, result, disposition, stop) => {
  openObservatory(`/rsi-observatory#${id}`);
  expect(screen.getByText("Recorded campaign", { exact: true })).toBeVisible();
  expect(screen.getByText("Refuted", { exact: true })).toBeVisible();
  expect(screen.getByText(result, { exact: true })).toBeVisible();
  expect(screen.getByText(disposition, { exact: true })).toBeVisible();
  expect(screen.getAllByText(stop, { exact: true }).length).toBeGreaterThan(0);
  expect(screen.queryByText("Running", { exact: true })).toBeNull();
});

test("starter discovery archive preserves separate comparators and scientific dispositions", () => {
  openObservatory("/rsi-observatory#starter-discovery-opencode");
  expect(screen.getByText("Recorded campaign", { exact: true })).toBeVisible();
  expect(screen.getByText("Sealed starter retained", { exact: true })).toBeVisible();
  const trajectory = within(screen.getByRole("region", { name: "Scientific trajectory" }));
  expect(trajectory.getByText("Supported", { exact: true })).toBeVisible();
  expect(trajectory.getByText("Refuted", { exact: true })).toBeVisible();
  expect(trajectory.getAllByText("Untested", { exact: true })).toHaveLength(2);
  expect(trajectory.getByText("34 fixed development Cases compared with the sealed starter")).toBeVisible();
  expect(trajectory.getByText("34 fixed development Cases compared with the Round 2 candidate")).toBeVisible();
  expect(trajectory.getAllByText("0.0174", { exact: true })).toHaveLength(3);
  expect(screen.queryByText("Running", { exact: true })).toBeNull();
});

test("agentic DeepSeek archive retains untested rounds and baseline delivery uncertainty", () => {
  openObservatory("/rsi-observatory#agentic-discovery-deepseek");
  const trajectory = within(screen.getByRole("region", { name: "Scientific trajectory" }));
  expect(trajectory.getAllByText("Untested", { exact: true })).toHaveLength(4);
  expect(screen.getByText(/6 scored deliveries and 28 uncertain deliveries/)).toBeVisible();
  expect(screen.queryByText("Candidate", { exact: true })).toBeNull();
});

test("agentic Opus archive shows complete baseline delivery and unresolved coding exposure", () => {
  openObservatory("/rsi-observatory#agentic-discovery-opus");
  const trajectory = within(screen.getByRole("region", { name: "Scientific trajectory" }));
  expect(trajectory.getAllByText("Untested", { exact: true })).toHaveLength(4);
  expect(screen.getByText(/34 of 34 scored deliveries/)).toBeVisible();
  expect(screen.getByText(/four unresolved reservations total/)).toBeVisible();
  expect(screen.queryByText("Candidate", { exact: true })).toBeNull();
});

test("a chart point or the round picker inspects the same measured intervention and preserves untested rounds", async () => {
  const now = new Date().toISOString();
  const baseline = {
    id: "baseline-evaluation", benchmark: "scope-test", cases: 34, completed_at: now,
    graph_f1: 0, evidence_adjusted_f1: 0, proof_completion: 0, application_usd: 0, research_ledger_usd: 0,
  };
  const snapshot: LiveSnapshot = {
    observed_at: now, state: "open", resources: { ledger_usd: 25 }, events: [],
    campaign: { id: "campaign", started_at: now, baseline: baseline.id, incumbent: baseline.id,
      evaluations: [baseline, { ...baseline, id: "candidate", graph_f1: 0.8, evidence_adjusted_f1: 0.7,
        proof_completion: 0.5, application_usd: null, research_ledger_usd: 24 }],
      rounds: [
        { id: "round-one", committed_at: now, topic: "extract_canonicalize", exploratory: true,
          hypothesis: { metric: "graph_f1", support_at_least: 0.01, disconfirm_at_most: 0, direction: "increase" },
          attempts: ["failed", "eligible_for_evaluation"], review: "uncertain", disposition: "untested",
          promotion: false, evaluation: "candidate", comparator: baseline.id, deltas: { graph_f1: 0.8 } },
        { id: "round-two", committed_at: now, exploratory: false,
          hypothesis: { metric: "proof_completion", support_at_least: 0.02, disconfirm_at_most: 0, direction: "increase" },
          attempts: ["failed"], review: "pending", disposition: "untested", promotion: false, deltas: {} },
      ] },
  };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => snapshot }));
  openObservatory("/rsi-observatory#live");
  const user = userEvent.setup();
  const trajectory = await screen.findByRole("heading", { name: "Measured research trajectory" });
  const progress = screen.getByRole("heading", { name: "Research progress" });
  expect(progress.compareDocumentPosition(trajectory) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const chart = within(screen.getByRole("figure", { name: "Graph F1" }));
  await user.click(chart.getByRole("button", { name: /Starting baseline, Graph F1/ }));
  expect(screen.getByRole("heading", { name: "Starting baseline" })).toBeVisible();
  await user.click(chart.getByRole("button", { name: /Round 1, Graph F1 80.00%, Exploratory/ }));
  const round = within(screen.getByRole("region", { name: "Round 1 · Extract and canonicalize" }));
  expect(round.getByText("Uncertain")).toBeVisible();
  expect(round.getByText("Untested")).toBeVisible();
  expect(round.getByText("+80.00 pp")).toBeVisible();
  expect(round.getByText("Price unavailable")).toBeVisible();

  await user.selectOptions(screen.getByLabelText("Chart view"), "application_usd");
  expect(chart.queryByRole("button", { name: /Round 1/ })).toBeNull();
  await user.selectOptions(screen.getByLabelText("Chart view"), "research_ledger_usd");
  expect(chart.getByRole("button", { name: /Round 1/ })).toBeVisible();
  await user.selectOptions(screen.getByLabelText("Inspect an Evaluation or round"), "round-two");
  expect(screen.getByText("No canonical Evaluation has been published for this round.")).toBeVisible();
  expect(screen.queryByRole("table")).toBeNull();
});

test("an already open Live view adds a sealed Evaluation on its next poll", async () => {
  vi.useFakeTimers();
  const now = new Date().toISOString();
  const baseline = {
    id: "baseline-evaluation", benchmark: "scope-test", cases: 34, completed_at: now, graph_f1: 0,
    evidence_adjusted_f1: 0, proof_completion: 0, application_usd: 0, research_ledger_usd: 0,
  };
  const campaign = { id: "campaign", started_at: now, baseline: baseline.id, incumbent: baseline.id,
    evaluations: [baseline], rounds: [] };
  const start: LiveSnapshot = { observed_at: now, state: "open", resources: {}, events: [], campaign };
  const next: LiveSnapshot = { ...start, campaign: { ...campaign,
    evaluations: [...campaign.evaluations, { ...baseline, id: "candidate", graph_f1: 0.8 }],
    rounds: [{
      id: "round-one", committed_at: now, exploratory: false,
      hypothesis: { metric: "graph_f1", support_at_least: 0.01, disconfirm_at_most: 0, direction: "increase" },
      attempts: ["sealed"], review: "pending", promotion: false, evaluation: "candidate",
      comparator: baseline.id, deltas: {},
    }],
  } };
  const response = (value: LiveSnapshot) => ({ ok: true, status: 200, json: async () => value });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response(start)).mockResolvedValue(response(next)));
  openObservatory("/rsi-observatory#live");
  await act(async () => vi.advanceTimersByTimeAsync(0));
  expect(screen.queryByRole("button", { name: /Round 1, Graph F1/ })).toBeNull();
  await act(async () => vi.advanceTimersByTimeAsync(5000));
  expect(screen.getByRole("button", { name: /Round 1, Graph F1 80.00%, Measured/ })).toBeVisible();
  expect(screen.getByText("Independent fidelity review")).toBeVisible();
});

test("the Opus historical replay separates four original rounds from six recovered attempts", async () => {
  openObservatory("/rsi-observatory#opus-retained-measurement");
  expect(screen.getByRole("combobox", { name: "Campaign" })).toHaveDisplayValue("7 December · Opus starter campaign");
  const trajectory = within(screen.getByRole("region", { name: "Scientific trajectory" }));
  expect(trajectory.getAllByText("Untested", { exact: true })).toHaveLength(4);
  expect(screen.getByText("The empty-graph starter remained incumbent.")).toBeVisible();
  const recovery = within(screen.getByRole("region", { name: "Recovered exploratory measurements" }));
  const table = within(recovery.getByRole("table", { name: "Paired recovery results" }));
  expect(table.getAllByRole("row")).toHaveLength(8);
  expect(within(table.getByRole("row", { name: /Round 1 · Initial attempt/ })).getByText("0/34 scored Cases")).toBeVisible();
  expect(within(table.getByRole("row", { name: /Round 3 · Initial attempt/ })).getByText("18/34 scored Cases")).toBeVisible();
  const plot = within(recovery.getByRole("figure", { name: "Graph F1" }));
  await userEvent.click(plot.getByRole("button", { name: /Round 1 · Correction, Graph F1 86.41%, Exploratory/ }));
  const correction = within(table.getByRole("row", { name: /Round 1 · Correction/ }));
  expect(correction.getByRole("button", { pressed: true })).toBeVisible();
  expect(correction.getByText("Unfaithful")).toBeVisible();
  expect(correction.getByText("80.06%")).toBeVisible();
  expect(correction.getByText("47.89%")).toBeVisible();
  expect(recovery.getByText("$7.07 · 374 requests")).toBeVisible();
  expect(screen.getAllByRole("link").some(link => link.getAttribute("href")?.includes("private-client-graph-starter"))).toBe(false);
});

test("request failure and recovery activity stay separate from a terminal campaign decision", async () => {
  vi.useFakeTimers();
  const now = new Date().toISOString();
  let snapshot: LiveSnapshot = {
    observed_at: now, state: "open", resources: {},
    execution: { activity: "recovering_handoff", request_in_flight: true },
    events: [{ code: "request_unavailable_recovery", at: now }],
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ({
    ok: true, status: 200, json: async () => url.endsWith("/live") ? snapshot : [],
  })));
  openObservatory("/rsi-observatory#live");
  await act(async () => vi.advanceTimersByTimeAsync(0));
  const status = screen.getByRole("status");
  expect(status).toHaveTextContent("Running · Recovering handoff · Request in flight");
  expect(screen.getAllByText("Provider request did not complete — recovery initiated.").length).toBeGreaterThan(0);
  expect(screen.queryByText("Campaign terminated")).toBeNull();

  snapshot = { ...snapshot, execution: { activity: "recovery_exhausted", request_in_flight: false },
    events: [{ code: "request_timed_out_recovery", at: now }] };
  await act(async () => vi.advanceTimersByTimeAsync(5000));
  expect(status).toHaveTextContent("Running · Recovery exhausted");
  expect(status).not.toHaveTextContent("Request in flight");
  expect(screen.getAllByText("Provider request timed out — recovery initiated.").length).toBeGreaterThan(0);

  snapshot = { ...snapshot, state: "closed" };
  await act(async () => vi.advanceTimersByTimeAsync(5000));
  expect(status).toHaveTextContent("Campaign terminated");
  expect(status).not.toHaveTextContent("Recovery exhausted");
});

test("the starter-v4 archive charts the original and recovered measurements against the starter", async () => {
  const time = new Date().toISOString();
  const baseline = {
    id: "baseline", benchmark: "fixed-scope", cases: 34, completed_at: time,
    graph_f1: 0, evidence_adjusted_f1: 0, proof_completion: 0, application_usd: 0, research_ledger_usd: 0,
  };
  const round = { committed_at: time, exploratory: true,
    hypothesis: { metric: "graph_f1", direction: "increase", support_at_least: 0.05, disconfirm_at_most: 0 },
    review: "unfaithful", disposition: "untested", promotion: false, attempts: [], deltas: {},
  } as const;
  const snapshot: LiveSnapshot = {
    observed_at: time, state: "closed", events: [], resources: {},
    campaign: { id: "917b44b7a12f8d1f", started_at: time, baseline: baseline.id, incumbent: baseline.id,
      evaluations: [baseline, { ...baseline, id: "initial", graph_f1: 0.9058296 },
        { ...baseline, id: "90cc0ebab1c59119", graph_f1: 0.9124424, evidence_adjusted_f1: 0.8485607 }],
      rounds: [{ ...round, id: "round-one", attempts: ["sealed"], evaluation: "initial", comparator: baseline.id },
        { ...round, id: "round-two", review: "pending", exploratory: false, attempts: ["failed", "failed"] }],
    },
  };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => snapshot }));
  openObservatory("/rsi-observatory#archive-917b44b7a12f8d1f");
  const history = await screen.findByRole("region", { name: "Opus starter-v4 research history" });
  expect(within(history).getByRole("link", { name: "Independent Round 2 recovery record" }))
    .toHaveAttribute("href", "#archive-ebee4ce2e97178d8");
  const chart = within(screen.getByRole("figure", { name: "Graph F1" }));
  expect(chart.getByRole("button", { name: /Round 1, Graph F1 90.58%, Exploratory/ })).toBeVisible();
  await userEvent.click(chart.getByRole("button", { name: /Operator-assisted recovery, Graph F1 91.24%, Exploratory/ }));
  expect(screen.getByText(/Paired with Starting baseline/)).toBeVisible();
  expect(screen.getByText(/Independent fidelity review remains unavailable/)).toBeVisible();
  await userEvent.selectOptions(screen.getByLabelText("Inspect an Evaluation or round"), "round-two");
  const historical = within(screen.getByRole("region", { name: "Round 2" }));
  expect(historical.getByText("Untested")).toBeVisible();
  expect(historical.queryByRole("table")).toBeNull();
});
