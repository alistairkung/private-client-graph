import { useCallback, useEffect, useRef, useState } from "react";
import type { SemanticRunSummary } from "../shared/contracts";
import { getEvaluationSummary } from "./api";

export type AssessmentRead = {
  summary?: SemanticRunSummary;
  error?: string;
  loading?: boolean;
};

export function useRetainedAssessments(completed: string, lifecycle: string) {
  const [reads, setReads] = useState(new Map<string, AssessmentRead>());
  const inFlight = useRef(new Map<string, AbortController>());
  const refresh = useCallback((id: string) => {
    inFlight.current.get(id)?.abort();
    const controller = new AbortController();
    inFlight.current.set(id, controller);
    function update(read: AssessmentRead) {
      setReads(previous => new Map(previous).set(id, { summary: previous.get(id)?.summary, ...read }));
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
    refreshAll();
    const requests = inFlight.current;
    return () => {
      requests.forEach(controller => controller.abort());
      requests.clear();
    };
  }, [refreshAll, lifecycle]);

  return { reads, refresh, refreshAll };
}
