import { useCallback, useId, useState, type ReactNode } from "react";
import { percentMetric } from "../../src/shared/research/presentation";
import { ScoreLoading } from "../../src/shared/research/ScoreLoading";
import type {
  BenchmarkRun, BenchmarkV4Comparison, DeliveredGraphMetrics, RunDetail, SemanticOperations, SemanticOutcome, SemanticRunSummary, SemanticSummary,
  SealedSemanticProjection, SemanticTransition, SemanticScoreBounds, SemanticScoreBound,
} from "../shared/contracts";
import { ReadState } from "../shared/presentation";
import { useRead } from "../shared/useRead";
import { compareEvaluations } from "./api";
import type { AssessmentRead } from "./use-retained-assessments";
import { awaitingRunScores, evidenceMetricLabels, graphScopeLabel, scopedGraph, scorePublication, hasUnifiedEvaluation, type ScorePublication, type GraphScope } from "./benchmark-metrics";
import { EvaluationControls, type EvaluationAction, type EvaluationScope } from "./EvaluationControls";
import { EvaluationRelationshipMatrix } from "./EvaluationRelationshipMatrix";
import { RunRelationshipMatrix } from "./RunRelationshipMatrix";
import { QuotationContext } from "./QuotationContext";
import "./semantic-evidence.css";

const stateLabels = {
  exact_only: "Exact-only baseline · evidence equivalence pending",
  pending: "Canonical semantic evaluation pending",
  complete: "Evidence equivalence evaluation complete",
  complete_with_failures: "Evidence equivalence evaluation finished with failures",
};
const statuses = {
  judged: "Judged",
  no_eligible_comparison: "No eligible comparison",
  invalid_judgment: "Invalid judgment",
  request_over_limit: "Judge request outside approved limits",
  deterministic_delivery_failure: "Delivery failure",
  unattempted: "Unattempted",
  awaiting_receipt: "Awaiting receipt",
  interrupted: "Interrupted attempt",
  provider_failed: "Provider failure",
};
const number = new Intl.NumberFormat("en", { maximumFractionDigits: 3 });
const usd = new Intl.NumberFormat("en", { style: "currency", currency: "USD", maximumFractionDigits: 4 });

function Disclosure({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="semantic-evidence" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{label}</summary>
      {open && <div className="semantic-evidence-content">{children}</div>}
    </details>
  );
}

export function PCGEvaluation({ run, runNumber, scope, assessment, actions }: {
  run: RunDetail;
  runNumber: number;
  scope: EvaluationScope;
  assessment?: AssessmentRead;
  actions: EvaluationAction[];
}) {
  const complete = run.benchmark_v4?.state === "complete";
  const { summary, error } = assessment ?? {};
  const unified = hasUnifiedEvaluation(run);
  const publication = scorePublication(run, summary?.state, error);
  const waiting = unified ? publication === "loading" : complete ? !summary && !error : awaitingRunScores(run.lifecycle);
  const published = publication === "published";
  const pendingStatus = waiting ? "Evaluation is provisional until the Benchmark Run finishes."
    : run.lifecycle === "frozen" ? "Run is frozen and awaiting execution."
    : "Final scores are unavailable for this Run.";
  const standardStatus = !complete ? pendingStatus
    : error ? (summary ? "Refresh delayed. Showing the last verified evaluation." : "Evaluation unavailable")
    : summary ? (summary.state === "complete" ? "" : stateLabels[summary.state])
    : "Loading evaluation";
  const diagnostic = run.plan?.preview?.proposal.evaluation_mode === "exact_only";
  const status = diagnostic ? "Exact-only diagnostic" : unified ? unifiedStatus(run, publication, assessment) : standardStatus;
  const designName = run.agent_design?.name;

  if (!run.benchmark_v4 && run.benchmark) return <ProtocolEvaluation benchmark={run.benchmark} runNumber={runNumber} designName={designName} />;

  return (
    <EvaluationPanel runNumber={runNumber} designName={designName} busy={waiting}>
      <div className="evaluation-toolbar">
        {run.plan?.preview?.proposal.evaluation_mode && complete && <p className="evaluation-state">Graph generation complete</p>}
        {status && <p role="status" className="evaluation-state">{status}</p>}
        <EvaluationControls scope={scope} actions={actions} />
      </div>
      <EvaluationCards run={run} scope={scope.value} evaluation={complete && published ? summary : undefined}
        waiting={waiting} published={published} showAll={unified} />
      {complete && published && summary && summary.reliability_policy && <ReliabilityNotes summary={summary} />}
      {complete && error && !summary && <p role="alert">{error}</p>}
      {complete && published && summary && <Disclosure label="Quotation context">
        <QuotationContext key={`${run.id}:${summary.state}`} runId={run.id} />
      </Disclosure>}
    </EvaluationPanel>
  );
}

