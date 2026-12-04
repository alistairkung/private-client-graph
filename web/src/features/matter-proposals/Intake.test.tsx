import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { createProposal, RequestFailure } from "../../shared/api";
import { clearSessionState } from "../../shared/session-state";
import { AccessProvider } from "../../shared/access";
import { Intake } from "./Intake";

vi.mock("../../shared/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../shared/api")>()),
  createProposal: vi.fn(),
}));
beforeEach(() => {
  vi.clearAllMocks();
  clearSessionState();
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify({ can_write: true, sign_in_available: true })));
});
async function renderIntake() {
  const view = render(<AccessProvider><Intake /></AccessProvider>);
  await waitFor(() => expect(screen.getByLabelText("External Matter reference")).toBeEnabled());
  return view;
}
async function enterDraft() {
  await userEvent.type(
    screen.getByLabelText("External Matter reference"),
    "FICTIONAL/DRAFT",
  );
  await userEvent.type(
    screen.getByLabelText("Matter title"),
    "Fictional retained Matter",
  );
  await userEvent.upload(
    screen.getByLabelText("PDF sources"),
    new File(["fictional source"], "fictional.pdf", {
      type: "application/pdf",
    }),
  );
  await userEvent.click(screen.getByRole("checkbox"));
}

it("retains a non-retryable analysis failure with its draft after leaving and returning", async () => {
  vi.mocked(createProposal).mockRejectedValue(
    new RequestFailure(503, {
      code: "outcome_unknown",
      message: "",
      retryable: false,
      outcome_unknown: true,
    }),
  );
  const view = await renderIntake();
  await enterDraft();
  await userEvent.click(
    screen.getByRole("button", { name: "Upload and analyse" }),
  );
  await screen.findByRole("alert");
  view.unmount();
  await renderIntake();
  expect(screen.getByLabelText("External Matter reference")).toHaveValue(
    "FICTIONAL/DRAFT",
  );
  expect(screen.getByRole("alert")).toHaveTextContent("outcome is unknown");
  expect(
    screen.getByRole("button", { name: "Check reference and retry" }),
  ).toBeDisabled();
  expect(createProposal).toHaveBeenCalledTimes(1);
});

it("clears mounted draft fields and removes the unload warning when the session ends", async () => {
  await renderIntake();
  await enterDraft();
  expect(
    window.dispatchEvent(new Event("beforeunload", { cancelable: true })),
  ).toBe(false);
  act(clearSessionState);
  expect(screen.getByLabelText("External Matter reference")).toHaveValue("");
  expect(screen.getByLabelText("Matter title")).toHaveValue("");
  expect(
    window.dispatchEvent(new Event("beforeunload", { cancelable: true })),
  ).toBe(true);
  await waitFor(() =>
    expect(screen.queryByText("fictional.pdf")).not.toBeInTheDocument(),
  );
});

it("opts in with a PDF bundle and recovers the review link after remount", async () => {
  const jobId = "1e316991-0f94-4e9a-bf3a-e86e0f6b031f";
  const jobUrl = "/api/matter-proposals/dense-jobs";
  const access = { can_write: true, sign_in_available: true, dense_intake: true };
  const uploads: RequestInit[] = [];
  let completed = false;
  vi.mocked(fetch).mockImplementation(async (url, init) => {
    if (url === "/api/access") return Response.json(access);
    if (url === jobUrl && init) {
      uploads.push(init);
      return Response.json({ id: jobId, status: "queued" }, { status: 202 });
    }
    if (url === jobUrl + "/" + jobId) {
      return Response.json({
        id: jobId,
        status: completed ? "succeeded" : "queued",
        proposal_id: completed ? "fictional-proposal" : null,
      });
    }
    throw new Error("Unexpected request " + url);
  });
  const view = await renderIntake();
  await userEvent.type(screen.getByLabelText("External Matter reference"), "FICTIONAL/DENSE");
  await userEvent.type(screen.getByLabelText("Matter title"), "Fictional Dense Matter");
  await userEvent.upload(screen.getByLabelText("PDF sources"),
    new File(["synthetic"], "fixture.pdf", { type: "application/pdf" }));
  await userEvent.click(screen.getByLabelText(/I confirm that this material is synthetic/));
  await userEvent.click(screen.getByRole("checkbox", { name: "Use experimental analysis" }));
  await userEvent.click(screen.getByRole("button", { name: "Upload and analyse" }));
  await screen.findByText("Analysis queued");
  expect(createProposal).not.toHaveBeenCalled();
  expect(uploads).toHaveLength(1);
  const bundle = uploads[0].body as FormData;
  expect(bundle.has("pdfs")).toBe(true);
  expect(bundle.has("pdf")).toBe(false);

  view.unmount();
  completed = true;
  const restored = render(<AccessProvider><Intake /></AccessProvider>);
  expect(await screen.findByRole("link", { name: "Review proposal" }))
    .toHaveAttribute("href", "/app/matter-proposals/fictional-proposal");
  act(clearSessionState);
  restored.unmount();
});
