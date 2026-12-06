import type { CSSProperties } from "react";
import type { Coverage } from "../shared/contracts";

export function RunProgress({ coverage, delayed, lifecycle = "running", compact = false, phase = "inputs", checks, inputs }: {
  coverage?: Coverage;
  delayed: boolean;
  lifecycle?: string;
  compact?: boolean;
  phase?: "inputs" | "evidence";
  checks?: { planned: number; completed: number };
  inputs?: { planned: number; completed: number };
}) {
  const judging = phase === "evidence";
  const planned = judging ? checks?.planned ?? 0 : inputs?.planned ?? coverage?.planned ?? 0;
  const completed = judging ? checks?.completed ?? 0 : inputs?.completed ?? planned - (coverage?.pending ?? 0);
  const processed = Math.max(0, Math.min(planned, completed));
  const measured = planned > 0;
  const label = judging ? "Evidence checks finished" : "Benchmark inputs processed";
  const unit = judging ? "evidence checks finished" : "inputs processed";
  const status = lifecycle === "complete" ? "Final results are ready to inspect."
    : lifecycle === "stopping" ? "The current attempt will finish before the Run stops."
    : ["stopped", "failed", "interrupted"].includes(lifecycle) ? "Progress retained."
    : "Progress updates automatically.";
  return (
    <div className="run-progress" data-compact={compact || undefined} data-delayed={delayed || undefined}>
      <p className="run-progress-label">
        {measured ? <><strong>{processed} / {planned}</strong> {unit}</>
          : !compact ? "Waiting for the Run’s input counts" : null}
      </p>
      <div
        className="run-progress-track"
        role="progressbar"
        aria-label={label}
        aria-valuemin={measured ? 0 : undefined}
        aria-valuemax={measured ? planned : undefined}
        aria-valuenow={measured ? processed : undefined}
        aria-valuetext={measured ? `${processed} of ${planned} ${unit}` : undefined}
      >
        {measured ? <span style={{ "--run-progress": processed / planned } as CSSProperties} />
          : <span className="run-progress-indeterminate" />}
      </div>
      {!compact && coverage && measured && <p className="run-progress-outcomes">
        {coverage.scored} scored · {coverage.failed} failed · {coverage.pending} pending
        {!!coverage.uncertain && <> · {coverage.uncertain} uncertain</>}
        {!!coverage.unavailable && <> · {coverage.unavailable} unavailable</>}
      </p>}
      <p role={compact ? undefined : "status"} className="run-progress-update"
        data-hidden={compact && !delayed || undefined} aria-hidden={compact && !delayed || undefined}>
        {compact || delayed ? "Refresh delayed. Showing the last verified update." : status}
      </p>
    </div>
  );
}