function unifiedStatus(run: RunDetail, publication: ScorePublication, assessment?: AssessmentRead) {
  const summary = assessment?.summary;
  if (summary?.evaluation_hold) return summary.evaluation_hold.reason;
  if (summary?.campaign_stop) return summary.campaign_stop;
  if (summary?.state === "pending") return "Canonical semantic evaluation pending · conservative bounds";
  if (run.plan?.preview?.proposal.evaluation_mode === "semantic" && summary?.state === "complete")
    return "Canonical semantic evaluation complete";
  if (awaitingRunScores(run.lifecycle)) return "";
  if (publication === "loading") return "Loading published evaluation";
  if (assessment?.error) {
    return publication === "published" ? "Refresh delayed. Showing the last verified evaluation." : "Evaluation unavailable";
  }
  if (publication === "published") {
    return assessment?.summary?.state === "complete_with_failures" ? publishedWithFailures(assessment.summary) : "";
  }
  if (run.lifecycle === "frozen") return "Run is frozen and awaiting execution.";
  if (run.lifecycle === "stopped") return "Evaluation stopped · progress retained";
  if (run.lifecycle === "interrupted") return "Evaluation interrupted · progress retained";
  return "Evaluation incomplete · progress retained";
}

function publishedWithFailures(summary: SemanticRunSummary) {
  const outcomes = summary.target_summary.semantic_outcomes;
  const failures = (outcomes.invalid_judgment ?? 0) + (outcomes.provider_failed ?? 0) + (outcomes.request_over_limit ?? 0);
  return failures ? `Evaluation published with ${countLabel(failures, "evidence assessment failure")}`
    : "Evaluation published with evidence assessment failures";
}

export function EvaluationPanel({ runNumber, label, designName, children, busy }: {
  runNumber?: number; label?: string; designName?: string; children: ReactNode; busy?: boolean;
}) {
  const heading = useId();
  return <section className="benchmark-run-summary" aria-labelledby={heading} aria-busy={busy || undefined}>
    <header className="evaluation-heading">
      <h2 id={heading}>PCG Evaluation</h2>
      {(label || runNumber !== undefined) && <div className="evaluation-run-label" aria-live="polite" aria-atomic="true">
        <span>{label ?? `Run ${runNumber}`}</span>{designName && <> · <strong>{designName}</strong></>}
      </div>}
    </header>
    {children}
  </section>;
}

function ProtocolEvaluation({ benchmark, runNumber, designName }: { benchmark: BenchmarkRun; runNumber: number; designName?: string }) {
  const { cohort } = benchmark;
  const basis = `${cohort.planned_conditions} Environment Conditions`;
  const score = { label: "All-condition Graph F1", rate: cohort.all_condition_micro_f1, basis, description: "Relationship correctness" };
  const proof = { label: evidenceMetricLabels.complete_proof, rate: cohort.planned_proofs > 0 ? cohort.complete_proofs / cohort.planned_proofs : null,
    basis: `${cohort.complete_proofs}/${cohort.planned_proofs} formal targets`, description: "All members of an approved proof matched" };
  return <EvaluationPanel runNumber={runNumber} designName={designName}>
    <p className="evaluation-state">Evaluation Protocol v1 · {basis}</p>
    <div className="evaluation-performance" role="group" aria-label="Performance metrics">
      <PerformanceMetricCard metric={score} loading={false} detailLabel="Relationship confusion matrix">
        <RunRelationshipMatrix counts={cohort.all_conditions} expectedEdgesWithoutGraph={cohort.expected_edges_without_graph} />
      </PerformanceMetricCard>
      {proof.rate !== null && <dl className="evaluation-performance-value"><MetricValues metric={proof} loading={false} /></dl>}
    </div>
  </EvaluationPanel>;
}

