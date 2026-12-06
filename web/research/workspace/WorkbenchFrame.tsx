import type { ReactNode } from "react";
import "../../src/styles/fonts.css";
import "./workbench-results-first.css";
import "./rounded-workbench.css";

export function WorkbenchFrame({ title, summary, about, back, children }: {
  title?: string;
  summary?: ReactNode;
  about?: ReactNode;
  back?: string;
  children: ReactNode;
}) {
  return (
    <div className="rounded-workbench">
      {(title || back || summary || about) && <header className="workspace-heading">
        {back && <a className="breadcrumb" href={back}>Back to experiments</a>}
        {title && <h1>{title}</h1>}
        {summary && <p>{summary}</p>}
        {about && <details><summary>About this experiment</summary>{about}</details>}
      </header>}
      {children}
    </div>
  );
}
