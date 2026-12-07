import { useEffect, useState } from "react";
import type { ResearchEvent, Resources } from "./campaigns";
import type { ArchiveEntry, LiveCampaign } from "./live-contract";

type EventCopy = Omit<ResearchEvent, "at">;

const copy = {
  baseline: { role: "evaluator", kind: "baseline", title: "Independent baseline recorded", detail: "The campaign has a retained baseline Evaluation." },
  finding: { role: "analyst", kind: "finding", title: "Analyst hands off research findings", detail: "The harness accepted a structured analysis for intervention design.", to: "designer" },
  proposal: { role: "designer", kind: "proposal", title: "Designer submits an intervention", detail: "The proposed treatment is available for the Coordinator’s readiness decision.", to: "coordinator" },
  inquiry: { role: "coordinator", kind: "inquiry", title: "Coordinator requests an architectural inquiry", detail: "The request is scoped to inspecting the incumbent architecture.", to: "coding" },
  inquiry_result: { role: "coding", kind: "response", title: "Architectural inquiry closes", detail: "The coding harness recorded the inquiry’s disposition.", to: "coordinator" },
  revision: { role: "coordinator", kind: "revision", title: "Specification revision recorded", detail: "A structured revision or revision handoff was accepted.", to: "designer" },
  clarification: { role: "designer", kind: "question", title: "Designer asks for clarification", detail: "The research journal records a bounded evidence clarification request.", to: "analyst" },
  rfi: { role: "coding", kind: "rfi", title: "Coding raises a request for information", detail: "An implementation question was linked to the scientific commitment.", to: "coordinator" },
  rfi_resolved: { role: "coordinator", kind: "response", title: "Request for information resolved", detail: "The research team recorded a disposition that allows work to continue.", to: "coding" },
  rfi_unresolved: { role: "coordinator", kind: "blocker", title: "Request for information remains unresolved", detail: "The retained resolution did not clear the specification question.", to: "coding" },
  commitment: { role: "coordinator", kind: "commitment", title: "Scientific commitment sealed", detail: "The intervention and its precommitted experimental criteria are recorded.", to: "coding" },
  coding_started: { role: "coding", kind: "implementation", title: "Implementation request recorded", detail: "The coding harness received the committed intervention." },
  coding_sealed: { role: "coding", kind: "implementation", title: "Coding attempt sealed", detail: "The harness recorded the finished attempt. Independent admission is a separate decision.", to: "evaluator" },
  admitted: { role: "evaluator", kind: "admission", title: "Candidate passed independent admission", detail: "A separate trusted check accepted the implementation.", to: "coordinator" },
  rejected: { role: "evaluator", kind: "admission", title: "An implementation or review did not pass", detail: "The journal records a failed implementation check or a fidelity review that did not establish approval.", to: "coordinator" },
  paired: { role: "evaluator", kind: "evaluation", title: "Paired Evaluation recorded", detail: "The round retained a scientific comparison under its original protocol.", to: "coordinator" },
  recovery: { role: "coding", kind: "recovery", title: "Bounded correction requested", detail: "A separate coding attempt was opened under the original commitment." },
  blocked: { role: "coordinator", kind: "blocker", title: "Research request did not complete", detail: "This request ended without an accepted handoff." },
  request_timed_out: { role: "coordinator", kind: "blocker", title: "Provider request timed out", detail: "The provider receipt records a timeout for this request." },
  request_timed_out_recovery: { role: "coordinator", kind: "blocker", title: "Provider request timed out — recovery initiated.", detail: "The receipt records a timeout and the next research request explicitly enters handoff recovery." },
  request_unavailable: { role: "coordinator", kind: "blocker", title: "Provider request did not complete", detail: "The execution record contains no usable provider response for this request." },
  request_unavailable_recovery: { role: "coordinator", kind: "blocker", title: "Provider request did not complete — recovery initiated.", detail: "The next research request explicitly enters handoff recovery." },
  handoff_recovering: { role: "coordinator", kind: "recovery", title: "Handoff recovery in progress", detail: "The research request is marked as a recovery attempt." },
  handoff_completed: { role: "coordinator", kind: "response", title: "Handoff completed", detail: "The execution journal accepted the role’s handoff." },
  recovery_exhausted: { role: "coordinator", kind: "blocker", title: "Recovery exhausted", detail: "The research phase recorded that it had exhausted its execution and correction allowance." },
  untested: { role: "coordinator", kind: "decision", title: "Intervention remains untested", detail: "This closure registered no usable treatment experiment." },
  disconfirmed: { role: "coordinator", kind: "decision", title: "Hypothesis disconfirmed", detail: "The recorded experimental disposition disconfirmed the original hypothesis." },
  inconclusive: { role: "coordinator", kind: "decision", title: "Experiment inconclusive", detail: "The recorded experimental disposition did not settle the hypothesis." },
  supported: { role: "coordinator", kind: "decision", title: "Hypothesis supported", detail: "The recorded experiment met the hypothesis-support criteria. Promotion is a separate decision." },
  promoted: { role: "coordinator", kind: "decision", title: "Incumbent replaced", detail: "A retained promotion records the candidate as the provisional development incumbent." },
  closed: { role: "coordinator", kind: "decision", title: "Campaign terminated", detail: "The campaign journal records a terminal disposition." },
} satisfies Record<string, EventCopy>;

