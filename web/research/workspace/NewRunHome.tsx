import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { BenchmarkRoster, Capabilities, Preview, RunDraft, WorkspaceDetail, WorkspaceHistoryItem } from "../shared/contracts";
import { ReadState } from "../shared/presentation";
import { useRead } from "../shared/useRead";
import { authorizeReviewedRun, createWorkspace, freezeDraft, getCases, getRuns, getWorkspace, previewDraft, saveDraft } from "./api";
import { CasePicker } from "./CasePicker";
import { ReviewDialog } from "./ReviewDialog";
import { ReviewSummary } from "./ReviewSummary";
import {
  benchmarkConfiguration, compatibleExtractionRuns, DEFAULT_JUDGE_ATTEMPTS, fixtureConfiguration, usesLocalEmbeddingRetrieval, retainedOriginLabel, usesCompleteness, usesReflectorOrigin, usesRetainedWorkers,
} from "./run-configuration";
import { AgentDesignSelect } from "./AgentDesignSelect";

const newExperiment = "new";

type PendingRun = {
  preview: Preview;
  name: string;
  workspace?: WorkspaceDetail;
  savedDraft?: RunDraft;
  createId: string;
  saveId: string;
  freezeId: string;
  approvalId: string;
};

async function freezeReviewedRun(review: PendingRun) {
  // Keep successful steps and command IDs so retrying a partial submission resumes it.
  const workspace = review.workspace ??= await createWorkspace({
    name: review.name,
    hypothesis: null,
    description: null,
    request_id: review.createId,
  });
  const draft = review.savedDraft ??= await saveDraft(workspace.id, {
    expected_revision: workspace.draft.revision,
    configuration: review.preview.proposal,
    request_id: review.saveId,
  });
  const run = await freezeDraft(workspace.id, {
    expected_revision: draft.revision,
    request_id: review.freezeId,
  });
  if (review.preview.evidence_call_maximum != null && !usesLocalEmbeddingRetrieval(review.preview.agent_design)) {
    await authorizeReviewedRun(workspace.id, run, review.preview, review.approvalId);
  }
  return { experimentId: workspace.id, runId: run.id };
}

