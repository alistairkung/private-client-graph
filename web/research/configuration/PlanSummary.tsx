import type { Preview } from "../shared/contracts";

export function PlanSummary({
  preview,
  frozen = false,
}: {
  preview: Preview;
  frozen?: boolean;
}) {
  const stage = preview.reflection_call_maximum != null ? "Reflector"
    : preview.reconciliation_call_maximum != null ? "reconciliation" : "resolution";
  return (
    <section
      className="plan-summary"
      aria-label="Server-provided execution summary"
    >
      <h2>Review execution</h2>
      <p>
        {preview.proposal.execution_mode === "replay"
          ? "Saved extraction replay · No resolution"
          : preview.proposal.execution_mode === "live"
            ? "Live provider · Approval required before execution"
            : "Recorded demonstration · Not live quality"}
      </p>
      <dl className="workload-counts">
        <div>
          <dt>Maximum extraction calls</dt>
          <dd>{preview.extraction_call_maximum}</dd>
        </div>
        <div>
          <dt>Maximum {stage} calls</dt>
          <dd>{preview.reflection_call_maximum ?? preview.reconciliation_call_maximum ?? preview.resolution_call_maximum}</dd>
        </div>
        <div>
          <dt>Planned observations</dt>
          <dd>{preview.planned_observations}</dd>
        </div>
      </dl>
      <details>
        <summary>Invocation limits and task allowance</summary>
        <dl>
          <dt>{preview.total_call_maximum == null ? "Full matrix maximum" : "Agent call maximum"}</dt>
          <dd>{preview.matrix_call_maximum}</dd>
          <dt>Invocation cap</dt>
          <dd>{preview.total_call_maximum ?? preview.invocation_cap}</dd>

          <dt>
            Task paid calls used / allowance
            {frozen && preview.proposal.execution_mode === "live"
              ? " at freeze"
              : ""}
          </dt>
          <dd>
            {preview.task_paid_usage} / {preview.task_paid_allowance}
          </dd>
          <dt>
            Paid calls remaining
            {frozen && preview.proposal.execution_mode === "live"
              ? " at freeze"
              : ""}
          </dt>
          <dd>{preview.task_paid_remaining}</dd>
        </dl>
      </details>
      <p className="muted">{preview.cost_reason}</p>
      <details open={frozen}>
        <summary>
          {preview.inputs.length} {frozen ? "frozen" : "selected"} inputs and
          provenance
        </summary>
        <section aria-label="Selected inputs">
          <h3>Selected inputs</h3>
          <ul>
            {preview.inputs.map((input) => (
              <li key={input.id}>
                {input.id}
                <small>
                  {input.case_id} · {input.cohort}
                </small>
              </li>
            ))}
          </ul>
        </section>
        <details>
          <summary>Input hashes</summary>
          {preview.inputs.map((input) => (
            <div key={input.id}>
              <h3>
                {input.id} · {input.cohort}
              </h3>
              <dl>
                {Object.entries(input.hashes).map(([file, hash]) => (
                  <div key={file}>
                    <dt>{file}</dt>
                    <dd>{hash}</dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </details>
      </details>
    </section>
  );
}
