import { useCallback, useRef, useState } from "react";
import { CompletenessComparisonSummary } from "./CompletenessComparisonSummary";
import type {
  ReconciliationComparison,
  RunDetail,
  WorkspaceDetail,
} from "../shared/contracts";
import { ObservationInspection } from "./ObservationInspection";
import { BenchmarkSampleExplorer } from "./BenchmarkSampleExplorer";
import { ReadState } from "../shared/presentation";
import { useRead } from "../shared/useRead";
import { compareRuns } from "./api";
import { metric, money } from "./RunChart";
import { BenchmarkEvidence, GraphMetrics, PipelineUsage } from "./BenchmarkV4Summary";
import { PCGEvaluationComparison } from "./PCGEvaluation";
import { evidenceMetricLabels, multiSourceProofCompletionLabel, type GraphScope } from "./benchmark-metrics";

export function RunInspection({
  workspace,
  run,
  number,
  runs,
  graphScope,
  canCompare = () => true,
}: {
  workspace: WorkspaceDetail;
  run: RunDetail;
  number: number;
  runs: RunDetail[];
  graphScope: GraphScope;
  canCompare?: (run: RunDetail) => boolean;
}) {
  const [other, setOther] = useState("");
  if (run.benchmark)
    return (
      <BenchmarkRunInspection
        key={run.id}
        workspace={workspace}
        run={run}
        number={number}
        runs={runs}
        graphScope={graphScope}
        canCompare={canCompare}
      />
    );
  if (!run.plan || !run.evaluation)
    return (
      <section className="run-inspection" aria-label={`Run ${number} details`}>
        <p role="status">Run inspection data unavailable.</p>
      </section>
    );
  const { aggregate, cost, scope } = run.evaluation;
  const configuration = run.plan.preview.proposal;
  return (
    <section className="run-inspection" aria-label={`Run ${number} details`}>
      <div className="section-heading">
        <div>
          <h2>
            Run {number} ·{" "}
            {configuration.resolver === "none"
              ? "No resolver"
              : "Generative resolver"}
          </h2>
          <small>
            {workspace.name} ·{" "}
            {configuration.execution_mode === "recorded"
              ? "Recorded demonstration · Not live quality"
              : configuration.execution_mode === "live"
                ? "Live provider execution"
                : "Provider-free replay"}{" "}
            · {configuration.input_mode} inputs · {run.lifecycle}
          </small>
        </div>
        <strong>F1 {metric(aggregate.f1)}</strong>
      </div>
      <section className="frozen-run">
        <div className="section-heading">
          <h3>Frozen pipeline for Run {number}</h3>
        </div>
        <ol className="frozen-stages">
          <li>
            {configuration.input_mode === "saved"
              ? "Saved extraction"
              : "Fresh extraction"}
          </li>
          <li>
            {configuration.resolver === "none"
              ? "No resolver"
              : "Generative resolver"}
          </li>
          <li>Build graph</li>
          <li>Evaluate</li>
        </ol>
        <details>
          <summary>
            Configuration, input identities &amp; execution record
          </summary>
          <p>{workspace.hypothesis ?? "Hypothesis not supplied"}</p>
          {workspace.description && <p>{workspace.description}</p>}
          <dl>
            <dt>Experiment ID</dt>
            <dd>{workspace.id}</dd>
            <dt>Run ID</dt>
            <dd>{run.id}</dd>
            <dt>Plan digest</dt>
            <dd>{run.plan.digest}</dd>
          </dl>
          <h4>Frozen configuration</h4>
          <pre>{JSON.stringify(configuration, null, 2)}</pre>
          <h4>Input, evaluator and aggregate identities</h4>
          <pre>{JSON.stringify(scope, null, 2)}</pre>
          <h4>Execution provenance</h4>
          <pre>{JSON.stringify(run.provenance, null, 2)}</pre>
          <h4>Pricing and attempts</h4>
          <pre>
            {JSON.stringify(
              {
                pricing: run.pricing,
                attempts: run.attempts,
                authorized_invocations: run.authorized_invocations,
              },
              null,
              2,
            )}
          </pre>
        </details>
      </section>
      <p className="aggregate-line">
        <strong>
          {aggregate.state === "complete"
            ? "Evaluation complete"
            : aggregate.state === "provisional"
              ? "Provisional evaluation"
              : "Evaluation unavailable"}
        </strong>{" "}
        · {aggregate.coverage.scored}/{aggregate.coverage.planned} scored ·{" "}
        {aggregate.coverage.pending} pending · {aggregate.coverage.failed}{" "}
        failed · {aggregate.coverage.uncertain} uncertain ·{" "}
        {aggregate.coverage.unavailable} unavailable
      </p>
      {aggregate.reasons.map((reason) => (
        <p key={reason}>{reason}</p>
      ))}
      <div className="aggregate-counts">
        <span>
          Matched · TP{" "}
          <strong>
            {aggregate.f1 === null ? "Unavailable" : aggregate.tp}
          </strong>
        </span>
        <span>
          Extra · FP{" "}
          <strong>
            {aggregate.f1 === null ? "Unavailable" : aggregate.fp}
          </strong>
        </span>
        <span>
          Missing · FN{" "}
          <strong>
            {aggregate.f1 === null ? "Unavailable" : aggregate.fn}
          </strong>
        </span>
      </div>
      <details>
        <summary>Coverage by case</summary>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Benchmark case</th>
                <th>F1</th>
                <th>TP / FP / FN</th>
                <th>Scored / planned</th>
                <th>Failed / uncertain / unavailable</th>
              </tr>
            </thead>
            <tbody>
              {aggregate.cases.map((item) => (
                <tr key={item.case_id}>
                  <th>
                    {run.observations.find(
                      (observation) => observation.case_id === item.case_id,
                    )?.metadata?.name ??
                      `Case ${item.case_id} (name unavailable)`}
                    <small>{item.case_id}</small>
                  </th>
                  <td>{metric(item.f1)}</td>
                  <td>
                    {item.f1 === null
                      ? "Unavailable"
                      : `${item.tp} / ${item.fp} / ${item.fn}`}
                  </td>
                  <td>
                    {item.coverage.scored}/{item.coverage.planned}
                  </td>
                  <td>
                    {item.coverage.failed} / {item.coverage.uncertain} /{" "}
                    {item.coverage.unavailable}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <details>
        <summary>Cost and comparison</summary>
        <p>
          Estimated provider spend incurred:{" "}
          <strong>{money(cost.total, cost.currency)}</strong>
        </p>
        <p>
          Known subtotal: {money(cost.known_subtotal, cost.currency)} ·{" "}
          {cost.unpriced_attempts} unpriced attempts
        </p>
        {cost.reasons.map((reason) => (
          <p key={reason}>{reason}</p>
        ))}
        <p>
          Reconstructed full-pipeline cost:{" "}
          {money(run.evaluation.full_pipeline_cost, cost.currency)}.{" "}
          {run.evaluation.full_pipeline_cost_reason}
        </p>
        {scope?.unequal_allocation && (
          <p>
            Unequal observation allocation intentionally weights this aggregate.
          </p>
        )}
        <label>
          Compare with Run
          <select value={other} onChange={(e) => setOther(e.target.value)}>
            <option value="">Choose a Run</option>
            {runs
              .filter((item) => item.id !== run.id)
              .map((item) => (
                <option key={item.id} value={item.id}>
                  Run {workspace.run_numbers?.[item.id] ?? workspace.run_ids.indexOf(item.id) + 1}
                </option>
              ))}
          </select>
        </label>
        {other && (
          <RunComparisonPanel
            experiment={workspace.id}
            left={other}
            right={run.id}
            graphScope={graphScope}
          />
        )}
      </details>
      <ObservationInspection run={run} />
    </section>
  );
}
function RunComparisonPanel({
  experiment,
  left,
  right,
  graphScope,
  matchedHybridParent = false,
}: {
  experiment: string;
  left: string;
  right: string;
  graphScope: GraphScope;
  matchedHybridParent?: boolean;
}) {
  const load = useCallback(
    (signal: AbortSignal) => compareRuns(experiment, left, right, signal),
    [experiment, left, right],
  );
  const { data, error, retry } = useRead(load);
  if (!data) return <ReadState error={error} retry={retry} />;
  return (
    <div>
      <p>
        {data.comparable_scope
          ? "Comparable benchmark scope"
          : "Different benchmark scopes"}{" "}
        · {data.matched_inputs}{" "}
        {data.benchmark ? "aligned Conditions" : data.benchmark_v4 ? "aligned evaluation inputs" : "exactly matched inputs"}
      </p>
      {!data.unqualified_improvement_allowed && (
        <p>Do not interpret this comparison as an unqualified improvement.</p>
      )}
      {[
        ...data.scope_differences,
        ...data.provenance_differences,
        ...data.reasons,
      ].map((reason, index) => (
        <p key={index}>{reason}</p>
      ))}
      {data.benchmark_v4 && (
        <section aria-label="Benchmark v4 comparison">
          {data.benchmark_v4.left_design && data.benchmark_v4.right_design &&
            <p>{data.benchmark_v4.left_design.name} compared with {data.benchmark_v4.right_design.name}</p>}
          {data.benchmark_v4.left.state === "complete" && data.benchmark_v4.right.state === "complete"
            ? <PCGEvaluationComparison left={left} right={right} scope={graphScope} benchmark={data.benchmark_v4} />
            : <p>The metric comparison becomes available after both Benchmark Runs finish.</p>}
          {(matchedHybridParent || data.benchmark_v4.completeness || data.benchmark_v4.recovery || data.benchmark_v4.shared_extraction_run_id) && (
            <p>{matchedHybridParent
              ? "Paired comparison with this treatment’s original Hybrid Reconciliation Run."
              : data.benchmark_v4.completeness
              ? "Paired Exact-Edge Reflector → Evidence Completeness comparison."
              : data.benchmark_v4.recovery
              ? "Paired Exact-Edge Reflector → Evidence Recovery comparison."
              : data.benchmark_v4.reflection
              ? "Verified Parallel Discovery parent and retained worker outputs."
              : data.benchmark_v4.reconciliation
              ? "Verified shared Parallel Discovery worker outputs."
              : "Verified shared extraction candidates."}</p>
          )}
          <details>
            <summary>Graph delivery and pipeline diagnostics</summary>
            {data.benchmark_v4.completeness && <CompletenessComparisonSummary comparison={data.benchmark_v4.completeness} />}
            {data.benchmark_v4.recovery && <ReconciliationComparisonSummary
              comparison={data.benchmark_v4.recovery} recovery />}
            {data.benchmark_v4.reflection && <ReconciliationComparisonSummary
              comparison={data.benchmark_v4.reflection} reflector />}
            {data.benchmark_v4.reconciliation && <ReconciliationComparisonSummary
              comparison={data.benchmark_v4.reconciliation} />}
            <h4>Comparison Run</h4>
            <GraphMetrics summary={data.benchmark_v4.left} quality={data.benchmark_v4.left_quality} />
            <BenchmarkEvidence summary={data.benchmark_v4.left} />
            {data.benchmark_v4.left_usage && <PipelineUsage usage={data.benchmark_v4.left_usage} complete={data.benchmark_v4.left.state === "complete"} />}
            <h4>Selected Run</h4>
            <GraphMetrics summary={data.benchmark_v4.right} quality={data.benchmark_v4.right_quality} />
            <BenchmarkEvidence summary={data.benchmark_v4.right} />
            {data.benchmark_v4.right_usage && <PipelineUsage usage={data.benchmark_v4.right_usage} complete={data.benchmark_v4.right.state === "complete"} />}
          </details>
        </section>
      )}
      {data.benchmark && (
        <section aria-label="Condition-aligned protocol comparison">
          <h4>Condition-aligned comparison · descriptive deltas</h4>
          {data.benchmark.cohort ? (
            <p>
              All-condition Graph F1 Δ{" "}
              {signed(data.benchmark.cohort.all_condition_micro_f1)} · Family
              macro F1 Δ {signed(data.benchmark.family_macro_f1_delta)} ·
              Conditions {signed(data.benchmark.cohort.planned_conditions)} ·
              Exact graphs {signed(data.benchmark.cohort.exact_graphs)} ·
              TP/FP/FN {signed(data.benchmark.cohort.tp)}/
              {signed(data.benchmark.cohort.fp)}/
              {signed(data.benchmark.cohort.fn)} · {evidenceMetricLabels.complete_proof}{" "}
              {signed(data.benchmark.cohort.complete_proofs)}/
              {signed(data.benchmark.cohort.planned_proofs)} · {multiSourceProofCompletionLabel}{" "}
              {signed(data.benchmark.cohort.complete_joint_proofs)}/
              {signed(data.benchmark.cohort.planned_joint_proofs)}
            </p>
          ) : (
            <p>
              Condition deltas withheld because the verified scopes are
              incompatible.
            </p>
          )}
          <p>
            Differences between Runs remain descriptive and do not establish a
            causal effect.
          </p>
          {data.benchmark.families.length > 0 && (
            <div className="table-scroll">
              <table>
                <caption>Family deltas across planned Conditions</caption>
                <thead>
                  <tr>
                    <th>Family</th>
                    <th>Δ Graph F1</th>
                    <th>Δ exact graphs</th>
                    <th>Δ TP / FP / FN</th>
                    <th>Δ complete proofs</th>
                  </tr>
                </thead>
                <tbody>
                  {data.benchmark.families.map((family) => (
                    <tr key={family.family}>
                      <th>{family.family}</th>
                      <td>{signed(family.all_condition_micro_f1)}</td>
                      <td>{signed(family.exact_graphs)}</td>
                      <td>
                        {signed(family.tp)} / {signed(family.fp)} /{" "}
                        {signed(family.fn)}
                      </td>
                      <td>{signed(family.complete_proofs)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data.benchmark.conditions.length > 0 && (
            <div className="table-scroll">
              <table>
                <caption>
                  Condition-aligned changes, including unavailable outcomes
                </caption>
                <thead>
                  <tr>
                    <th>Family · Condition</th>
                    <th>Outcome left → right</th>
                    <th>Δ TP / FP / FN</th>
                    <th>Δ {evidenceMetricLabels.complete_proof}</th>
                    <th>Δ {multiSourceProofCompletionLabel}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.benchmark.conditions.map((item) => (
                    <tr key={`${item.family}:${item.condition}`}>
                      <th>
                        {item.family} · {item.condition}
                      </th>
                      <td>
                        {item.left_outcome.replaceAll("_", " ")} →{" "}
                        {item.right_outcome.replaceAll("_", " ")}
                      </td>
                      <td>
                        {signed(item.tp)} / {signed(item.fp)} /{" "}
                        {signed(item.fn)}
                      </td>
                      <td>
                        {signed(item.complete_proofs)}/
                        {signed(item.planned_proofs)}
                      </td>
                      <td>
                        {signed(item.complete_joint_proofs)}/
                        {signed(item.planned_joint_proofs)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
      <details>
        <summary>Paired observations and exclusions</summary>
        <pre>
          {JSON.stringify(
            { pairs: data.pairs, exclusions: data.exclusions },
            null,
            2,
          )}
        </pre>
      </details>
    </div>
  );
}
const signed = (value: number | null) =>
  value === null
    ? "Unavailable"
    : `${value > 0 ? "+" : ""}${Number.isInteger(value) ? value : value.toFixed(3)}`;

function BenchmarkRunInspection({
  workspace,
  run,
  number,
  runs,
  graphScope,
  canCompare,
}: {
  workspace: WorkspaceDetail;
  run: RunDetail;
  number: number;
  runs: RunDetail[];
  graphScope: GraphScope;
  canCompare: (run: RunDetail) => boolean;
}) {
  const [other, setOther] = useState(run.hybrid_research?.parent_run_id ?? "");
  const [evidenceOpened, setEvidenceOpened] = useState(false);
  const comparisonSelect = useRef<HTMLSelectElement>(null);
  const comparisonReady = canCompare(run);
  const otherReady = runs.some(value => value.id === other && canCompare(value));
  return (
    <section className="run-inspection" aria-label={`Run ${number} details`}>
      {run.hybrid_research && <dl className="architecture-baseline-usage" aria-label="Hybrid research findings">
        <div><dt>Canary safety</dt><dd>{run.hybrid_research.canary_safety}</dd></div>
        <div><dt>Documentary quality</dt><dd>{run.hybrid_research.documentary_quality}</dd></div>
        <div><dt>Architecture progression</dt><dd>{run.hybrid_research.progression}</dd></div>
      </dl>}
      <details className="case-evidence-disclosure" onToggle={(event) => {
        if (event.currentTarget.open) setEvidenceOpened(true);
      }}>
        <summary>Cases &amp; evidence</summary>
        {evidenceOpened && <>
          {comparisonReady && <button className="secondary case-comparison-jump" type="button"
            onClick={() => comparisonSelect.current?.focus()}>
            Jump to Run comparison
          </button>}
          <BenchmarkSampleExplorer run={run} />
        </>}
      </details>
      <label>
        Compare with verified Run
        <select
          ref={comparisonSelect}
          disabled={!comparisonReady}
          value={otherReady ? other : ""}
          onChange={(event) => setOther(event.target.value)}
        >
          <option value="">Choose a Run</option>
          {runs
            .filter((value) => value.id !== run.id && canCompare(value))
            .map((value) => (
              <option key={value.id} value={value.id}>
                Run {workspace.run_numbers?.[value.id] ?? workspace.run_ids.indexOf(value.id) + 1}
                {value.agent_design && ` · ${value.agent_design.name}`}
              </option>
            ))}
        </select>
      </label>
      {comparisonReady && otherReady && (
        <RunComparisonPanel
          experiment={workspace.id}
          left={other}
          right={run.id}
          graphScope={graphScope}
          matchedHybridParent={run.hybrid_research?.parent_run_id === other}
        />
      )}
    </section>
  );
}

export function ReconciliationComparisonSummary({
  comparison,
  reflector = false,
  recovery = false,
}: { comparison: ReconciliationComparison; reflector?: boolean; recovery?: boolean }) {
  const attachments = comparison.verified_attachments;
  const heading = recovery ? "Paired recovery outcomes" : reflector ? "Paired Reflector outcomes" : "Paired reconciliation outcomes";
  return <section aria-label={heading}>
    <h4>{heading}</h4>
    {reflector && <p>Pruning and flag classifications use the qualified Conditions.</p>}
    <ul>
      {!reflector && <li>Previously unavailable graphs recovered · {comparison.recovered_graphs}</li>}
      {comparison.lost_graphs != null && <li>Previously published graphs lost · {comparison.lost_graphs}</li>}
      {reflector ? <>
        <li>False positives explicitly removed · {comparison.removed_incorrect_relationships}</li>
        {comparison.pruned_correct_relationships != null && <li>True positives incorrectly pruned · {comparison.pruned_correct_relationships}</li>}
        {comparison.unresolved_correct != null && <li>Unresolved flags on correct relationships · {comparison.unresolved_correct}</li>}
        {comparison.unresolved_incorrect != null && <li>Unresolved flags on incorrect relationships · {comparison.unresolved_incorrect}</li>}
      </> : <>
        <li>Incorrect relationships corrected · {comparison.corrected_incorrect_relationships} · Removed · {comparison.removed_incorrect_relationships}</li>
        {comparison.introduced_incorrect_relationships != null && <li>Incorrect relationships introduced on shared graphs · {comparison.introduced_incorrect_relationships}</li>}
      </>}
      <li>Correct relationships preserved · {comparison.preserved_correct_relationships} · {attachments ? "Lost overall" : "Lost"} · {comparison.lost_correct_relationships}</li>
      {!reflector && comparison.correct_relationships_gained_on_shared_graphs != null && <li>Correct relationships gained on shared graphs · {comparison.correct_relationships_gained_on_shared_graphs} · On recovered graphs · {comparison.correct_relationships_gained_on_recovered_graphs}</li>}
      {comparison.correct_relationships_lost_to_unavailability != null && <li>Correct relationships lost to unavailable graphs · {comparison.correct_relationships_lost_to_unavailability}</li>}
      <li>{attachments ? "Attachments on correct relationships" : "Evidence attachments"} preserved · {comparison.preserved_evidence_attachments} · Lost · {comparison.lost_evidence_attachments}</li>
      {attachments && <li>Verified attachments across all relationships · Preserved · {attachments.preserved} · Added · {attachments.added} · Omitted · {attachments.omitted} · Reassigned · {attachments.reassigned}</li>}
    </ul>
    {reflector && comparison.conditions.length > 0 && <details>
      <summary>Reflector outcomes by Condition</summary>
      {comparison.conditions.map(condition => <ReflectorConditionOutcome
        key={`${condition.family}/${condition.condition}`} condition={condition} />)}
    </details>}
  </section>;
}

type ConditionComparison = ReconciliationComparison["conditions"][number];
type ComparedEdge = ConditionComparison["removed_incorrect_relationships"][number];
const flagOutcomes = {
  correct: "Correct in benchmark",
  incorrect: "Incorrect in benchmark",
  not_qualified: "Outside qualified benchmark",
};

function ReflectorConditionOutcome({ condition }: { condition: ConditionComparison }) {
  const flags = condition.unresolved_reflection_relationships ?? [];
  const childGraph = condition.reconciliation_status === "awaiting_publication"
    ? "Pending publication" : graphOutcome(condition.child_outcome);
  return <details>
    <summary>{condition.family} · {condition.condition}
      {condition.reference_scope === "consensus" && " · Consensus"}
      {condition.reconciliation_status && ` · ${condition.reconciliation_status.replaceAll("_", " ")}`}
    </summary>
    <p>Parent graph · {graphOutcome(condition.parent_outcome)}</p>
    {condition.parent_failure_detail && <p>{condition.parent_failure_detail}</p>}
    <p>Child graph · {childGraph}</p>
    {condition.child_failure_detail && <p>{condition.child_failure_detail}</p>}
    <PrunedRelationships label="False positives removed" edges={condition.removed_incorrect_relationships} />
    <PrunedRelationships label="True positives incorrectly pruned" edges={condition.pruned_correct_relationships ?? []} />
    {flags.length > 0 && <>
      <h5>Unresolved flags</h5>
      <ul aria-label="Unresolved flags">
        {flags.map(({ relationship, benchmark_outcome }) => <li key={JSON.stringify(relationship)}>
          {comparedRelationship(relationship)} · {flagOutcomes[benchmark_outcome]}
        </li>)}
      </ul>
    </>}
  </details>;
}

function graphOutcome(outcome: string) {
  return outcome === "scored" ? "Published" : outcome.replaceAll("_", " ");
}

function PrunedRelationships({ label, edges }: { label: string; edges: ComparedEdge[] }) {
  if (edges.length === 0) return null;
  return <>
    <h5>{label}</h5>
    <ul aria-label={label}>
      {edges.map(edge => <li key={JSON.stringify(edge)}>{comparedRelationship(edge)}</li>)}
    </ul>
  </>;
}

function comparedRelationship([source, type, target]: ComparedEdge) {
  return `${source} · ${type.replaceAll("_", " ")} · ${target}`;
}
