import { useEffect, useRef, useState } from "react";
import { csrfHeaders, proposalForm, request } from "../../shared/api";
import type { IntakeInput } from "../../shared/contracts";
import { useLocale } from "../../shared/locale";
import { sessionClearedEvent } from "../../shared/session-state";

const path = "/api/matter-proposals/dense-jobs";
const storageKey = "pcg:dense-intake-job";

export type Job = {
  id: string;
  status: "queued" | "running" | "succeeded" | "failed" | "uncertain" | "expired" | "cancelled";
  stage: "preflight" | "discovery" | "retrieval" | "reconciliation" | "construction" | "publication" | null;
  proposal_id: string | null;
  cancel_requested: boolean;
  workspace?: boolean;
};

const stages = {
  preflight: "Checking Sources",
  discovery: "Reading Sources",
  retrieval: "Preparing relevant passages",
  reconciliation: "Reviewing relationship claims",
  construction: "Building the graph",
  publication: "Saving Matter Proposal",
} as const;

function jobPath(id: string) {
  return path + "/" + encodeURIComponent(id);
}

export function useDenseJob(enabled: boolean) {
  const [id, setId] = useState(() => sessionStorage.getItem(storageKey));
  const [job, setJob] = useState<Job>();
  const [statusError, setStatusError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [cancelling, setCancelling] = useState(false);
  const attempt = useRef<{ id: string; input: IntakeInput }>(undefined);
  const pending = Boolean(enabled && id && (!job || job.status === "queued" || job.status === "running"));

  function clear() {
    sessionStorage.removeItem(storageKey);
    attempt.current = undefined;
    setId(null);
    setJob(undefined);
    setStatusError(false);
  }

  useEffect(() => {
    window.addEventListener(sessionClearedEvent, clear);
    return () => window.removeEventListener(sessionClearedEvent, clear);
  }, []);

  useEffect(() => {
    if (!enabled || !id) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next = (await (await request(jobPath(id))).json()) as Job;
        if (!active) return;
        setJob(next);
        setStatusError(false);
        if (next.status === "queued" || next.status === "running")
          timer = setTimeout(poll, 1000);
      } catch {
        if (active) setStatusError(true);
      }
    };
    void poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [enabled, id, refresh]);

  async function submit(input: IntakeInput) {
    let current = attempt.current;
    if (!current || current.input.external_reference !== input.external_reference ||
        current.input.matter_title !== input.matter_title || current.input.sources !== input.sources) {
      current = { id: crypto.randomUUID(), input };
      attempt.current = current;
    }
    const response = await request(path, {
      method: "POST",
      headers: { ...csrfHeaders(), "idempotency-key": current.id },
      body: proposalForm(input, true),
    });
    track((await response.json()) as Job);
  }

  function track(next: Job) {
    sessionStorage.setItem(storageKey, next.id);
    setJob(next);
    setId(next.id);
    setStatusError(false);
  }

  async function cancel() {
    if (!enabled || !id) return;
    setCancelling(true);
    try {
      const response = await request(jobPath(id), { method: "DELETE", headers: csrfHeaders() });
      setJob((await response.json()) as Job);
      setRefresh(value => value + 1);
    } catch {
      setStatusError(true);
    } finally {
      setCancelling(false);
    }
  }

  return { job, pending, statusError, cancelling, submit, track, cancel, clear,
    checkStatus: () => setRefresh(value => value + 1) };
}

export function DenseJobPanel({ state, clearForStandard }: {
  state: ReturnType<typeof useDenseJob>;
  clearForStandard: () => void;
}) {
  const { t } = useLocale();
  const { job, pending, statusError, cancelling } = state;
  if (!job && !pending) return null;

  const status = job?.cancel_requested && pending ? "Cancellation requested"
    : job?.status === "queued" ? "Analysis queued"
    : job?.status === "succeeded" ? "Matter Proposal ready"
    : job?.status === "uncertain" ? "The analysis outcome needs an operator check"
    : job?.status === "cancelled" ? "Analysis cancelled"
    : job?.status === "expired" ? "Analysis expired while waiting"
    : job?.status === "failed" ? "Analysis ended without a proposal"
    : job?.stage ? stages[job.stage] : "Checking analysis status";

  return <div className="intake-footer">
    <p className="field-help" role="status">
      {t(status)}
      {statusError && <> {t("Could not check the analysis status.")}</>}
    </p>
    <div className="form-actions">
      {statusError && <button type="button" className="button" onClick={state.checkStatus}>{t("Check status")}</button>}
      {pending && !job?.cancel_requested &&
        <button type="button" className="button" onClick={() => void state.cancel()} disabled={cancelling}>
          {t("Cancel analysis")}
        </button>}
      {job?.status === "succeeded" && job.proposal_id &&
        <a className="button primary" onClick={state.clear}
          href={"/app/matter-proposals/" + encodeURIComponent(job.proposal_id)}>
          {t("Review proposal")}
        </a>}
      {job && ["failed", "cancelled", "expired"].includes(job.status) &&
        <button type="button" className="button" onClick={clearForStandard}>{t(job.workspace ? "Review Sources again" : "Use standard analysis")}</button>}
    </div>
  </div>;
}
