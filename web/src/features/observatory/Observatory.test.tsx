import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { LocaleProvider } from "../../shared/locale";
import Observatory from "./Observatory";
import { freshness, type LiveSnapshot } from "./live";

function openObservatory(path = "/rsi-observatory") {
  window.history.replaceState({}, "", path);
  render(<LocaleProvider><Observatory /></LocaleProvider>);
}

afterEach(() => vi.unstubAllGlobals());

test("replay narrates a blocked campaign and shows scores only for a paired experiment", async () => {
  const user = userEvent.setup();
  openObservatory();
  expect(screen.getByText("Recorded campaign")).toBeVisible();
  expect(screen.getAllByText("Untested")).toHaveLength(2);
  expect(screen.queryByText("Candidate", { exact: true })).toBeNull();

  await user.click(screen.getByRole("button", { name: "Start replay" }));
  expect(screen.getByText("Event 1 of 9")).toBeVisible();
  expect(screen.getByText(/half of the assessed proofs were complete/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByText("Event 2 of 9")).toBeVisible();

  await user.selectOptions(screen.getByRole("combobox", { name: "Campaign" }), "paired-prompt");
  expect(await screen.findByText("Disconfirmed", { exact: true })).toBeVisible();
  expect(screen.getByText("0.8134")).toBeVisible();
});

test("substituted publication shows live updates separately from historical replay", async () => {
  const now = new Date().toISOString();
  const snapshot: LiveSnapshot = { observed_at: now, state: "open", resources: { receipt_usd: 0.3 },
    events: [{ code: "rfi", at: now }] };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => snapshot }));
  openObservatory("/rsi-observatory#live");
  expect(await screen.findByText("Receiving live updates")).toBeVisible();
  expect(screen.getAllByText("Coding raises a request for information")).toHaveLength(2);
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
  expect(screen.queryByText("Receiving live updates", { exact: true })).toBeNull();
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
  expect(screen.queryByText("Receiving live updates", { exact: true })).toBeNull();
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