type MetricValue = { label: string; rate: number | null; basis: string; description: string; bound?: SemanticScoreBound; note?: string };

function evaluationMetrics(
  scope: GraphScope,
  graph: DeliveredGraphMetrics | null | undefined,
  evaluation?: SemanticRunSummary,
  run?: RunDetail,
): MetricValue[] {
  const qualifiedInputs = run?.quality?.qualified_inputs ?? run?.benchmark_v4?.qualified?.inputs ?? evaluation?.graph_f1?.inputs;
  const graphBasis = graph ? graphScopeLabel(scope, graph.inputs, qualifiedInputs) : "";
  const adjusted = evaluation?.evidence_adjusted_f1;
  const summary = evaluation?.target_summary;
  const support = summary?.evidence_support;
  const completion = summary?.proof_completion;
  const coverage = summary?.multi_source_evidence_coverage;
  const exactProof = run?.quality?.complete_proof;
  const exactCoverage = run?.quality?.joint_only_coverage;
  const bounds = evaluation?.reliability_policy ? evaluation.score_bounds : undefined;
  const adjustedBound = bounds?.evidence_adjusted_f1;
  const hasAdjustedRange = adjustedBound?.lower != null && adjustedBound.upper != null && adjustedBound.lower !== adjustedBound.upper;
  return [
    {
      label: evidenceMetricLabels[scope], rate: graph?.f1 ?? null, basis: graphBasis,
      description: "Relationship correctness",
    },
    {
      label: evidenceMetricLabels.evidence_adjusted, rate: adjusted?.f1 ?? null,
      bound: adjustedBound,
      basis: adjusted && evaluation
        ? `${countLabel(adjusted.incomplete_recovered_proofs, "incomplete recovered proof")} · ${adjustmentBasis(evaluation.state)}`
        : "",
      description: "Relationship correctness with a penalty for incomplete proof",
      note: hasAdjustedRange ? "The lower score reflects confirmed Evidence. The upper score includes possible credit from unresolved checks." : undefined,
    },
    {
      label: evidenceMetricLabels.evidence_support, rate: support?.rate ?? null,
      bound: bounds?.evidence_support,
      basis: support ? `${support.count}/${support.targets} formal targets` : "",
      description: "At least one required member matched",
    },
    {
      label: evidenceMetricLabels.complete_proof, rate: completion?.rate ?? exactProof?.rate ?? null,
      bound: bounds?.proof_completion,
      basis: completion ? `${completion.count}/${completion.targets} formal targets`
        : exactProof?.rate != null ? `${exactProof.complete}/${exactProof.targets} formal targets` : "",
      description: "All members of an approved alternative matched",
    },
    {
      label: evidenceMetricLabels.joint_only_coverage, rate: coverage?.mean ?? exactCoverage?.mean ?? null,
      bound: bounds?.multi_source_coverage,
      basis: coverage ? `${number.format(coverage.matched_target_equivalents)}/${coverage.targets} target-equivalents`
        : exactCoverage ? `${exactCoverage.targets} Multi-Source targets` : "",
      description: "Mean best-alternative coverage",
    },
  ];
}

function adjustmentBasis(state: SemanticRunSummary["state"]) {
  if (state === "pending") return "Canonical evaluation pending";
  return state === "exact_only" ? "Exact-only diagnostic" : "Exact and equivalent";
}

