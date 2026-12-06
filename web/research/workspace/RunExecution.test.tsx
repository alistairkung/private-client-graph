import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { RunExecution } from "./RunExecution";
import type { ExecutionAvailability, FrozenPlan, RunDetail, SemanticRunSummary } from "../shared/contracts";
import * as api from "./api";
vi.mock("./api", () => ({
  authorizeRun: vi.fn(), controlRun: vi.fn(), reviewAdditionalJudging: vi.fn(), authorizeAdditionalJudging: vi.fn(),
}));
vi.mock("../configuration/PlanSummary", () => ({
  PlanSummary: () => <p>Frozen server preview</p>,
}));
const run = {
  id: "run",
  experiment_id: "experiment",
  lifecycle: "frozen",
  plan: {
    digest: "digest",
    preview: {
      proposal: { execution_mode: "live", task_call_cap: 4, input_ids: [] },
      invocation_cap: 2,
    },
  },
} as unknown as RunDetail & { plan: FrozenPlan };
const availability: ExecutionAvailability = {
  active_run_id: null,
  accounting_reason: null,
  task_budget: {
    task_id: "task",
    label: "Task",
    used: 1,
    cap: 4,
    remaining: 3,
  },
};
beforeEach(() => vi.resetAllMocks());

it("reviews the remaining judgments before authorizing the retained assessment", async () => {
  const summary = {
    state: "pending",
    evaluation_hold: { required_attempts: 81, approved_attempts: 5 },
  } as SemanticRunSummary;
  vi.mocked(api.reviewAdditionalJudging).mockResolvedValue({
    remaining_attempts: 81, maximum_usd: "112.96910592", plan_digest: "reviewed-digest",
  });
  vi.mocked(api.authorizeAdditionalJudging).mockResolvedValue({
    invocation_id: "additional",
  });
  const refresh = vi.fn();
  render(<RunExecution number={3} run={{ ...run, lifecycle: "stopped" }} availability={availability}
    assessment={{ summary }} refresh={refresh} />);
  expect(screen.queryByRole("button", { name: "Review continuation" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Review additional judging" }));
  await screen.findByRole("dialog", { name: "Review additional judging" });
  expect(screen.getByText("81")).toBeVisible();
  expect(screen.getByText("$112.96910592")).toBeVisible();
  expect(api.authorizeAdditionalJudging).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Authorize and run judging" }));
  await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
  expect(api.authorizeAdditionalJudging).toHaveBeenCalledWith("experiment", "run", {
    approved: true, plan_digest: "reviewed-digest", request_id: expect.any(String),
  });
});
it("requires explicit approval, authorizes without dispatch and uses that invocation for a separate start", async () => {
  vi.mocked(api.authorizeRun).mockResolvedValue({
    authorized: true,
    started: false,
    invocation_id: "approved-invocation",
  });
  const refresh = vi.fn();
  render(
    <RunExecution
      number={2}
      reviewRequested
      run={run}
      availability={availability}
      refresh={refresh}
    />,
  );
  expect(
    screen.getByRole("button", { name: "Authorize invocation" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "Start Run" }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "Authorize invocation" }));
  await screen.findByRole("button", { name: "Start Run" });
  expect(api.controlRun).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Start Run" }));
  await waitFor(() =>
    expect(api.controlRun).toHaveBeenCalledWith("experiment", "run", "start", {
      request_id: "approved-invocation",
      plan_digest: "digest",
    }),
  );
});
it("keeps a frozen mixed-reference Run executable through explicit authorization", async () => {
  const mixedRun = {
    ...run,
    benchmark: {} as NonNullable<RunDetail["benchmark"]>,
    benchmark_v4: { state: "unmeasured" } as NonNullable<RunDetail["benchmark_v4"]>,
  };
  vi.mocked(api.authorizeRun).mockResolvedValue({
    authorized: true, started: false, invocation_id: "v4-approval",
  });
  render(<RunExecution number={1} run={mixedRun} availability={availability} refresh={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Review frozen Run" }));
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "Authorize invocation" }));
  const start = await screen.findByRole("button", { name: "Start Run" });
  expect(api.controlRun).not.toHaveBeenCalled();
  fireEvent.click(start);
  await waitFor(() => expect(api.controlRun).toHaveBeenCalledWith("experiment", "run", "start", {
    request_id: "v4-approval", plan_digest: "digest",
  }));
});

it("labels a retained published warning and offers continuation only for an execution failure", () => {
  const retained = {
    ...run,
    lifecycle: "failed" as const,
    benchmark_v4: { state: "complete" } as NonNullable<RunDetail["benchmark_v4"]>,
    plan: { ...run.plan, preview: { ...run.plan.preview, evidence_call_maximum: 71 } },
  };
  const props = { number: 5, availability, refresh: vi.fn() };
  const { rerender } = render(<RunExecution {...props}
    run={{ ...retained, execution_message: "Evaluation finished with evidence assessment failures." }} />);
  expect(screen.getByRole("heading", { name: /Completed with evaluation warnings/ })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Review continuation" })).not.toBeInTheDocument();

  rerender(<RunExecution {...props} run={{ ...retained, execution_message: "Evidence assessment has interrupted attempts." }} />);
  expect(screen.getByRole("heading", { name: /Execution · failed/ })).toBeVisible();
  expect(screen.getByRole("button", { name: "Review continuation" })).toBeVisible();
});

it("honors global active-run exclusion and displays rejected commands without retrying", async () => {
  const offline = {
    ...run,
    plan: {
      ...run.plan,
      preview: {
        ...run.plan.preview,
        proposal: {
          ...run.plan.preview.proposal,
          execution_mode: "replay" as const,
        },
      },
    },
  };
  const { rerender } = render(
    <RunExecution
      number={2}
      reviewRequested
      run={offline}
      availability={{ ...availability, active_run_id: "other" }}
      refresh={() => {}}
    />,
  );
  expect(screen.getByRole("button", { name: "Start Run" })).toBeDisabled();
  rerender(
    <RunExecution
      number={2}
      reviewRequested
      run={offline}
      availability={availability}
      refresh={() => {}}
    />,
  );
  vi.mocked(api.controlRun).mockRejectedValue(new Error("Task budget changed"));
  fireEvent.click(screen.getByRole("button", { name: "Start Run" }));
  await screen.findByRole("alert");
  expect(screen.getByRole("alert")).toHaveTextContent("Task budget changed");
  expect(api.controlRun).toHaveBeenCalledTimes(1);
});

it("reopens a frozen Run without dispatching and preserves authorization when its modal is dismissed", async () => {
  vi.mocked(api.authorizeRun).mockResolvedValue({
    authorized: true,
    started: false,
    invocation_id: "retained-approval",
  });
  render(
    <RunExecution
      number={2}
      run={run}
      availability={availability}
      refresh={() => {}}
    />,
  );
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Review frozen Run" }));
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "Authorize invocation" }));
  await screen.findByRole("button", { name: "Start Run" });
  fireEvent.click(screen.getByRole("button", { name: "Close review" }));
  expect(api.controlRun).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Review frozen Run" }));
  fireEvent.click(screen.getByRole("button", { name: "Start Run" }));
  await waitFor(() =>
    expect(api.controlRun).toHaveBeenCalledWith("experiment", "run", "start", {
      request_id: "retained-approval",
      plan_digest: "digest",
    }),
  );
});

it("opens when freeze confirmation arrives after polling mounted its Run", () => {
  const props = { number: 1, run, availability, refresh: vi.fn() };
  const { rerender } = render(<RunExecution {...props} reviewRequested={false} />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

  rerender(<RunExecution {...props} reviewRequested />);

  expect(screen.getByRole("dialog", { name: "Authorize Run 1" })).toBeVisible();
  expect(api.authorizeRun).not.toHaveBeenCalled();
  expect(api.controlRun).not.toHaveBeenCalled();
});

it("keeps a dismissed request consumed during polling and accepts a new request", () => {
  const props = { number: 1, run, availability, refresh: vi.fn() };
  const { rerender } = render(<RunExecution {...props} reviewRequested />);
  fireEvent.click(screen.getByRole("button", { name: "Close review" }));

  rerender(<RunExecution {...props} run={{ ...run }} reviewRequested />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

  rerender(<RunExecution {...props} reviewRequested={false} />);
  rerender(<RunExecution {...props} reviewRequested />);
  expect(screen.getByRole("dialog", { name: "Authorize Run 1" })).toBeVisible();
  expect(api.authorizeRun).not.toHaveBeenCalled();
  expect(api.controlRun).not.toHaveBeenCalled();
});
