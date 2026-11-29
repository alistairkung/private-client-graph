import type { ReactNode } from "react";

export function ExperimentIndexFrame({ collection, children }: {
  collection: "runs" | "archive";
  children: ReactNode;
}) {
  return (
    <div className="workbench-home-theme">
      <header className="workspace-heading"><h1>Experiments</h1></header>
      <nav className="workbench-index-tabs" aria-label="Experiment collections">
        <a href="#experiments=1" aria-current={collection === "runs" ? "page" : undefined}>Experiment runs</a>
        <a href="#browse=1" aria-current={collection === "archive" ? "page" : undefined}>Archived studies</a>
      </nav>
      <section className="workbench-index">{children}</section>
    </div>
  );
}
