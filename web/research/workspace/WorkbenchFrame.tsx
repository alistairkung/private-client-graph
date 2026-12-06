import type { ReactNode } from "react";
import "../../src/styles/fonts.css";
import "./workbench-results-first.css";
import "./rounded-workbench.css";

export function WorkbenchFrame({ title, titleLevel = 1, summary, about, back, children }: {
  title?: string;
  titleLevel?: 1 | 2;
  summary?: ReactNode;
  about?: ReactNode;
  back?: string;
  children: ReactNode;
}) {
  const Title = titleLevel === 2 ? "h2" : "h1";
  return (
    <div className="rounded-workbench">
      {(title || back || summary || about) && <header className="workspace-heading">
        {back && <a className="breadcrumb" href={back}>Back to experiments</a>}
        {title && <Title>{title}</Title>}
        {summary && <p>{summary}</p>}
        {about && <details><summary>About this experiment</summary>{about}</details>}
      </header>}
      {children}
    </div>
  );
}
