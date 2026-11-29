import type { BenchmarkRun, RunDetail } from "../shared/contracts";
import { metric, money } from "./RunChart";
import { evidenceMetricLabels, multiSourceProofCompletionLabel } from "./benchmark-metrics";
import { BenchmarkV4Summary } from "./BenchmarkV4Summary";
import "./run-relationship-matrix.css";

export function BenchmarkRunSummary({
  run,
  benchmark,
}: {
  run: RunDetail;
  benchmark: BenchmarkRun;
}) {
  const mixed = run.benchmark_v4;
  const design = run.agent_design;
  return (
    <section
      className="benchmark-run-summary"
      aria-label={mixed ? "Benchmark diagnostics and provenance" : "Evaluation Protocol v1 results"}
    >
      {mixed && (
        <p>{design
          ? `Agent Design · ${design.name}`
          : `Extractor ${run.plan.preview.proposal.extractor_version ?? "v1"}`}</p>
      )}
      {mixed ? (
        <details>
          <summary>Additional Benchmark v4 diagnostics</summary>
          <BenchmarkV4Summary run={run} />
        </details>
      ) : <ProtocolDetails benchmark={benchmark} />}
      <details>
        <summary>Accounting and verified provenance</summary>
        <p>
          Retained attempts {run.evaluation.cost.attempts} · Estimated spend{" "}
          {money(run.evaluation.cost.total, run.evaluation.cost.currency)}
        </p>
        <p>
          Run {run.id} · {run.benchmark_v4 ? "Artifact" : "Archive"} {run.artifact_digest}
        </p>
        <pre>
          {JSON.stringify(
            { scope: benchmark.scope, provenance: run.provenance },
            null,
            2,
          )}
        </pre>
      </details>
      {mixed && run.attempts?.length > 0 && <details>
        <summary>Retained stage outputs</summary>
        <p>The evaluation uses the final graph.</p>
        {run.pipeline_usage?.origin_run_id && <p>Extraction receipts are retained in Run {run.pipeline_usage.origin_run_id}.</p>}
        {run.attempts.map((attempt, index) => {
          const request = attempt.request as { stage?: string } | undefined;
          const response = attempt.response as { payload?: unknown; error_type?: string } | undefined;
          return <details key={String(attempt.attempt_id ?? index)}>
            <summary>{request?.stage ?? "Provider stage"} · {String(attempt.attempt_id)} · {String(attempt.status)}</summary>
            <pre>{JSON.stringify(response?.payload ?? { error: response?.error_type ?? attempt.error_type ?? null }, null, 2)}</pre>
          </details>;
        })}
      </details>}
    </section>
  );
}

function ProtocolDetails({ benchmark }: { benchmark: BenchmarkRun }) {
  const { cohort, families } = benchmark;
  const quoteMetrics = [
    ["Exact quotation", cohort.quote_passed, cohort.quote_assessed],
    ["Source attribution", cohort.attribution_passed, cohort.attribution_assessed],
  ] as const;
  const assessed = quoteMetrics.filter(([, , total]) => total > 0);
  return (
    <>
      <details className="protocol-metrics">
        <summary>Protocol metrics and denominators</summary>
        <p>
          Graph F1 = 2 × true positives / (2 × true positives + false
          positives + false negatives).
        </p>
        <p>
          Construction success{" "}
          {metric(cohort.construction_success_rate)} · valid graphs{" "}
          {cohort.valid_graphs}/{cohort.planned_conditions}{" "}
          · exact graphs {cohort.exact_graphs}/
          {cohort.planned_conditions} · exact graph accuracy{" "}
          {metric(cohort.exact_graph_accuracy)}
        </p>
        <p>
          All conditions · True positives / false positives / false negatives{" "}
          {cohort.all_conditions.tp}/
          {cohort.all_conditions.fp}/
          {cohort.all_conditions.fn} · Graph F1{" "}
          {metric(cohort.all_condition_micro_f1)}
        </p>
        <p>
          Constructed graphs only · True positives / false positives / false
          negatives {cohort.valid_graph_only.tp}/
          {cohort.valid_graph_only.fp}/
          {cohort.valid_graph_only.fn} · Graph F1{" "}
          {metric(cohort.valid_graph_only_micro_f1)}
        </p>
        {cohort.planned_proofs > 0 && <p>
          Proof outcomes · {cohort.complete_proofs} complete ·{" "}
          {cohort.incomplete_proofs} incomplete ·{" "}
          {cohort.missed_proofs} missed edges ·{" "}
          {cohort.proofs_without_graph} without a valid graph
        </p>}
        {cohort.planned_joint_proofs > 0 && <p>
          {multiSourceProofCompletionLabel} {eligibleRatio(cohort.complete_joint_proofs, cohort.planned_joint_proofs)}
        </p>}
        {assessed.length > 0 && <p>
          {assessed.map(([label, passed, total]) => `${label} ${eligibleRatio(passed, total)}`).join(" · ")}
        </p>}
        <p>
          Family macro F1 {metric(benchmark.family_macro_f1)} across{" "}
          {Object.keys(families).length} families ·
          constructed-graph-only supplemental macro F1{" "}
          {metric(benchmark.valid_graph_only_family_macro_f1)} across{" "}
          {benchmark.valid_graph_only_macro_family_count} eligible families
        </p>
        <p>
          Condition outcomes:{" "}
          {Object.entries(cohort.outcomes)
            .map(
              ([outcome, count]) => `${outcome.replaceAll("_", " ")} ${count}`,
            )
            .join(" · ")}
        </p>
        <div className="table-scroll">
          <table>
            <caption>Family protocol metrics</caption>
            <thead>
              <tr>
                <th>Family</th>
                <th>Planned / valid graphs</th>
                <th>True / unsupported / missing relationships</th>
                <th>All-condition Graph F1</th>
                <th>Exact graphs</th>
                {cohort.planned_proofs > 0 && <th>{evidenceMetricLabels.complete_proof}</th>}
                {cohort.planned_joint_proofs > 0 && <th>{multiSourceProofCompletionLabel}</th>}
              </tr>
            </thead>
            <tbody>
              {Object.entries(families).map(([family, value]) => (
                <tr key={family}>
                  <th>{family}</th>
                  <td>
                    {value.planned_conditions} / {value.valid_graphs}
                  </td>
                  <td>
                    {value.all_conditions.tp} / {value.all_conditions.fp} /{" "}
                    {value.all_conditions.fn}
                  </td>
                  <td>{metric(value.all_condition_micro_f1)}</td>
                  <td>
                    {value.exact_graphs} / {value.planned_conditions}
                  </td>
                  {cohort.planned_proofs > 0 && <td>{eligibleRatio(value.complete_proofs, value.planned_proofs)}</td>}
                  {cohort.planned_joint_proofs > 0 && <td>{eligibleRatio(value.complete_joint_proofs, value.planned_joint_proofs)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      {benchmark.scope.observation_origin === "live" && (
        <p>Historical baseline · reference for prospective comparison.</p>
      )}
    </>
  );
}

function eligibleRatio(count: number, planned: number) {
  return planned ? `${count}/${planned}` : "—";
}
