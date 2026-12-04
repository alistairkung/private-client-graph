import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type {
  AgentDesignLabel,
  BenchmarkRoster,
  Capabilities,
  CaseMetadata,
  Preview,
  RunDraft,
  RunConfiguration,
  RunDetail,
} from "../shared/contracts";
import { Pipeline } from "../configuration/Pipeline";
import { PipelineFields } from "../configuration/Fields";
import { ReviewDialog } from "./ReviewDialog";
import { ReviewSummary } from "./ReviewSummary";
import { CasePicker } from "./CasePicker";
import { AgentDesignSelect } from "./AgentDesignSelect";
import { benchmarkConfiguration, compatibleExtractionRuns, usesLocalEmbeddingRetrieval, retainedOriginLabel, usesCompleteness, usesReflectorOrigin, usesRetainedWorkers } from "./run-configuration";
import { authorizeReviewedRun, freezeDraft, getRun, previewDraft, saveDraft } from "./api";
import "../configuration/configuration.css";

export function DraftEditor({
  id,
  draft,
  cases,
  capabilities,
  saved,
  frozen,
  saving,
  disabled = false,
  runIds = [],
  runNumbers,
  extractorRuns = [],
  benchmark,
  copyConfiguration,
  copiedDraft,
  dialog,
}: {
  id: string;
  draft: RunDraft;
  cases: CaseMetadata[];
  capabilities: Capabilities;
  saved: (draft: RunDraft) => void;
  frozen: (id: string, started: boolean) => void;
  saving: (busy: boolean) => void;
  disabled?: boolean;
  runIds?: string[];
  runNumbers?: Record<string, number>;
  extractorRuns?: RunDetail[];
  benchmark?: BenchmarkRoster | null;
  copyConfiguration?: { label: string; disabled: boolean; copy: () => void };
  copiedDraft?: RunDraft;
  dialog?: { id: string; open: boolean; close: () => void; copyError: string };
}) {
  const [configuration, setConfiguration] = useState<RunConfiguration>(
    { ...draft.configuration, agent_design_version: undefined },
  );
  const isBenchmark = !!configuration.benchmark_v4_sha256;
  const designs = capabilities.agent_designs ?? [];
  const design = designs.find(item => item.id === configuration.agent_design_id) ?? draft.agent_design ?? designs[0];
  const origins = compatibleExtractionRuns(extractorRuns, design, capabilities.live_task?.task_id, benchmark);
  const designAvailable = designs.some(item => item.id === design?.id);
  const reconciliation = usesRetainedWorkers(design);
  const localEmbeddings = usesLocalEmbeddingRetrieval(design);
  const recovery = usesReflectorOrigin(design);
  const completeness = usesCompleteness(design);
  const originLabel = retainedOriginLabel(design);
  const originMissing = (reconciliation || recovery)
    ? !origins.some(origin => origin.id === configuration.retained_run_id)
    : !configuration.retained_run_id;
  const needsOrigin = !!(isBenchmark && design?.reuse_extraction_from && originMissing);
  const needsJudgeAllowance = isBenchmark && localEmbeddings && configuration.judge_attempt_limit == null;
  const blockedByDesign = isBenchmark && (!designAvailable || needsOrigin || needsJudgeAllowance);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [freezeError, setFreezeError] = useState("");
  const [working, setBusy] = useState(false);
  const busy = working || disabled;
  const [review, setReview] = useState<"inline" | "dialog" | null>(null);
  const [casesOpen, setCasesOpen] = useState(false);
  const [state, setState] = useState("Saved");
  const revision = useRef(draft.revision);
  const persisted = useRef(draft);
  const generation = useRef(0);
  const pending = useRef<Promise<void>>(Promise.resolve());
  const lock = useRef(false);
  const freezeId = useRef(crypto.randomUUID());
  const [retry, setRetry] = useState(0);
  // Apply a copied revision before the dialog can offer review of the previous draft.
  useLayoutEffect(() => {
    if (!copiedDraft) return;
    persisted.current = copiedDraft;
    revision.current = copiedDraft.revision;
    freezeId.current = crypto.randomUUID();
    setConfiguration({ ...copiedDraft.configuration, agent_design_version: undefined });
    setPreview(null);
    setReview(null);
    setCasesOpen(false);
    setFreezeError("");
  }, [copiedDraft]);
  useEffect(() => {
    const sequence = ++generation.current;
    const controller = new AbortController();
    setPreview(null);
    setError("");
    setState("Checking draft…");
    if (blockedByDesign) {
      if (needsJudgeAllowance && !needsOrigin) {
        setState("Choose a semantic judgment allowance");
        saving(false);
        return;
      }
      setState(needsOrigin ? `Select a ${recovery ? "verified Exact-Edge v2 origin" : reconciliation ? "verified Parallel Discovery origin" : "verified extraction origin"}` : "Choose an available Agent Design");
      saving(false);
      return;
    }
    saving(true);
    const timer = setTimeout(() => {
      pending.current = pending.current
        .catch(() => {})
        .then(async () => {
          if (controller.signal.aborted) return;
          try {
            const value = await previewDraft(configuration, controller.signal);
            if (controller.signal.aborted) return;
            // Serialize writes: a previous request may have committed after its read was aborted.
            const updated =
              JSON.stringify(configuration) ===
              JSON.stringify(persisted.current.configuration)
                ? persisted.current
                : await saveDraft(id, {
                    request_id: crypto.randomUUID(),
                    expected_revision: revision.current,
                    configuration,
                  });
            persisted.current = updated;
            revision.current = updated.revision;
            if (sequence === generation.current) {
              setPreview(value);
              setState("Saved");
              saving(false);
              saved(updated);
            }
          } catch (error) {
            if (!controller.signal.aborted) {
              setError((error as Error).message);
              setState("Draft not saved");
              saving(false);
            }
          }
        });
    }, 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [configuration, id, blockedByDesign, needsJudgeAllowance, needsOrigin, reconciliation, recovery, retry]); // saved is a notification, not an input to persistence.
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (state !== "Saved") {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [state]);
  function update(changes: Partial<RunConfiguration>) {
    setReview(null);
    setPreview(null);
    setFreezeError("");
    setConfiguration((value) => ({ ...value, ...changes }));
    freezeId.current = crypto.randomUUID();
  }
  function selectDesign(selected: AgentDesignLabel, runId?: string) {
    const matching = compatibleExtractionRuns(extractorRuns, selected, capabilities.live_task?.task_id, benchmark);
    const origin = matching.find(run => run.id === (runId ?? draft.copied_from_run)) ?? matching.at(-1);
    const usesReconciliation = usesRetainedWorkers(selected);
    const settings = usesReconciliation || usesReflectorOrigin(selected) ? undefined : origin?.plan.preview.proposal;
    update({
      agent_design_id: selected.id,
      ...(usesLocalEmbeddingRetrieval(selected) ? {
        evaluation_mode: "semantic",
        judge_prompt_sha256: undefined,
        ...(selected.id === configuration.agent_design_id ? {} : { judge_attempt_limit: undefined }),
      } : {}),
      completeness_mode: usesCompleteness(selected) ? configuration.completeness_mode ?? "search" : undefined,
      completeness_input_ids: selected.id === configuration.agent_design_id ? configuration.completeness_input_ids : undefined,
      input_mode: selected.reuse_extraction_from ? "saved" : "fresh",
      invocation_cap: configuration.input_ids.length,
      retained_experiment_id: origin ? id : null,
      retained_run_id: origin?.id ?? null,
      ...(usesReconciliation ? { resolver: "none" } : {}),
      temperature: settings?.temperature ?? null,
      timeout_seconds: settings?.timeout_seconds ?? 90,
    });
  }
  async function selectInputOrigin(runId: string) {
    if (runId === "benchmark-v4" && benchmark && designs[0]) {
      update(benchmarkConfiguration(designs[0], benchmark, capabilities));
      return;
    }
    if (!runId) {
      update({
        ...(isBenchmark ? {
          benchmark_v4_sha256: null,
          evaluation_mode: undefined, judge_attempt_limit: undefined, judge_prompt_sha256: undefined,
          agent_design_id: undefined,
          completeness_mode: undefined,
          completeness_input_ids: undefined,
          extractor_version: undefined,
          input_mode: "saved",
          execution_mode: "replay",
          resolver: "none",
          invocation_cap: 0,
          task_call_cap: 0,
        } : {}),
        retained_experiment_id: null,
        retained_run_id: null,
        input_ids: cases
          .filter((item) => item.kind === "benchmark")
          .map((item) => item.id),
      });
      return;
    }
    setBusy(true);
    setError("");
    try {
      const run = await getRun(id, runId);
      if (run.benchmark_v4) throw new Error("Benchmark v4 predictions stay within Benchmark v4.");
      if (
        run.lifecycle !== "complete" ||
        run.plan?.preview.proposal.input_mode !== "fresh" ||
        run.plan.preview.proposal.resolver !== "none"
      ) {
        throw new Error("Select a completed fresh no-resolution Run.");
      }
      update({
        benchmark_v4_sha256: null,
        agent_design_id: undefined,
        extractor_version: undefined,
        retained_experiment_id: id,
        retained_run_id: runId,
        input_ids: run.observations.map((item) => item.sample_id),
        input_mode: "saved",
        extraction_samples: 1,
        resolver: "none",
        execution_mode: "replay",
        invocation_cap: 0,
        task_call_cap: 0,
      });
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function runLabel(runId: string) {
    const number = runNumbers?.[runId] ?? runIds.indexOf(runId) + 1;
    return number > 0 ? `Run ${number}` : "the retained Run";
  }

  function backToConfiguration() {
    setReview(null);
    setFreezeError("");
  }

  async function freeze() {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setFreezeError("");
    try {
      const result = await freezeDraft(id, {
        request_id: freezeId.current,
        expected_revision: revision.current,
      });
      if (unified && !localEmbeddings) {
        await authorizeReviewedRun(id, result, preview, freezeId.current);
      }
      freezeId.current = crypto.randomUUID();
      setReview(null);
      frozen(result.id, unified && !localEmbeddings);
    } catch (error) {
      setFreezeError((error as Error).message);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  const unified = preview?.evidence_call_maximum != null;
  const reviewing = review !== null && preview !== null;
  // Polling can discover the first frozen Run before the freeze request returns.
  const nextRunDialog = review === "inline" ? undefined : dialog;
  const reviewButton = <button type="button" disabled={!preview || busy || casesOpen} onClick={() => setReview(nextRunDialog ? "dialog" : "inline")}>
    Review run
  </button>;
  const reviewContent = preview && <>
    {freezeError && <p role="alert">Could not submit the Run. {freezeError}</p>}
    <ReviewSummary preview={preview} />
  </>;
  const startOnFreeze = unified && !localEmbeddings;
  const freezeButton = <button type="button" disabled={busy} onClick={() => void freeze()}>
    {working ? startOnFreeze ? "Starting…" : "Freezing…" : startOnFreeze ? "Authorize and Run" : "Freeze Run"}
  </button>;
  const freezeNote = localEmbeddings
    ? "Freeze the Run first to review its exact plan and combined approval."
    : configuration.evaluation_mode === "exact_only"
    ? "One approval covers graph generation for this exact-only diagnostic."
    : unified
    ? "One approval covers the Agent Design and canonical semantic evaluation."
    : "Freezing saves the configuration for this Run. You start execution separately.";
  const configurationFields = (
    <div className="draft-configuration" hidden={!!nextRunDialog && reviewing}>
      <label>
        Input origin
        <select
          aria-label="Input origin"
          disabled={busy || casesOpen}
          value={isBenchmark ? "benchmark-v4" : configuration.retained_run_id ?? ""}
          onChange={(event) => void selectInputOrigin(event.target.value)}
        >
          {(benchmark || isBenchmark) && <option value="benchmark-v4">PCG Benchmark v4</option>}
          <option value="">Repository case fixtures</option>
          {runIds.map((runId) => (
            <option key={runId} value={runId}>Retained extraction · {runLabel(runId)}</option>
          ))}
        </select>
      </label>
      {isBenchmark ? (
        <>
          <AgentDesignSelect designs={designs} selected={design} disabled={busy} change={identity => {
            const next = designs.find(item => item.id === identity);
            if (next) selectDesign(next);
          }} />
          <label>
            Benchmark evaluation
            <select value={localEmbeddings ? "semantic" : configuration.evaluation_mode ?? "semantic"} disabled={busy || localEmbeddings}
              onChange={event => {
                const evaluation_mode = event.target.value === "exact_only" ? "exact_only" : "semantic";
                update(evaluation_mode === "exact_only"
                  ? { evaluation_mode, judge_attempt_limit: undefined, judge_prompt_sha256: undefined }
                  : { evaluation_mode });
              }}>
              <option value="semantic">Canonical semantic evaluation</option>
              {!localEmbeddings && <option value="exact_only">Exact-only diagnostic</option>}
            </select>
          </label>
          {configuration.evaluation_mode !== "exact_only" && <label>
            Maximum semantic judgment attempts
            <input type="number" min={0} max={10000} disabled={busy} value={configuration.judge_attempt_limit ?? (localEmbeddings ? "" : 192)}
              onChange={event => update({ judge_attempt_limit: event.target.value === "" ? undefined : Number(event.target.value) })} />
          </label>}
          {designAvailable && design?.reuse_extraction_from && (origins.length > 0 ? (
            <label>
              {originLabel}
              <select value={originMissing ? "" : configuration.retained_run_id ?? ""} disabled={busy}
                onChange={event => selectDesign(design, event.target.value)}>
                {(reconciliation || recovery) && originMissing && <option value="">Choose a Run</option>}
                {origins.map(run => (
                  <option key={run.id} value={run.id}>
                    Run {runNumbers?.[run.id] ?? runIds.indexOf(run.id) + 1} · {run.agent_design?.name}
                  </option>
                ))}
              </select>
            </label>
          ) : <p>Use a compatible completed {recovery ? "Exact-Edge v2" : reconciliation ? "Parallel Discovery" : "extraction"} Run in this Experiment.</p>)}
          {completeness && <label>
            Evidence context
            <select value={configuration.completeness_mode ?? "search"} disabled={busy}
              onChange={event => update({ completeness_mode: event.target.value === "full_context" ? "full_context" : "search" })}>
              <option value="search">Shared Source search</option>
              <option value="full_context">Full frozen Sources</option>
            </select>
          </label>}
        </>
      ) : configuration.retained_run_id ? (
        <p>
          Using all {configuration.input_ids.length} retained extractions from {runLabel(configuration.retained_run_id)}.
          Source order, evidence and original provider outputs are verified before freezing.
        </p>
      ) : (
        <CasePicker
          key={copiedDraft?.revision}
          cases={cases}
          selected={configuration.input_ids}
          update={(input_ids) => update({ input_ids })}
          disabled={busy}
          onInlineOpenChange={nextRunDialog ? setCasesOpen : undefined}
        />
      )}
      {!isBenchmark && <Pipeline
        persistent
        proposal={configuration}
        capabilities={capabilities}
        update={update}
        busy={busy}
      />}
      {(isBenchmark || configuration.resolver === "none") && (
        <details className="draft-options">
          <summary>Run settings and invocation limits</summary>
          <PipelineFields
            proposal={configuration}
            capabilities={capabilities}
            update={update}
            busy={busy}
          />
        </details>
      )}
      {error && (
        <p role="alert">
          {error}{" "}
          <button onClick={() => setRetry((value) => value + 1)}>
            Retry draft save
          </button>
          <button onClick={() => window.location.reload()}>
            Reload saved draft
          </button>
        </p>
      )}
    </div>
  );

  if (nextRunDialog) {
    const close = () => {
      backToConfiguration();
      nextRunDialog.close();
    };
    return (
      <ReviewDialog
        id={nextRunDialog.id}
        className="next-run-dialog"
        open={nextRunDialog.open}
        title={reviewing ? "Review next Run" : "Next run"}
        closeLabel="Close next run"
        busy={busy}
        close={close}
        actions={reviewing ? <>
          <button type="button" className="secondary" disabled={busy} onClick={backToConfiguration}>Back</button>
          {freezeButton}
        </> : <>
          <button type="button" className="secondary" disabled={busy} onClick={close}>Close</button>
          {reviewButton}
        </>}
      >
        <div className="draft-step" hidden={reviewing}>
          <p>Configure <span>1 of 2</span></p>
          <small role="status">{disabled ? "Copying configuration…" : state}</small>
        </div>
        {!reviewing && copyConfiguration && (
          <button type="button" className="secondary copy-run-configuration" disabled={busy || casesOpen || copyConfiguration.disabled}
            onClick={copyConfiguration.copy}>
            {copyConfiguration.label}
          </button>
        )}
        {!reviewing && nextRunDialog.copyError && <p role="alert">Could not copy the Run configuration. {nextRunDialog.copyError}</p>}
        {configurationFields}
        {reviewing && <>
          <div className="draft-step"><p>Review <span>2 of 2</span></p></div>
          {reviewContent}
          <p className="frozen-notice">{freezeNote}</p>
        </>}
      </ReviewDialog>
    );
  }

  return (
    <section className="workbench-draft-panel next-run" aria-label="Next Run Draft">
      <div className="section-heading">
        <div>
          <h2>Next run</h2>
          <small role="status">{state}</small>
        </div>
        {reviewButton}
      </div>
      {configurationFields}
      {reviewing && (
        <ReviewDialog
          title="Review next Run"
          close={backToConfiguration}
          busy={busy}
          actions={<><small>{freezeNote}</small>{freezeButton}</>}
        >
          {reviewContent}
        </ReviewDialog>
      )}
    </section>
  );
}
