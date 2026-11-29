import type { ReactNode } from "react";
import "./workbench-results-first.css";
import "./rounded-workbench.css";

export function WorkbenchFrame({ title, summary, about, children }: {
  title: string;
  summary?: ReactNode;
  about?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="rounded-workbench">
      <header className="workspace-heading">
        <h1>{title}</h1>
        {summary && <p>{summary}</p>}
        {about && <details><summary>About this experiment</summary>{about}</details>}
      </header>
      {children}
    </div>
  );
}
