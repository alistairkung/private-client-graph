import { useEffect, useState, type FormEvent } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { createProposal, RequestFailure } from "../../shared/api";
import type { SourceUpload } from "../../shared/contracts";
import { ErrorNotice } from "../../shared/Feedback";
import { Icon } from "../../shared/Icon";
import { useLocale } from "../../shared/locale";
import { useAccess, WriteGate } from "../../shared/access";
import { admissionError, addSources } from "./uploads";
import { WorkspaceConnection } from "./discovery/WorkspaceConnection";
import { WorkspaceDiscovery } from "./discovery/WorkspaceDiscovery";
import { SourceMethod } from "./SourceMethod";
import { FictionalPrompt } from "./FictionalPrompt";
import { DenseJobPanel, useDenseJob } from "./DenseJob";
import {
  forgetSessionState,
  sessionClearedEvent,
  useSessionState,
} from "../../shared/session-state";
import { navigate, useNavigationLock } from "../../app/navigation";
import "./intake.css";
import "./discovery/discovery.css";

export function Intake() {
  const { t } = useLocale();
  const { access, denial } = useAccess();
  const canWrite = access?.can_write === true;
  const canUseDense = canWrite && access?.dense_intake === true;
  const [experimental, setExperimental] = useState(false);
  const dense = useDenseJob(canUseDense);
  const denseResult = canUseDense && (dense.pending || dense.job !== undefined);
  const canChooseMethod = canWrite && access?.workspace_discovery === true;
  const [reference, setReference] = useSessionState("intake:reference", "");
  const [title, setTitle] = useSessionState("intake:title", "");
  const [sources, setSources] = useSessionState<SourceUpload[]>(
    "intake:sources",
    [],
  );
  const [confirmed, setConfirmed] = useSessionState("intake:confirmed", false);
  const [busy, setBusy] = useState(false);
  useNavigationLock(busy);
  const [error, setError] = useSessionState<unknown>("intake:error", undefined);
  // Undefined keeps the connection lazy until Workspace is first opened.
  const [discover, setDiscover] = useState<boolean | undefined>(() =>
    new URLSearchParams(location.search).has("workspace") ? true : undefined
  );
  const recoverDiscovery = discover && Boolean(denial);
  const [discoveryBusy, setDiscoveryBusy] = useState(false);
  const [prompt, setPrompt] = useState(false);
  const [dragging, setDragging] = useState(false);
  const reduced = useReducedMotion();
  const dirty = !denseResult && Boolean(reference || title || sources.length);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    const removeWarning = () =>
      window.removeEventListener("beforeunload", warn);
    window.addEventListener(sessionClearedEvent, removeWarning);
    return () => {
      removeWarning();
      window.removeEventListener(sessionClearedEvent, removeWarning);
    };
  }, [dirty]);
  const detail = error instanceof RequestFailure ? error.detail : undefined;
  const admission = admissionError(sources);
  useEffect(() => {
    if (!detail?.resets_at) return;
    const delay = Date.parse(detail.resets_at) - Date.now();
    if (!Number.isFinite(delay)) return;
    const timer = setTimeout(
      () => setError(undefined),
      Math.max(0, Math.min(delay, 2_147_483_647)),
    );
    return () => clearTimeout(timer);
  }, [detail]);
  function changeSources(files: File[]) {
    if (!canWrite || busy) return;
    setSources((previous) => addSources(previous, files));
    setError(undefined);
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (
      busy ||
      denseResult ||
      !canWrite ||
      !confirmed ||
      !sources.length ||
      admission ||
      detail?.retryable === false
    )
      return;
    setBusy(true);
    setError(undefined);
    try {
      const input = {
        external_reference: reference,
        matter_title: title,
        synthetic_confirmation: confirmed,
        sources,
      };
      if (canUseDense && experimental) {
        await dense.submit(input);
        setBusy(false);
        return;
      }
      const proposal = await createProposal(input);
      ["reference", "title", "sources", "confirmed", "error"].forEach((key) =>
        forgetSessionState("intake:" + key),
      );
      navigate("/app/matter-proposals/" + encodeURIComponent(proposal.id));
    } catch (failure) {
      setError(failure);
      setBusy(false);
    }
  }
  return (
    <div className="page intake-page">
      <h1 className="sr-only">{t("New proposal")}</h1>
      <a className="back-link" href="/app">
        {t("Back to Matters")}
      </a>
      {(!canWrite || recoverDiscovery) && <div className="intake-access" id="intake-access">
        {recoverDiscovery ? (
          <div className="intake-session-ended" role="alert">
            <span className="session-lock"><Icon name="lock" /></span>
            <div>
              <h2>{t(denial === "expired" ? "Your session has expired" : "Workspace access needs a fresh sign-in")}</h2>
              <p>{t("Sign in and reconnect Workspace to start a fresh search.")}</p>
            </div>
            <a className="button" href={"/auth/login?next=" + encodeURIComponent("/app/matter-proposals/new?workspace=connect")}>
              {t("Sign in again")} <Icon name="arrow" />
            </a>
          </div>
        ) : (
          <>
            <p>{t("Sign in to upload sources and create a proposal.")}</p>
            <WriteGate />
          </>
        )}
      </div>}
      {canChooseMethod && !denseResult && (
        <SourceMethod discover={discover === true} disabled={busy || discoveryBusy} change={setDiscover} />
      )}
      {canChooseMethod && !denseResult && discover !== undefined && !denial && (
        <div hidden={!discover}>
          {access.workspace_connection
            ? <WorkspaceConnection active={discover} onBusy={setDiscoveryBusy} trackDense={dense.track} />
            : <WorkspaceDiscovery active={discover} onBusy={setDiscoveryBusy} />}
        </div>
      )}
      {denseResult && (
        <div className="intake-layout">
          <section className="intake-form" aria-labelledby="dense-job-title">
            <h2 id="dense-job-title">{t("Experimental analysis")}</h2>
            <DenseJobPanel state={dense} clearForStandard={() => {
              dense.clear();
              setExperimental(false);
            }} />
          </section>
        </div>
      )}
      {!denseResult && !recoverDiscovery && !(canChooseMethod && discover) && <div className="intake-layout">
        <form onSubmit={submit} className="intake-form" aria-describedby={!canWrite ? "intake-access" : undefined}>
          <fieldset disabled={busy || !canWrite}>
            <legend>{t("Matter identity")}</legend>
            <label>
              {t("External Matter reference")}
              <input
                name="external_reference"
                maxLength={100}
                required
                value={reference}
                onChange={(event) => {
                  setReference(event.target.value);
                  setError(undefined);
                }}
              />
            </label>
            <p className="field-help">
              {t("Use the reference from your existing Matter system.")}
            </p>
            <label>
              {t("Matter title")}
              <input
                name="matter_title"
                maxLength={200}
                required
                value={title}
                onChange={(event) => {
                  setTitle(event.target.value);
                  setError(undefined);
                }}
              />
            </label>
          </fieldset>
          <fieldset disabled={busy || !canWrite}>
            <legend>{t("Source documents")}</legend>
            <p className="field-help">
              {t(
                "One to five text-layer PDFs. Up to 10 MiB combined, 50 pages per PDF and 100,000 extracted characters in total. Scanned and encrypted PDFs are unsupported.",
              )}
            </p>
            <button
              type="button"
              className="text-button source-help"
              onClick={() => setPrompt(true)}
            >
              {t("Need a fictional source?")}
            </button>
            <label
              className={"file-drop" + (dragging ? " dragging" : "")}
              onDragOver={(event) => {
                event.preventDefault();
                if (canWrite && !busy) setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(event) => {
                event.preventDefault();
                setDragging(false);
                changeSources(Array.from(event.dataTransfer.files));
              }}
            >
              <Icon name="file" />
              <strong>
                {t(sources.length ? "Add PDF sources" : "Choose PDF sources")}
              </strong>
              <span>{t("Drop PDFs here or choose files")}</span>
              <input
                name="pdf"
                type="file"
                multiple
                accept=".pdf,application/pdf"
                aria-label={t("PDF sources")}
                onChange={(event) => {
                  changeSources(Array.from(event.target.files ?? []));
                  event.target.value = "";
                }}
              />
            </label>
            {admission && (
              <p className="error-text" role="alert">
                {t(admission)}
              </p>
            )}
            <ol className="source-uploads">
              <AnimatePresence initial={false}>
                {sources.map((source, index) => (
                  <motion.li
                    layout="position"
                    key={source.id}
                    initial={{ opacity: 0, y: reduced ? 0 : 4 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, transition: { duration: 0.08 } }}
                    transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
                  >
                    <div className="source-upload-heading">
                      <span>
                        <Icon name="file" />
                        {source.pdf.name}
                      </span>
                      <button
                        type="button"
                        className="text-button danger"
                        aria-label={t("Remove {filename}", {
                          filename: source.pdf.name,
                        })}
                        onClick={() => {
                          setSources((previous) =>
                            previous.filter((item) => item.id !== source.id),
                          );
                          setError(undefined);
                        }}
                      >
                        {t("Remove")}
                      </button>
                    </div>
                    <label>
                      {t("Source {number} title", { number: index + 1 })}
                      <input
                        name={"source_title_" + index}
                        maxLength={200}
                        required
                        value={source.title}
                        onChange={(event) => {
                          setSources((previous) =>
                            previous.map((item) =>
                              item.id === source.id
                                ? { ...item, title: event.target.value }
                                : item,
                            ),
                          );
                          setError(undefined);
                        }}
                      />
                    </label>
                  </motion.li>
                ))}
              </AnimatePresence>
            </ol>
          </fieldset>
          <fieldset disabled={busy || !canWrite}>
            <legend>{t("Review and submit")}</legend>
            <p className="intake-publication-note">{t("Saving a proposal publishes every Source title and its entire extracted text, proposed relationships and Matter reference to anyone, before confirmation. Discard cannot retract copies already read or downloaded.")}</p>
            <label className="consent">
              <input
                type="checkbox"
                required
                checked={confirmed}
                onChange={(event) => setConfirmed(event.target.checked)}
              />
              <span>
                {t(
                  "I confirm that this material is synthetic or fictional and contains no real confidential client information.",
                )}
              </span>
            </label>
            {canUseDense && (
              <label className="consent">
                <input type="checkbox" checked={experimental}
                  onChange={(event) => {
                    setExperimental(event.target.checked);
                    dense.clear();
                    setError(undefined);
                  }} />
                <span>{t("Use experimental analysis")}</span>
              </label>
            )}
          </fieldset>
          {error !== undefined && <ErrorNotice error={error} />}
          <div className="intake-footer">
            <p className="field-help" role={busy ? "status" : undefined}>
              {t(
                busy
                  ? "Keep this page open while the proposal is prepared. Do not submit again."
                  : detail?.outcome_unknown
                    ? "Your entries and selected PDFs are preserved. A retry checks for an existing reference before another analysis."
                    : "A proposal is saved only after analysis succeeds. Keep this page open during analysis.",
              )}
            </p>
            <div className="form-actions">
              <a href="/app">{t("Cancel")}</a>
              <button
                className="button primary"
                type="submit"
                disabled={
                  busy ||
                  !canWrite ||
                  !confirmed ||
                  !sources.length ||
                  !!admission ||
                  detail?.retryable === false
                }
              >
                {t(
                  busy
                    ? "Uploading and analysing…"
                    : detail?.outcome_unknown
                      ? "Check reference and retry"
                      : detail?.retryable
                        ? "Retry analysis"
                        : "Upload and analyse",
                )}
              </button>
            </div>
          </div>
        </form>
        {!busy && (
          <p className="draft-note">
            {t(
              "Your entries and PDFs stay in this tab when you visit another page. Closing or reloading the tab clears them.",
            )}
          </p>
        )}
      </div>}
      <AnimatePresence>
        {prompt && <FictionalPrompt onClose={() => setPrompt(false)} />}
      </AnimatePresence>
    </div>
  );
}
