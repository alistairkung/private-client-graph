import type { ReactNode } from "react";
import type { Coverage } from "../shared/contracts";
import { RunProgress } from "./RunProgress";

export function WorkbenchRunActivity({
  number,
  lifecycle,
  coverage,
  delayed,
  children,
}: {
  number: number;
  lifecycle: string;
  coverage?: Coverage;
  delayed: boolean;
  children?: ReactNode;
}) {
  return (
    <section className="workbench-run-activity" aria-label="Run progress">
      <strong className="run-progress-state">Run {number} · {lifecycle}</strong>
      <RunProgress coverage={coverage} delayed={delayed} lifecycle={lifecycle} compact />
      {children}
    </section>
  );
}
