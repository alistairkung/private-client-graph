import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type {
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
import { freezeDraft, getRun, previewDraft, saveDraft } from "./api";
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
  frozen: (id: string) => void;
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
    draft.configuration,
  );
  const isBenchmark = !!configuration.benchmark_v4_sha256;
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
    setConfiguration(copiedDraft.configuration);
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
  }, [configuration, id, retry]); // saved is a notification, not an input to persistence.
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
  function selectBenchmarkExtractor(runId: string) {
    const origin = extractorRuns.find((run) => run.id === runId);
    if (!origin) {
      update({ input_mode: "fresh", resolver: "none", retained_experiment_id: null, retained_run_id: null });
      return;
    }
    const { extractor_version, model, temperature, timeout_seconds } = origin.plan.preview.proposal;
    update({
      input_mode: "saved", resolver: "generative", retained_experiment_id: id, retained_run_id: origin.id,
      extractor_version, model, temperature, timeout_seconds,
    });
  }
  const preferredOrigin = extractorRuns.find((run) => run.id === draft.copied_from_run) ?? extractorRuns.at(-1);
  async function selectInputOrigin(runId: string) {
    if (runId === "benchmark-v4" && benchmark) {
      update({
        benchmark_v4_sha256: benchmark.sha256,
        input_ids: benchmark.inputs.map((item) => item.sample_id),
        retained_experiment_id: null,
        retained_run_id: null,
        input_mode: "fresh",
        execution_mode: "live",
        resolver: "none",
        extraction_samples: 1,
        resolver_repetitions: 1,
        invocation_cap: benchmark.definition.input_count,
        task_call_cap: Math.max(benchmark.definition.input_count, capabilities.live_task?.cap ?? 0),
      });
      return;
    }
    if (!runId) {
      update({
        ...(isBenchmark ? {
          benchmark_v4_sha256: null,
          extractor_version: undefined,
          input_mode: "saved",
          execution_mode: "replay",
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
      freezeId.current = crypto.randomUUID();
      setReview(null);
      frozen(result.id);
    } catch (error) {
      setFreezeError((error as Error).message);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  const reviewing = review !== null && preview !== null;
  // Polling can discover the first frozen Run before the freeze request returns.
  const nextRunDialog = review === "inline" ? undefined : dialog;
  const reviewButton = <button type="button" disabled={!preview || busy || casesOpen} onClick={() => setReview(nextRunDialog ? "dialog" : "inline")}>
    Review run
  </button>;
  const reviewContent = preview && <>
    {freezeError && <p role="alert">Could not freeze the Run. {freezeError}</p>}
    <ReviewSummary preview={preview} />
  </>;
  const freezeButton = <button type="button" disabled={busy} onClick={() => void freeze()}>
    {working ? "Freezing…" : "Freeze Run"}
  </button>;
  const freezeNote = "Freezing saves the configuration for this Run. You start execution separately.";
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
          <label>
            Benchmark v4 resolver
            <select value={configuration.resolver} disabled={busy} onChange={(event) =>
              selectBenchmarkExtractor(event.target.value === "generative" ? preferredOrigin?.id ?? "" : "")}>
              <option value="none">Extractor only</option>
              <option value="generative" disabled={!preferredOrigin}>Generative Resolver</option>
            </select>
          </label>
          {configuration.resolver === "generative" ? (
            <>
              <label>
                Verified extraction origin
                <select value={configuration.retained_run_id ?? ""} disabled={busy}
                  onChange={(event) => selectBenchmarkExtractor(event.target.value)}>
                  {extractorRuns.map((run) => <option key={run.id} value={run.id}>{runLabel(run.id)}</option>)}
                </select>
              </label>
              <p>Reuses the original candidates across all 35 frozen inputs. One alias-resolution attempt per usable extraction.</p>
            </>
          ) : (
            <>
              <label>
                Extractor version
                <select value={configuration.extractor_version ?? "v1"} disabled={busy}
                  onChange={(event) => update({ extractor_version: event.target.value === "v2" ? "v2" : "v1" })}>
                  <option value="v1">Extractor v1</option>
                  <option value="v2">Extractor v2</option>
                </select>
              </label>
              <p>35 frozen evaluation inputs · One fresh full-context extraction per input.</p>
            </>
          )}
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