function EvaluationCards({ run, evaluation, waiting, scope, published, showAll }: {
  run: RunDetail;
  scope: GraphScope;
  evaluation?: SemanticRunSummary;
  waiting: boolean;
  published: boolean;
  showAll: boolean;
}) {
  const evidenceGraph = evaluation?.graph_f1;
  const graphVerified = published || (run.plan?.preview.proposal.evaluation_mode && run.benchmark_v4?.state === "complete");
  const graph = graphVerified ? scopedGraph(scope, run.benchmark_v4, run.quality, evidenceGraph) : undefined;
  const [graphMetric, adjustedMetric, ...evidence] = evaluationMetrics(scope, graph, evaluation, published ? run : undefined);
  const supporting = evidence.filter(metric => metric.rate !== null || waiting || showAll);
  const qualifiedMissingEdges = run.benchmark?.cohort.expected_edges_without_graph;
  return (
    <>
      <div className="evaluation-performance" role="group" aria-label="Performance metrics">
        {(graphMetric.rate !== null || waiting || showAll) && <PerformanceMetricCard metric={graphMetric} loading={waiting} detailLabel={published ? "Relationship confusion matrix" : undefined}>
          {graph ? <EvaluationRelationshipMatrix graph={graph} scope={graphMetric.basis}
            expectedEdgesWithoutGraph={scope === "qualified_graph" ? qualifiedMissingEdges : undefined} />
            : <p>{waiting ? "Loading graph counts…" : "Graph counts are unavailable for this Run."}</p>}
        </PerformanceMetricCard>}
        {(adjustedMetric.rate !== null || waiting || showAll) && <PerformanceMetricCard metric={adjustedMetric} loading={waiting}
          detailLabel={published ? "Evidence-aware confusion matrix" : undefined}
          scope={evidenceGraph ? `${evidenceGraph.inputs} qualified Conditions` : "Qualified Conditions"}>
          {evidenceGraph && evaluation.evidence_adjusted_f1 && evaluation.proof_population
            ? <EvaluationRelationshipMatrix graph={evidenceGraph} evaluation={evaluation}
              scope={graphScopeLabel("qualified_graph", evidenceGraph.inputs)} expectedEdgesWithoutGraph={qualifiedMissingEdges} />
            : <p>{waiting ? "Loading evidence breakdown…" : "The evidence breakdown is unavailable for this Run."}</p>}
        </PerformanceMetricCard>}
      </div>
      {run.benchmark_v4 && <details className="evaluation-score-guide">
        <summary>How to read these scores</summary>
        <p>Benchmark v4 uses synthetic inputs. Qualified Conditions have frozen documentary reference keys. Combined Graph F1 also includes U8 when present, using its separate consensus reference. The Evidence metrics use the qualified cohort.</p>
      </details>}
      {supporting.length > 0 && <>
        <h3 className="evaluation-metric-heading">Supporting evidence metrics <small>Qualified Conditions</small></h3>
        <dl className="quality-card-grid evaluation-evidence" aria-label="Supporting evidence metrics">
          {supporting.map((metric) => <div key={metric.label}><MetricValues metric={metric} loading={waiting} /></div>)}
        </dl>
      </>}
    </>
  );
}

export function PerformanceMetricCard({ metric, loading, detailLabel, children, scope }: {
  metric: MetricValue; loading: boolean; detailLabel?: string; children: ReactNode; scope?: string;
}) {
  const detailId = useId();
  const [expanded, setExpanded] = useState(false);
  return (
    <div className="evaluation-performance-card">
      <dl className="evaluation-performance-value"><MetricValues metric={metric} loading={loading} scope={scope} /></dl>
      <div className="evaluation-performance-detail">{detailLabel && <>
        <button type="button" aria-expanded={expanded} aria-controls={detailId}
          onClick={() => setExpanded(open => !open)}>
          {detailLabel}
        </button>
        <div id={detailId} className="evaluation-performance-content" hidden={!expanded}>
          {children}
        </div>
      </>}</div>
    </div>
  );
}

