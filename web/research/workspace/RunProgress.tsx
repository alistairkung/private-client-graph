import type { CSSProperties } from "react";
import type { Coverage } from "../shared/contracts";

export function RunProgress({ coverage, delayed, lifecycle = "running", compact = false }: {
  coverage?: Coverage;
  delayed: boolean;
  lifecycle?: string;
  compact?: boolean;
}) {
  const planned = coverage?.planned ?? 0;
  const processed = coverage ? Math.max(0, Math.min(planned, planned - coverage.pending)) : 0;
  const measured = planned > 0;
  const status = lifecycle === "complete" ? "Final results are ready to inspect."
    : lifecycle === "stopping" ? "The current attempt will finish before the Run stops."
    : ["stopped", "failed", "interrupted"].includes(lifecycle) ? "Progress retained."
    : "Progress updates automatically.";
  return (
    <div className="run-progress" data-compact={compact || undefined} data-delayed={delayed || undefined}>
      <p className="run-progress-label">
        {measured ? <><strong>{processed} / {planned}</strong> {compact ? "processed" : "inputs processed"}</> : "Waiting for the Run’s input counts"}
      </p>
      <div
        className="run-progress-track"
        role="progressbar"
        aria-label="Benchmark inputs processed"
        aria-valuemin={measured ? 0 : undefined}
        aria-valuemax={measured ? planned : undefined}
        aria-valuenow={measured ? processed : undefined}
        aria-valuetext={measured ? `${processed} of ${planned} inputs processed` : undefined}
      >
        {measured && <span style={{ "--run-progress": processed / planned } as CSSProperties} />}
      </div>
      {!compact && coverage && measured && <p className="run-progress-outcomes">
        {coverage.scored} scored · {coverage.failed} failed · {coverage.pending} pending
        {!!coverage.uncertain && <> · {coverage.uncertain} uncertain</>}
        {!!coverage.unavailable && <> · {coverage.unavailable} unavailable</>}
      </p>}
      {(!compact || delayed) && <p className="run-progress-update" role="status">
        {delayed ? "Refresh delayed. Showing the last verified update." : status}
      </p>}
    </div>
  );
}
