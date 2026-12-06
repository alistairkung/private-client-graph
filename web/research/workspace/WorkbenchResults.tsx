import type { ReactNode, Ref } from "react";
import type { RunDetail, WorkspaceDetail } from "../shared/contracts";
import type { EvaluationScope } from "./EvaluationControls";
import { RunChart } from "./RunChart";
import { RunInspection } from "./RunInspection";
import { scorePublication } from "./benchmark-metrics";
import type { useRetainedAssessments } from "./use-retained-assessments";

export const workbenchRunNumber = (workspace: WorkspaceDetail, runId: string) =>
  workspace.run_numbers?.[runId] ?? workspace.run_ids.indexOf(runId) + 1;

export function WorkbenchResults({
  workspace, runs, run, scope, assessments, select, selectInPlace, collapseHistory, published,
  publicationStatus, inspectionNotice, inspectionRef,
}: {
  workspace: WorkspaceDetail;
  runs: RunDetail[];
  run?: RunDetail;
  scope: EvaluationScope;
  assessments: ReturnType<typeof useRetainedAssessments>;
  select: (id: string) => void;
  selectInPlace?: (id: string) => void;
  collapseHistory?: boolean;
  published?: boolean;
  publicationStatus?: ReactNode;
  inspectionNotice?: ReactNode;
  inspectionRef?: Ref<HTMLDivElement>;
}) {
  const number = run ? workbenchRunNumber(workspace, run.id) : 0;
  const overview = run && (run.benchmark_v4 || run.benchmark) ? { run, number } : undefined;

  return <>
    {(published || workspace.run_ids.length > 0) && <RunChart
      workspace={workspace}
      runs={runs}
      selected={run?.id ?? null}
      select={select}
      selectInPlace={selectInPlace}
      resultsFirst
      scope={scope}
      overview={overview}
      assessments={assessments}
      collapseHistory={collapseHistory}
      published={published}
      publicationStatus={publicationStatus}
    />}
    {inspectionNotice}
    {run && <div ref={inspectionRef} tabIndex={-1} className="selected-evaluation" role="region" aria-label="Selected Run evaluation">
      <RunInspection key={`inspection-${run.id}`} workspace={workspace} runs={runs} run={run}
        number={number} graphScope={scope.value} canCompare={item => {
          const read = assessments.reads.get(item.id);
          return scorePublication(item, read?.summary?.state, read?.error) === "published";
        }} />
    </div>}
  </>;
}