export function MetricValues({ metric: { label, rate, basis, description, bound, note }, loading, scope }: {
  metric: MetricValue; loading: boolean; scope?: string;
}) {
  return <>
    <dt>{label}</dt>
    <dd>{loading && rate === null ? <ScoreLoading quiet /> : bound ? scoreBoundLabel(bound) : percentMetric(rate)}</dd>
    <dd className="quality-scope">{description}{scope && <small>{scope}</small>}{basis && <small>{basis}</small>}
      {note && <small className="evaluation-score-note">{note}</small>}
    </dd>
  </>;
}

function scoreBoundLabel(bound: SemanticScoreBound) {
  if (bound.lower === null || bound.upper === null) return "Unavailable";
  if (bound.lower === bound.upper) return percentMetric(bound.lower);
  return `${percentMetric(bound.lower)}–${percentMetric(bound.upper)}`;
}

function ReliabilityNotes({ summary }: { summary: SemanticRunSummary }) {
  if (!summary.reliability_policy) return null;
  return <Disclosure label="Assessment warnings and recoveries">
    <p>Evaluation policy {summary.reliability_policy}</p>
    {summary.campaign_stop && <p role="alert">Campaign stopped: {summary.campaign_stop}</p>}
    <ReliabilityWarnings warnings={summary.warnings ?? []} />
  </Disclosure>;
}

function ReliabilityWarnings({ warnings }: { warnings: SemanticRunSummary["warnings"] }) {
  if (!warnings?.length) return <p>No unresolved assessment warnings.</p>;
  return <ul className="semantic-reliability-warnings">{warnings.map((warning, index) => (
    <li key={`${warning.comparison_id}:${index}`}>
      <strong>{warning.condition} · {warning.status}</strong>
      <p>{warning.message}</p>
      {warning.recovery && <details>
        <summary>Recovery provenance</summary>
        <pre>{JSON.stringify(warning.recovery, null, 2)}</pre>
      </details>}
    </li>
  ))}</ul>;
}

function EvidenceCounts({ summary }: { summary: SemanticSummary }) {
  const judgedPairs = Object.values(summary.pair_verdicts).reduce((total, count) => total + count, 0);
  const gaps = assessmentGaps(summary.semantic_outcomes);
  const pairCoverage = summary.candidate_pairs
    ? `${judgedPairs}/${summary.candidate_pairs} eligible pairs judged`
    : "No eligible pairs to judge";
  return (
    <dl className="semantic-diagnostics">
      <div>
        <dt>Judgment Coverage</dt>
        <dd>{pairCoverage} · {summary.pair_verdicts["Partially Equivalent"] ?? 0} partially equivalent
          {gaps && ` · ${gaps}`}</dd>
      </div>
      <div>
        <dt>Required evidence members</dt>
        <dd>{summary.exact_matched_members} exact · {summary.additional_matched_members} equivalent added · {summary.unmatched_required_members} unmatched
          {" · "}{countLabel(summary.newly_completed_proofs, "newly completed proof")}</dd>
      </div>
    </dl>
  );
}

function countLabel(count: number, label: string) {
  return `${count} ${label}${count === 1 ? "" : "s"}`;
}

function assessmentGaps(outcomes: SemanticSummary["semantic_outcomes"]) {
  return Object.entries(outcomes)
    .filter(([state, count]) => state !== "judged" && state !== "no_eligible_comparison" && count > 0)
    .map(([state, count]) => {
      const label = statuses[state as keyof typeof statuses].toLowerCase();
      return `${count} ${count === 1 || state === "unattempted" || state === "awaiting_receipt" ? label : `${label}s`}`;
    }).join(" · ");
}

function ExecutionUsage({ operations }: { operations: SemanticOperations }) {
  return <p className="semantic-usage">{operations.reserved_attempts}/{operations.planned_attempts} attempts reserved · {operations.reused_judgments} reused ·{" "}
    {operations.known_estimated_peak_usd == null ? "No usage estimate" : `${usd.format(operations.known_estimated_peak_usd)} estimated at peak rates`}
    {operations.reserved_attempts_without_usage > 0 && ` · ${operations.reserved_attempts_without_usage} without usage`}
    {operations.mean_latency_seconds != null && ` · ${operations.mean_latency_seconds.toFixed(1)}s mean latency`}</p>;
}

