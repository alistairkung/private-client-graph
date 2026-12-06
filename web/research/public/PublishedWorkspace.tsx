import { useEffect, useRef, useState } from "react";
import { useLocale } from "../../src/shared/locale";
import { PublicHeader } from "../../src/shared/public/PublicHeader";
import type { RunDetail, WorkspaceDetail } from "../shared/contracts";
import { ReadState } from "../shared/presentation";
import { useRead } from "../shared/useRead";
import type { GraphScope } from "../workspace/benchmark-metrics";
import { useRetainedAssessments } from "../workspace/use-retained-assessments";
import { WorkbenchFrame } from "../workspace/WorkbenchFrame";
import { WorkbenchResults } from "../workspace/WorkbenchResults";
import "../app/research.css";
import "../app/workspace.css";
import "../workspace/persistent.css";
import "./published-workspace.css";

type ProgrammeDesign = { name: string; state: "completed" | "pending" | "unavailable" };
type Showcase = { workspace: WorkspaceDetail; runs: RunDetail[]; programme: ProgrammeDesign[] };

async function loadShowcase(signal: AbortSignal): Promise<Showcase> {
  const response = await fetch("/api/research-results/showcase", { signal });
  if (!response.ok) throw new Error("Verified showcase results are not available yet.");
  return response.json();
}

export default function PublishedWorkspace() {
  const { t } = useLocale();
  const title = t("Research results");
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    const priorTitle = document.title;
    document.title = `${title} · Private Client Graph`;
    return () => { document.title = priorTitle; };
  }, [title]);
  const { data, error, retry } = useRead(loadShowcase);

  return <>
    <a className="skip-workspace" href="#research-main" onClick={event => {
      event.preventDefault();
      main.current?.focus();
    }}>{t("Skip to research results")}</a>
    <div className="published-masthead">
      <PublicHeader currentPage="research" />
      <h1 id="research-title">{title}</h1>
    </div>
    <main id="research-main" ref={main} tabIndex={-1} aria-labelledby="research-title" className="continuous-workspace sidebarless published-results">
      {data ? <ShowcaseResults {...data} /> : <ReadState error={error} retry={retry} />}
    </main>
  </>;
}

function ShowcaseResults({ workspace, runs, programme }: Showcase) {
  const [selected, setSelected] = useState(selectedRun);
  const [scope, setScope] = useState<GraphScope>("combined_graph");
  const assessments = useRetainedAssessments(runs);
  const run = runs.find(item => item.id === selected) ?? runs.at(-1);
  useEffect(() => {
    const update = () => setSelected(selectedRun());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);

  function select(id: string) {
    setSelected(id);
    window.location.hash = new URLSearchParams({ run: id }).toString();
  }

  return <WorkbenchFrame title={workspace.name} titleLevel={2} summary={`${runs.length} Runs`}>
    <WorkbenchResults workspace={workspace} runs={runs} run={run} select={select}
      scope={{ value: scope, select: setScope }} assessments={assessments} published
      publicationStatus={programme.some(item => item.state !== "completed") ? <details>
        <summary>Architecture evaluation status · {programme.filter(item => item.state === "completed").length}/{programme.length} completed</summary>
        <ul>{programme.map(item => <li key={item.name}>{item.name} · {item.state}</li>)}</ul>
      </details> : undefined} />
  </WorkbenchFrame>;
}

function selectedRun() {
  return new URLSearchParams(window.location.hash.slice(1)).get("run");
}
