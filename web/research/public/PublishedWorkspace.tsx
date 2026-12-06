import { useEffect, useState } from "react";
import type { RunDetail, WorkspaceDetail } from "../shared/contracts";
import { ReadState } from "../shared/presentation";
import { useRead } from "../shared/useRead";
import type { GraphScope } from "../workspace/benchmark-metrics";
import { RunChart } from "../workspace/RunChart";
import { RunInspection } from "../workspace/RunInspection";
import { useRetainedAssessments } from "../workspace/use-retained-assessments";
import "../app/research.css";

type ProgrammeDesign = { name: string; state: "completed" | "pending" | "unavailable" };
type Showcase = { workspace: WorkspaceDetail; runs: RunDetail[]; programme: ProgrammeDesign[] };

async function loadShowcase(signal: AbortSignal): Promise<Showcase> {
  const response = await fetch("/api/research-results/showcase", { signal });
  if (!response.ok) throw new Error("Verified showcase results are not available yet.");
  return response.json();
}

export default function PublishedWorkspace() {
  useEffect(() => {
    const priorTitle = document.title;
    document.title = "Architecture Evaluation Showcase · Private Client Graph";
    return () => { document.title = priorTitle; };
  }, []);
  const { data, error, retry } = useRead(loadShowcase);
  if (!data) return <main className="continuous-workspace"><ReadState error={error} retry={retry} /></main>;
  return <ShowcaseResults {...data} />;
}

function ShowcaseResults({ workspace, runs, programme }: Showcase) {
  const [selected, select] = useState(runs[0]?.id ?? null);
  const [scope, setScope] = useState<GraphScope>("combined_graph");
  const assessments = useRetainedAssessments(runs);
  const run = runs.find(item => item.id === selected) ?? runs[0];
  const number = run ? workspace.run_numbers?.[run.id] ?? workspace.run_ids.indexOf(run.id) + 1 : 0;
  return <main className="continuous-workspace sidebar-collapsed" aria-label={workspace.name}>
    <RunChart workspace={workspace} runs={runs} selected={run?.id ?? null}
      select={select} selectInPlace={select} scope={{ value: scope, select: setScope }}
      resultsFirst overview={run ? { run, number } : undefined} assessments={assessments}
      publicationStatus={programme.some(item => item.state !== "completed") ? <details>
        <summary>Architecture evaluation status · {programme.filter(item => item.state === "completed").length}/{programme.length} completed</summary>
        <ul>{programme.map(item => <li key={item.name}>{item.name} · {item.state}</li>)}</ul>
      </details> : undefined}
      published />
    {run && <RunInspection key={run.id} workspace={workspace} runs={runs} run={run} number={number} graphScope={scope}
      canCompare={item => ["complete", "complete_with_failures"].includes(assessments.reads.get(item.id)?.summary?.state ?? "")} />}
  </main>;
}