function relationship([from, label, to]: SemanticTransition["edge"]) {
  return `${from} · ${label.replaceAll("_", " ")} · ${to}`;
}

export function PCGEvaluationComparison({ left, right, scope, benchmark }: {
  left: string;
  right: string;
  scope: GraphScope;
  benchmark: BenchmarkV4Comparison;
}) {
  const [all, setAll] = useState(false);
  const caveatId = useId();
  const load = useCallback((signal: AbortSignal) => compareEvaluations(left, right, signal), [left, right]);
  const { data, error, retry } = useRead(load);
  if (!data) return <ReadState error={error} retry={retry} />;
  const rows = all ? data.transitions : data.transitions.filter(changed);
  const sealed = data.sealed_projection;
  const comparisonLeft = sealed ? { ...data.left, state: sealed.left_state } : data.left;
  const comparisonRight = sealed ? { ...data.right, state: sealed.right_state } : data.right;
  const hasEvidenceCaveat = !data.comparable && !sealed;
  return (
    <>
      {sealed && <p role="status">This comparison uses the verified sealed canonical scores. Individual quotation diagnostics retain their original assessment contracts.</p>}
      {hasEvidenceCaveat && <p id={caveatId}>{data.evaluator === null
        ? "These Runs have different evidence-judge commitments. Their evidence scores are descriptive and evidence metric changes are unavailable."
        : "Published evidence scores are descriptive while either assessment has warnings. Evidence metric changes require compatible, complete assessments."}</p>}
      <EvaluationComparisonTable left={comparisonLeft} right={comparisonRight} comparable={data.comparable || !!sealed}
        pairedBounds={sealed?.paired_bounds ?? data.paired_bounds} sealed={sealed} scope={scope} benchmark={benchmark}
        caveatId={hasEvidenceCaveat ? caveatId : undefined} />
      {[comparisonLeft, comparisonRight].map((side, index) => (
        <p key={side.run_id}>{index ? "Selected Run" : "Comparison Run"} · {stateLabels[side.state]}
          {side.evaluation_hold && ` · ${side.evaluation_hold.reason}`}</p>
      ))}
      <button className="secondary" onClick={retry}>Refresh comparison</button>
      <Disclosure label="Evidence comparison diagnostics">
        {(data.left.reliability_policy || data.right.reliability_policy) && <p>
          Reliability policy {data.right.reliability_policy ?? data.left.reliability_policy}. Score intervals include unresolved member judgments.
        </p>}
        {data.campaign_stop && <p role="alert">Campaign stopped: {data.campaign_stop}</p>}
        <div className="semantic-comparison">
          <div>
            <h4>Comparison Run</h4>
            <EvidenceCounts summary={data.left.target_summary} />
            {data.left.operations && <ExecutionUsage operations={data.left.operations} />}
            {data.left.reliability_policy && <ReliabilityWarnings warnings={data.left.warnings} />}
          </div>
          <div>
            <h4>Selected Run</h4>
            <EvidenceCounts summary={data.right.target_summary} />
            {data.right.operations && <ExecutionUsage operations={data.right.operations} />}
            {data.right.reliability_policy && <ReliabilityWarnings warnings={data.right.warnings} />}
          </div>
        </div>
        {data.comparable && <>
          <p>{data.paired_valid_targets}/{data.formal_targets} formal targets have valid judgments in both Runs.</p>
          <label className="semantic-filter"><input type="checkbox" checked={all} onChange={(event) => setAll(event.target.checked)} />
            Show every formal target
          </label>
          <p role="status">{rows.length} of {data.formal_targets} formal targets</p>
          {rows.map((row) => (
            <details className="semantic-target" key={row.id}>
              <summary>{row.condition} · {relationship(row.edge)}</summary>
              <p>{outcome(row.left)} → {outcome(row.right)}</p>
              {row.changed_members.length > 0 && <ul>{row.changed_members.map((member) => (
                <li key={member.member_id}><strong>{member.member_id} · {member.left} → {member.right}</strong> · Source <code>{member.source_id}</code><br />
                  {member.quotation}</li>
              ))}</ul>}
            </details>
          ))}
        </>}
      </Disclosure>
    </>
  );
}

