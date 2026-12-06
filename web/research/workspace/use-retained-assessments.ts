import { useCallback, useEffect, useRef, useState } from "react";
import type { RunDetail, SemanticRunSummary } from "../shared/contracts";
import { getEvaluationSummary } from "./api";
import { awaitingRunScores, hasUnifiedEvaluation } from "./benchmark-metrics";

export type AssessmentRead = {
  summary?: SemanticRunSummary;
  error?: string;
  loading?: boolean;
  lifecycle?: string;
};

export function useRetainedAssessments(runs: RunDetail[]) {
  const readable = runs.filter(run => run.benchmark_v4?.state === "complete");
  const completed = readable.map(run => run.id).join(" ");
  const lifecycle = readable.map(run => run.lifecycle).join(" ");
  const active = readable.find(run => hasUnifiedEvaluation(run) && awaitingRunScores(run.lifecycle))?.id;
  const [reads, setReads] = useState(new Map<string, AssessmentRead>());
  const lifecycles = useRef(new Map<string, string>());
  lifecycles.current = new Map(readable.map(run => [run.id, run.lifecycle]));
  const inFlight = useRef(new Map<string, AbortController>());
  const requestedLifecycles = useRef(new Map<string, string | undefined>());
  const refresh = useCallback((id: string) => {
    inFlight.current.get(id)?.abort();
    const controller = new AbortController();
    const startedAtLifecycle = lifecycles.current.get(id);
    inFlight.current.set(id, controller);
    requestedLifecycles.current.set(id, startedAtLifecycle);
    function update(read: AssessmentRead) {
      setReads(previous => {
        const retained = previous.get(id);
        const summary = retained?.lifecycle === startedAtLifecycle ? retained?.summary : undefined;
        return new Map(previous).set(id, { summary, ...read, lifecycle: startedAtLifecycle });
      });
    }

    update({ loading: true });
    void getEvaluationSummary(id, controller.signal).then(summary => {
      if (controller.signal.aborted) return;
      if (summary.run_id !== id) throw new Error("Evaluation response did not match the Run.");
      update({ summary });
    }).catch(reason => {
      if (!controller.signal.aborted)
        update({ error: reason instanceof Error ? reason.message : "Evaluation read failed." });
    }).finally(() => {
      if (inFlight.current.get(id) === controller) inFlight.current.delete(id);
    });
  }, []);

  const refreshAll = useCallback(() => {
    if (completed) completed.split(" ").forEach(refresh);
  }, [completed, refresh]);

  useEffect(() => {
    const requested = requestedLifecycles.current;
    for (const id of requested.keys()) {
      if (lifecycles.current.has(id)) continue;
      inFlight.current.get(id)?.abort();
      inFlight.current.delete(id);
      requested.delete(id);
    }
    for (const [id, current] of lifecycles.current) {
      if (current !== requested.get(id)) refresh(id);
    }
  }, [completed, lifecycle, refresh]);

  useEffect(() => {
    const requests = inFlight.current;
    const requested = requestedLifecycles.current;
    return () => {
      requests.forEach(controller => controller.abort());
      requests.clear();
      requested.clear();
    };
  }, []);

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => {
      if (!inFlight.current.has(active)) refresh(active);
    }, 2000);
    return () => clearInterval(timer);
  }, [active, refresh]);

  const currentReads = new Map(readable.flatMap(run => {
    const read = reads.get(run.id);
    return read?.lifecycle === run.lifecycle ? [[run.id, read] as const] : [];
  }));
  return { reads: currentReads, refresh, refreshAll };
}