export const activityLabels = {
  recovering_handoff: "Recovering handoff",
  handoff_completed: "Handoff completed",
  recovery_exhausted: "Recovery exhausted",
} as const;

export type LiveSnapshot = {
  observed_at: string;
  state: "open" | "closed";
  resources: Resources;
  campaign?: LiveCampaign | null;
  execution?: { activity: keyof typeof activityLabels | null; request_in_flight: boolean } | null;
  events: { code: keyof typeof copy; at: string }[];
};

export function liveEvents(snapshot: LiveSnapshot): ResearchEvent[] {
  return snapshot.events.flatMap(({ code, at }) => Object.hasOwn(copy, code) ? [{ ...copy[code], at }] : []);
}

export function freshness(snapshot: LiveSnapshot | null, now: number, connection: "waiting" | "connected" | "failed") {
  if (!snapshot) return connection === "failed" ? "Telemetry unavailable" : "Waiting for telemetry";
  if (snapshot.state === "closed") return "Campaign terminated";
  if (connection !== "connected" || now - Date.parse(snapshot.observed_at) > 60_000) return "Telemetry stale";
  return "Running";
}

export function useLiveObservatory(archiveId?: string) {
  const [snapshot, setSnapshot] = useState<LiveSnapshot | null>(null);
  const [connection, setConnection] = useState<"waiting" | "connected" | "failed">("waiting");
  const [now, setNow] = useState(Date.now);

  useEffect(() => {
    const endpoint = archiveId ? `/api/observatory/archive/${archiveId}` : "/api/observatory/live";
    const abort = new AbortController();
    let next: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const response = await fetch(endpoint, { cache: "no-store", signal: abort.signal });
        if (!response.ok) throw new Error("Telemetry unavailable");
        const value = response.status === 204 ? null : await response.json() as LiveSnapshot;
        if (abort.signal.aborted) return;
        if (value) setSnapshot(value);
        setConnection(value ? "connected" : "waiting");
      } catch {
        if (!abort.signal.aborted) setConnection("failed");
      } finally {
        if (!abort.signal.aborted && !archiveId) next = setTimeout(() => void poll(), 5_000);
      }
    }
    void poll();
    const clock = archiveId ? undefined : setInterval(() => setNow(Date.now()), 5_000);
    return () => {
      abort.abort();
      clearTimeout(next);
      clearInterval(clock);
    };
  }, [archiveId]);

  return { snapshot, status: archiveId && snapshot ? "Recorded campaign" : freshness(snapshot, now, connection) };
}

export function usePublicArchives() {
  const [archives, setArchives] = useState<ArchiveEntry[]>([]);
  useEffect(() => {
    const abort = new AbortController();
    void fetch("/api/observatory/archive", { cache: "no-store", signal: abort.signal })
      .then(async response => {
        if (!response.ok || abort.signal.aborted) return;
        const list: unknown = await response.json();
        if (Array.isArray(list) && !abort.signal.aborted) setArchives(list);
      })
      .catch(() => undefined);
    return () => abort.abort();
  }, []);
  return archives;
}