function EvaluationComparisonTable({ left, right, comparable, pairedBounds, sealed, scope, benchmark, caveatId }: {
  left: SemanticRunSummary; right: SemanticRunSummary; comparable: boolean;
  pairedBounds?: SemanticScoreBounds | null;
  sealed?: SealedSemanticProjection | null;
  scope: GraphScope; benchmark: BenchmarkV4Comparison;
  caveatId?: string;
}) {
  const leftGraph = scopedGraph(scope, benchmark.left, benchmark.left_quality, left.graph_f1);
  const rightGraph = scopedGraph(scope, benchmark.right, benchmark.right_quality, right.graph_f1);
  const comparisonMetrics = evaluationMetrics(scope, leftGraph, left);
  return (
    <div className="table-scroll semantic-metric-comparison">
      <table aria-describedby={caveatId}>
        <caption>PCG Evaluation comparison</caption>
        <thead><tr>
          <th scope="col">Metric</th>
          <th scope="col">Comparison Run<small>{stateLabels[left.state]}</small></th>
          <th scope="col">Selected Run<small>{stateLabels[right.state]}</small></th>
          <th scope="col">Change</th>
        </tr></thead>
        <tbody>{evaluationMetrics(scope, rightGraph, right).map((metric, index) => {
          const before = comparisonMetrics[index];
          const key = pairedMetricKeys[index];
          const sealedBounds = key && sealed ? [sealed.left_bounds[key], sealed.right_bounds[key]] : undefined;
          return (
            <tr key={metric.label}>
              <th scope="row">{metric.label}</th>
              {[before, metric].map(({ rate, basis, bound }, side) => {
                const score = sealedBounds?.[side] ?? bound;
                return <td key={side}>
                  <strong>{score ? scoreBoundLabel(score) : percentMetric(rate)}</strong>
                  <small>{sealedBounds ? "Sealed canonical evaluation" : basis}</small>
                </td>;
              })}
              <td>{pairedMetricDelta(index, pairedBounds, before.rate, metric.rate, comparable)}</td>
            </tr>
          );
        })}</tbody>
      </table>
    </div>
  );
}

const pairedMetricKeys: Partial<Record<number, keyof SemanticScoreBounds>> = {
  1: "evidence_adjusted_f1",
  2: "evidence_support",
  3: "proof_completion",
  4: "multi_source_coverage",
};

function pairedMetricDelta(
  index: number,
  bounds: SemanticScoreBounds | null | undefined,
  before: number | null,
  after: number | null,
  comparable: boolean,
) {
  const key = pairedMetricKeys[index];
  const bound = key ? bounds?.[key] : undefined;
  if (bound) return percentagePointBound(bound);
  return index === 0 || comparable ? percentagePointChange(before, after) : "Unavailable";
}

function percentagePointBound(bound: SemanticScoreBound) {
  if (bound.lower === null || bound.upper === null) return "Unavailable";
  const format = (value: number) => `${value > 0 ? "+" : ""}${(value * 100).toFixed(2)} pp`;
  if (bound.lower === bound.upper) return format(bound.lower);
  return `${format(bound.lower)} to ${format(bound.upper)}`;
}

function percentagePointChange(before: number | null, after: number | null) {
  if (before === null || after === null) return "Unavailable";
  const change = 100 * (after - before);
  return `${change > 0 ? "+" : ""}${change.toFixed(2)} pp`;
}

function outcome(value: SemanticOutcome) {
  return `${value.complete ? "Complete proof" : "Incomplete proof"} · ${statuses[value.status]}${value.reused ? " (reused)" : ""}`;
}

function changed(row: SemanticTransition) {
  return row.left.status !== row.right.status || row.left.complete !== row.right.complete ||
    row.left.exact_outcome !== row.right.exact_outcome || row.changed_members.length > 0;
}