export function NewRunHome({
  items, initialExperiment, benchmark, benchmarkLoading, capabilities, saving, frozen,
}: {
  items: WorkspaceHistoryItem[];
  initialExperiment: string | null;
  benchmark?: BenchmarkRoster | null;
  benchmarkLoading: boolean;
  capabilities: Capabilities;
  saving: (busy: boolean) => void;
  frozen: (experimentId: string, runId: string) => void;
}) {
  const writable = items.filter(item => item.integrity === "verified" && !item.read_only_import).reverse();
  const [experiment, setExperiment] = useState(
    writable.find(item => item.id === initialExperiment)?.id ?? writable[0]?.id ?? newExperiment,
  );
  const [name, setName] = useState("");
  const [createdWorkspace, setCreatedWorkspace] = useState<WorkspaceDetail>();
  const [inputOrigin, setInputOrigin] = useState<"benchmark" | "fixtures">();
  const [designId, setDesignId] = useState<string>();
  const [retainedId, setRetainedId] = useState("");
  const [caseSelection, setCaseSelection] = useState<string[]>();
  const [review, setReview] = useState<PendingRun>();
  const [busy, setBusy] = useState<"preview" | "freeze">();
  const [error, setError] = useState("");
  const [freezeError, setFreezeError] = useState("");
  const lock = useRef(false);
  const mounted = useRef(false);
  const nameInput = useRef<HTMLInputElement>(null);
  const reviewButton = useRef<HTMLButtonElement>(null);
  const headingId = useId();
  const creating = experiment === newExperiment;
  const designs = capabilities.agent_designs ?? [];
  const canUseBenchmark = !!benchmark && capabilities.live_enabled && designs.length > 0;
  const usingBenchmark = canUseBenchmark && inputOrigin !== "fixtures";
  const design = designId ? designs.find(item => item.id === designId) : designs[0];
  const reconciliation = usesRetainedWorkers(design);
  const recovery = usesReflectorOrigin(design);
  const completeness = usesCompleteness(design);
  const localEmbeddings = usesLocalEmbeddingRetrieval(design);
  const [judgeAttempts, setJudgeAttempts] = useState<number>();
  const [completenessMode, setCompletenessMode] = useState<"search" | "full_context">("search");
  const originType = recovery ? "Exact-Edge v2 Run" : reconciliation ? "Parallel Discovery Run" : "verified extraction";
  const needsCases = !usingBenchmark && (!benchmarkLoading || !capabilities.live_enabled || inputOrigin === "fixtures");
  const loadWorkspace = useCallback(
    (signal: AbortSignal) => experiment === newExperiment ? Promise.resolve(null) : getWorkspace(experiment, signal),
    [experiment],
  );
  const target = useRead(loadWorkspace);
  const workspace = target.data?.id === experiment ? target.data : undefined;
  const loadRuns = useCallback(
    (signal: AbortSignal) => canUseBenchmark && workspace?.run_ids.length
      ? getRuns(experiment, signal).then(runs => ({ experiment, runs }))
      : Promise.resolve(null),
    [canUseBenchmark, experiment, workspace],
  );
  const retained = useRead(loadRuns);
  const taskId = capabilities.live_task?.task_id;
  const extractors = usingBenchmark && retained.data?.experiment === experiment
    ? compatibleExtractionRuns(retained.data.runs, design, taskId, benchmark)
    : [];
  const origin = extractors.find(run => run.id === retainedId) ?? extractors.at(-1);
  const cases = useRead(useCallback(
    (signal: AbortSignal) => needsCases ? getCases(signal) : Promise.resolve(null),
    [needsCases],
  ));
  const caseIds = caseSelection ?? cases.data?.filter(item => item.kind === "benchmark").map(item => item.id) ?? [];
  const benchmarkReady = benchmark && design && (!design.reuse_extraction_from || origin);
  const configuration = usingBenchmark
    ? benchmarkReady ? {
      ...benchmarkConfiguration(design, benchmark, capabilities, origin),
      ...(completeness ? { completeness_mode: completenessMode } : {}),
      ...(localEmbeddings ? { evaluation_mode: "semantic" as const, judge_attempt_limit: judgeAttempts ?? DEFAULT_JUDGE_ATTEMPTS } : {}),
    } : null
    : caseIds.length ? fixtureConfiguration(caseIds) : null;
  const pendingBenchmark = benchmarkLoading && capabilities.live_enabled && inputOrigin === undefined;
  const canReview = !!configuration && !pendingBenchmark && (creating ? !!name.trim() : workspace?.read_only_import === false);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      saving(false);
    };
  }, [saving]);

  useEffect(() => {
    if (busy !== "freeze") return;
    function warn(event: BeforeUnloadEvent) { event.preventDefault(); }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [busy]);

  function chooseExperiment(id: string) {
    setExperiment(id);
    setRetainedId("");
    setError("");
    if (id === newExperiment) requestAnimationFrame(() => nameInput.current?.focus());
  }

  async function reviewRun() {
    if (lock.current || !canReview || !configuration) return;
    lock.current = true;
    setBusy("preview");
    setError("");
    try {
      const preview = await previewDraft(configuration);
      if (!mounted.current) return;
      setReview({
        preview,
        name: workspace?.name ?? name.trim(),
        workspace,
        createId: crypto.randomUUID(),
        saveId: crypto.randomUUID(),
        freezeId: crypto.randomUUID(),
        approvalId: crypto.randomUUID(),
      });
    } catch (reason) {
      if (mounted.current) setError((reason as Error).message);
    } finally {
      lock.current = false;
      if (mounted.current) setBusy(undefined);
    }
  }

  function closeReview() {
    setReview(undefined);
    if (creating && review?.workspace) {
      setCreatedWorkspace(review.workspace);
      setExperiment(review.workspace.id);
    } else if (freezeError) {
      target.retry();
    }
    setFreezeError("");
    requestAnimationFrame(() => reviewButton.current?.focus());
  }

  async function freezeRun() {
    if (lock.current || !review) return;
    lock.current = true;
    setBusy("freeze");
    saving(true);
    setFreezeError("");
    try {
      const result = await freezeReviewedRun(review);
      if (mounted.current) frozen(result.experimentId, result.runId);
    } catch (reason) {
      if (mounted.current) setFreezeError((reason as Error).message);
    } finally {
      lock.current = false;
      if (mounted.current) {
        setBusy(undefined);
        saving(false);
      }
    }
  }

  function runLabel(id: string) {
    const number = workspace?.run_numbers?.[id] ?? (workspace?.run_ids.indexOf(id) ?? -1) + 1;
    return `Run ${number}`;
  }

  const description = pendingBenchmark ? "Checking benchmark availability…"
    : !usingBenchmark ? caseIds.length ? `${caseIds.length} benchmark inputs · Saved replay` : ""
    : design?.reuse_extraction_from && !origin
      ? `Select an Experiment with a compatible ${originType}.`
    : `${benchmark.definition.input_count} frozen inputs`;
  return (
    <div className="workbench-home-theme">
      <section className="new-run-home" aria-labelledby={headingId}>
        <h1 id={headingId}>New run</h1>
        <form className="new-run-form" aria-label="New run setup" aria-busy={!!busy}
          onSubmit={event => { event.preventDefault(); void reviewRun(); }}>
          <fieldset className="new-run-fields" disabled={!!busy}>
            <label>Experiment
              <select value={experiment} onChange={event => chooseExperiment(event.target.value)}>
                {writable.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
                {createdWorkspace && !writable.some(item => item.id === createdWorkspace.id) && (
                  <option value={createdWorkspace.id}>{createdWorkspace.name}</option>
                )}
                <option value={newExperiment}>New experiment…</option>
              </select>
            </label>
            {creating && <label>Experiment name
              <input ref={nameInput} value={name} required maxLength={200} onChange={event => setName(event.target.value)} />
            </label>}
            <label>Input origin
              <select value={usingBenchmark ? "benchmark" : "fixtures"} onChange={event => {
                setInputOrigin(event.target.value === "benchmark" ? "benchmark" : "fixtures");
                setError("");
              }}>
                {canUseBenchmark && <option value="benchmark">PCG Benchmark v4</option>}
                <option value="fixtures">Repository case fixtures</option>
              </select>
            </label>
            {usingBenchmark && <AgentDesignSelect designs={designs} selected={design} change={id => {
              setDesignId(id);
              setJudgeAttempts(undefined);
              setRetainedId("");
              setError("");
            }} />}
            {usingBenchmark && design?.reuse_extraction_from && extractors.length > 0 && <label>
              {retainedOriginLabel(design)}
              <select value={origin?.id ?? ""} onChange={event => setRetainedId(event.target.value)}>
                {extractors.map(run => <option key={run.id} value={run.id}>{runLabel(run.id)} · {run.agent_design?.name}</option>)}
              </select>
            </label>}
            {usingBenchmark && localEmbeddings && <label>
              Maximum semantic judgment attempts
              <input type="number" min={0} max={10000} value={judgeAttempts ?? DEFAULT_JUDGE_ATTEMPTS}
                onChange={event => setJudgeAttempts(event.target.value === "" ? undefined : Number(event.target.value))} />
            </label>}
            {usingBenchmark && completeness && <label>
              Evidence context
              <select value={completenessMode} onChange={event => setCompletenessMode(
                event.target.value === "full_context" ? "full_context" : "search")}>
                <option value="search">Shared Source search</option>
                <option value="full_context">Full frozen Sources</option>
              </select>
            </label>}
            {description && <p className="new-run-note">{description}</p>}
            {!usingBenchmark && <details className="new-run-settings">
              <summary>Advanced settings</summary>
              {cases.data ? <CasePicker cases={cases.data} selected={caseIds} update={setCaseSelection} disabled={!!busy} />
                : <span>Reading benchmark cases…</span>}
            </details>}
            {!creating && !workspace && !target.error && <p role="status">Reading experiment…</p>}
            {target.error && <ReadState error={target.error} retry={target.retry} />}
            {retained.error && <p role="status">Could not check for {recovery || reconciliation ? `verified ${originType}s` : "verified extractions"}.{" "}
              <button type="button" className="secondary" onClick={retained.retry}>Retry</button></p>}
            {!usingBenchmark && cases.error && <ReadState error={cases.error} retry={cases.retry} />}
            {error && <p role="alert">{error}</p>}
          </fieldset>
          <div className="new-run-actions">
            <p>Review before confirming execution.</p>
            <button className="new-run-primary" type="submit" ref={reviewButton} disabled={!!busy || !canReview}>
              {busy === "preview" ? "Preparing review…" : "Review run"}
              <span className="new-run-arrow" aria-hidden="true" />
            </button>
          </div>
        </form>
      </section>
      {review && <ReviewDialog title="Review run" close={closeReview} busy={busy === "freeze"} actions={<>
        <button type="button" className="secondary" disabled={busy === "freeze"} onClick={closeReview}>Back to setup</button>
        <button type="button" disabled={busy === "freeze"} onClick={() => void freezeRun()}>
          {review.preview.evidence_call_maximum != null && !usesLocalEmbeddingRetrieval(review.preview.agent_design)
            ? busy === "freeze" ? "Starting…" : "Authorize and Run"
            : busy === "freeze" ? "Freezing…" : "Freeze Run"}
        </button>
      </>}>
        <p>Experiment · {review.name}</p>
        <p>{review.preview.evidence_call_maximum != null && !usesLocalEmbeddingRetrieval(review.preview.agent_design)
          ? "One approval covers the Agent Design and the evidence assessment."
          : "Freezing saves the configuration. Start execution separately."}</p>
        {freezeError && <p role="alert">{freezeError}</p>}
        <ReviewSummary preview={review.preview} />
      </ReviewDialog>}
    </div>
  );
}
