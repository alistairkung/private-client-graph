import type { ReactNode } from "react";
import type { Coverage, RunStatus } from "../shared/contracts";
import { RunProgress } from "./RunProgress";
import type { AssessmentRead } from "./use-retained-assessments";
import "../../src/shared/research/research-progress.css";

export function WorkbenchRunActivity({
  number, lifecycle, coverage, delayed, starting = false, assessing = false, verifying = false, assessment, executionStatus, children,
}: {
  number: number;
  lifecycle: string;
  coverage?: Coverage;
  delayed: boolean;
  starting?: boolean;
  assessing?: boolean;
  verifying?: boolean;
  assessment?: AssessmentRead;
  executionStatus?: Pick<RunStatus, "message" | "planned_observations" | "completed_observations">;
  children?: ReactNode;
}) {
  const summary = assessment?.summary;
  const operations = summary?.operations;
  const publishing = assessing && (summary?.state === "complete" || summary?.state === "complete_with_failures");
  const stage = executionStatus?.message ?? (starting ? "Starting Run" : verifying ? "Verifying saved evidence" : publishing ? "Publishing evaluation"
    : assessing ? operations ? "Assessing evidence" : "Preparing evidence checks"
    : "Processing benchmark inputs");

  const checks = assessing && !publishing && operations?.completed_attempts !== undefined ? {
    completed: operations.completed_attempts,
    planned: operations.planned_attempts,
  } : undefined;
  return (
    <section className="research-progress-band workbench-run-activity" aria-label="Run progress">
      <div className="research-progress-status" role="status">
        <strong>{stage}</strong>
        <span>Run {number}{lifecycle === "stopping" ? " · Stopping after current attempt" : ""}</span>
      </div>
      <RunProgress coverage={assessing ? undefined : coverage} checks={checks}
        inputs={executionStatus && { planned: executionStatus.planned_observations, completed: executionStatus.completed_observations }}
        phase={assessing ? "evidence" : "inputs"}
        delayed={delayed || (assessing && !!assessment?.error)} lifecycle={lifecycle} compact />
      {children}
    </section>
  );
}
