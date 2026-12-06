import type { RunDetail, RunStatus } from "../shared/contracts";
import { progress } from "../configuration/api";
import { getRun } from "./api";
import { usesRetrieval } from "./run-configuration";

export function reconcileRuns(
  previous: RunDetail[],
  runIds: string[],
  reads: ReadonlyMap<string, PromiseSettledResult<RunDetail | undefined>>,
) {
  const retained = new Map(previous.map(run => [run.id, run]));
  const next = runIds.flatMap(id => {
    const old = retained.get(id);
    const read = reads.get(id);
    if (read?.status === "fulfilled" && read.value) return [old ? retainUnchanged(old, read.value) : read.value];
    return old ? [old] : [];
  });
  return next.length === previous.length && next.every((run, index) => run === previous[index])
    ? previous
    : next;
}

export function runsToRead(
  runIds: string[],
  previous: RunDetail[],
  failed: ReadonlySet<string>,
  active: string | null,
  refreshAll: boolean,
) {
  const known = new Map(previous.map(run => [run.id, run.lifecycle]));
  return runIds.filter(id => refreshAll || id === active || failed.has(id) || known.get(id) !== "complete");
}

export async function readActiveRun(
  workspace: string, id: string, retained: RunDetail | undefined, signal: AbortSignal,
  showProgress: (status?: RunStatus) => void,
): Promise<RunDetail | undefined> {
  async function readProgress() {
    const status = await progress(id, signal).catch(() => undefined);
    const active = status?.plan.id === id && status.active_plan_id === id ? status : undefined;
    if (!signal.aborted) showProgress(active);
    return active;
  }

  // Full retrieval verification takes a shared lock that can interrupt the
  // handoff to judging. Observe the worker directly until it releases the slot.
  const retrieval = usesRetrieval(retained?.agent_design);
  if (!retained || retrieval) {
    const status = await readProgress();
    if (retrieval || usesRetrieval(status?.plan.preview.agent_design) || signal.aborted) return;
  }

  try {
    const detail = await getRun(workspace, id, signal);
    if (!signal.aborted) showProgress(undefined);
    return detail;
  } catch (error) {
    if (!signal.aborted && await readProgress()) return;
    throw error;
  }
}

function retainUnchanged(previous: RunDetail, next: RunDetail): RunDetail {
  if (previous.artifact_digest && previous.artifact_digest === next.artifact_digest &&
    previous.lifecycle === next.lifecycle && previous.can_archive === next.can_archive &&
    JSON.stringify(previous.reference_cost) === JSON.stringify(next.reference_cost)) return previous;

  // A new attempt changes the Run digest even when the inspected observation is
  // unchanged. Keep its graph inputs stable so the layout does not recompute.
  const oldObservations = new Map(previous.observations.map(item => [item.id, item]));
  const observations = next.observations.map(item => {
    const old = oldObservations.get(item.id);
    return old && old.status === item.status && JSON.stringify(old) === JSON.stringify(item) ? old : item;
  });
  return { ...next, observations };
}
