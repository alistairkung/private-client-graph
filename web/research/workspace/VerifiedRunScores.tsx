import { useId } from "react";
import { percentMetric } from "../../src/shared/research/presentation";
import type { PerformanceRun } from "../../src/shared/research/RunPerformanceChart";

export function VerifiedRunScores({ run, number }: { run: PerformanceRun; number: number }) {
  const heading = useId();
  return (
    <section className="verified-run-scores" aria-labelledby={heading}>
      <div className="verified-run-scores-heading">
        <h2 id={heading}>Verified results</h2>
        <span>Run {number}{run.recorded && " · Recorded demonstration"}</span>
      </div>
      <dl className="verified-graph-scores">
        <dt>{run.metricLabel ?? "Graph F1"}</dt>
        <dd>{percentMetric(run.f1)}</dd>
      </dl>
    </section>
  );
}
