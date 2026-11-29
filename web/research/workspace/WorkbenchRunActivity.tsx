import type { ReactNode } from "react";
import type { Coverage } from "../shared/contracts";
import { RunProgress } from "./RunProgress";
import type { AssessmentRead } from "./use-retained-assessments";

export function WorkbenchRunActivity({
  number, lifecycle, coverage, delayed, starting = false, assessing = false, assessment, children,
}: {
  number: number;
  lifecycle: string;
  coverage?: Coverage;
  delayed: boolean;
  starting?: boolean;
  assessing?: boolean;
  assessment?: AssessmentRead;
  children?: ReactNode;
}) {
  const summary = assessment?.summary;
  const operations = summary?.operations;
  const publishing = assessing && (summary?.state === "complete" || summary?.state === "complete_with_failures");
  const stage = starting ? "Starting Run" : publishing ? "Publishing evaluation"
    : assessing ? operations ? "Assessing evidence" : "Preparing evidence checks"
    : "Processing benchmark inputs";

  const checks = assessing && !publishing && operations?.completed_attempts !== undefined ? {
    completed: operations.completed_attempts,
    planned: operations.planned_attempts,
  } : undefined;
  return (
    <section className="workbench-run-activity" aria-label="Run progress">
      <div className="run-activity-stage" role="status">
        <strong>{stage}</strong>
        <span>Run {number}{lifecycle === "stopping" ? " · Stopping after current attempt" : ""}</span>
      </div>
      <RunProgress coverage={assessing ? undefined : coverage} checks={checks}
        phase={assessing ? "evidence" : "inputs"}
        delayed={delayed || (assessing && !!assessment?.error)} lifecycle={lifecycle} compact />
      {children}
    </section>
  );
}
