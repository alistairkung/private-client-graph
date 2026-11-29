import { useEffect, useRef, useState } from "react";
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
import { benchmarkConfiguration, compatibleExtractionRuns } from "./run-configuration";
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
}) {
  const [configuration, setConfiguration] = useState<RunConfiguration>(
    draft.configuration,
  );
  const isBenchmark = !!configuration.benchmark_v4_sha256;
  const designs = capabilities.agent_designs ?? [];
  const design = designs.find(item => item.id === configuration.agent_design_id) ?? draft.agent_design ?? designs[0];
  const origins = compatibleExtractionRuns(extractorRuns, design, capabilities.live_task?.task_id, benchmark);
  const designAvailable = designs.some(item => item.id === design?.id);
  const needsOrigin = !!(isBenchmark && design?.reuse_extraction_from && !configuration.retained_run_id);
  const blockedByDesign = isBenchmark && (!designAvailable || needsOrigin);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [freezeError, setFreezeError] = useState("");
  const [freezing, setBusy] = useState(false);
  const busy = freezing || disabled;
  const [review, setReview] = useState(false);
  const [state, setState] = useState("Saved");
  const revision = useRef(draft.revision);
  const persisted = useRef(draft);
  const generation = useRef(0);
  const pending = useRef<Promise<void>>(Promise.resolve());
  const lock = useRef(false);
  const freezeId = useRef(crypto.randomUUID());
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const sequence = ++generation.current;
    const controller = new AbortController();
    setPreview(null);
    setError("");
    setState("Checking draft…");
    if (blockedByDesign) {
      setState(needsOrigin ? "Select a verified extraction origin" : "Choose an available Agent Design");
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
  }, [configuration, id, blockedByDesign, needsOrigin, retry]); // saved is a notification, not an input to persistence.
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
    setReview(false);
    setPreview(null);
    setFreezeError("");
    setConfiguration((value) => ({ ...value, ...changes }));
    freezeId.current = crypto.randomUUID();
  }
  function selectDesign(selected: AgentDesignLabel, runId?: string) {
    const matching = compatibleExtractionRuns(extractorRuns, selected, capabilities.live_task?.task_id, benchmark);
    const origin = matching.find(run => run.id === (runId ?? draft.copied_from_run)) ?? matching.at(-1);
    const settings = origin?.plan.preview.proposal;
    update({
      agent_design_id: selected.id,
      input_mode: selected.reuse_extraction_from ? "saved" : "fresh",
      retained_experiment_id: origin ? id : null,
      retained_run_id: origin?.id ?? null,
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
          agent_design_id: undefined,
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
  return (
    <section className="next-run" aria-label="Next Run Draft">
      <div className="section-heading">
        <div>
          <h2>Next run</h2>
          <small role="status">{state}</small>
        </div>
        <button disabled={!preview || busy} onClick={() => setReview(true)}>
          Run
        </button>
      </div>
      <label>
        Input origin
        <select
          aria-label="Input origin"
          disabled={busy}
          value={isBenchmark ? "benchmark-v4" : configuration.retained_run_id ?? ""}
          onChange={(event) => void selectInputOrigin(event.target.value)}
        >
          {(benchmark || isBenchmark) && <option value="benchmark-v4">PCG Benchmark v4</option>}
          <option value="">Repository case fixtures</option>
          {runIds.map((runId) => (
            <option key={runId} value={runId}>Retained extraction — {runId}</option>
          ))}
        </select>
      </label>
      {isBenchmark ? (
        <>
          <AgentDesignSelect designs={designs} selected={design} disabled={busy} change={identity => {
            const next = designs.find(item => item.id === identity);
            if (next) selectDesign(next);
          }} />
          {designAvailable && design?.reuse_extraction_from && (origins.length > 0 ? (
            <label>
              Verified extraction origin
              <select value={configuration.retained_run_id ?? ""} disabled={busy}
                onChange={event => selectDesign(design, event.target.value)}>
                {origins.map(run => (
                  <option key={run.id} value={run.id}>
                    Run {runNumbers?.[run.id] ?? runIds.indexOf(run.id) + 1} · {run.agent_design?.name}
                  </option>
                ))}
              </select>
            </label>
          ) : <p>Use a compatible completed extraction Run in this Experiment.</p>)}
        </>
      ) : configuration.retained_run_id ? (
        <p>
          Using all {configuration.input_ids.length} retained extractions from Run {configuration.retained_run_id}.
          Source order, evidence and original provider outputs are verified before freezing.
        </p>
      ) : (
        <CasePicker
          cases={cases}
          selected={configuration.input_ids}
          update={(input_ids) => update({ input_ids })}
          disabled={busy}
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
      {freezeError && <p role="alert">Could not freeze the Run. {freezeError} Review the draft and use Run to try again.</p>}
      {review && preview && (
        <ReviewDialog
          title="Review next Run"
          close={() => setReview(false)}
          busy={busy}
          actions={
            <>
              <small>
                Freezing preserves this configuration. It does not start
                execution.
              </small>
              <button
                disabled={busy}
                onClick={async () => {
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
                    setReview(false);
                    frozen(result.id);
                  } catch (error) {
                    setFreezeError((error as Error).message);
                    setReview(false);
                  } finally {
                    lock.current = false;
                    setBusy(false);
                  }
                }}
              >
                {busy ? "Freezing…" : "Freeze Run"}
              </button>
            </>
          }
        >
          <ReviewSummary preview={preview} />
        </ReviewDialog>
      )}
    </section>
  );
}
