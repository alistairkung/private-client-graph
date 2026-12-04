import { useCallback } from "react";
import { percentMetric } from "../../src/shared/research/presentation";
import type { ArchitectureBaselineRow, ArchitectureComparison, ArchitectureReferenceRateStage, DenseRunInspection, LexicalDenseRunInspection, SemanticScoreBound, SemanticScoreBounds } from "../shared/contracts";
import { ReadState } from "../shared/presentation";
import { useRead } from "../shared/useRead";
import { getArchitectureBaseline, getHybridStudy } from "./api";
import { WorkbenchFrame } from "./WorkbenchFrame";
import { CIBenchmarkCost } from "./CIBenchmarkCost";
import "./architecture-baseline.css";

const format = new Intl.NumberFormat("en", { maximumFractionDigits: 3 });
const usd = new Intl.NumberFormat("en", { style: "currency", currency: "USD", maximumFractionDigits: 4 });

export function ArchitectureBaseline() {
  const load = useCallback((signal: AbortSignal) => getArchitectureBaseline(signal), []);
  const { data, error, retry } = useRead(load);

  if (!data) return <WorkbenchFrame title="Benchmark v4 architecture baseline" back="#experiments=1">
    <ReadState error={error} retry={retry} />
    {error && <>
      <CIBenchmarkCost />
      <HybridReflectionResults />
    </>}
  </WorkbenchFrame>;

  return <WorkbenchFrame title="Benchmark v4 architecture baseline" back="#experiments=1"
    summary="Retained, compatible Agent Design results. Qualified Conditions and U8 use separate reference methods.">
    {data.state === "incomplete" && <p role="status">Baseline inventory is incomplete. Available verified Run results are shown below.</p>}
    {data.characterization && <p role="status">
      BM25 characterization {data.characterization.state.replaceAll("_", " ")} · Q8 progression {data.characterization.progression}
    </p>}
    {data.dense_characterization && <section aria-label="Dense characterization">
      <p role="status">Dense characterization · Q8 progression {data.dense_characterization.progression}</p>
      {data.dense_characterization.progression === "failed" && <p>Full-context Hybrid Reconciliation remains the recommended quality incumbent.</p>}
      {[...data.dense_characterization.failed_gates, ...data.dense_characterization.inconclusive_gates].map(gate =>
        <p key={gate}>{gate.replaceAll("_", " ")}</p>)}
    </section>}
    {data.lexical_dense_characterization && <section aria-label="Lexical–dense characterization">
      <p role="status">Lexical–dense characterization · Q8 progression {data.lexical_dense_characterization.progression}</p>
      {[...data.lexical_dense_characterization.failed_gates, ...data.lexical_dense_characterization.inconclusive_gates].map(gate =>
        <p key={gate}>{gate.replaceAll("_", " ")}</p>)}
    </section>}
    <p className="architecture-baseline-campaign">
      Supplementary semantic campaign: {data.campaign.reserved_attempts}/{data.campaign.maximum_attempts} attempts reserved · conservative incurred-cost bound {usd.format(Number(data.campaign.bound_usd))} · authorized ceiling {usd.format(Number(data.campaign.authorized_usd))}
    </p>
    {data.campaign.stop && <p role="alert">Campaign stop: {data.campaign.stop}</p>}
    <details className="architecture-baseline-commitments">
      <summary>Verified evaluator and reference commitments</summary>
      <p>{data.roster.qualified_conditions} qualified Conditions · {data.roster.formal_targets} formal targets · {data.roster.multi_source_targets} Multi-Source targets · {data.roster.u8} reported separately</p>
      <dl><div><dt>Pair contract</dt><dd>{data.evaluation.contract}</dd></div>
        <div><dt>Reliability policy</dt><dd>{data.evaluation.policy}</dd></div>
        <div><dt>Judge prompt</dt><dd><code>{data.evaluation.prompt_sha256}</code></dd></div>
        <div><dt>Benchmark roster</dt><dd><code>{data.evaluation.roster_sha256}</code></dd></div>
        <div><dt>Qualified reference</dt><dd><code>{data.evaluation.qualified_reference_sha256}</code></dd></div>
        <div><dt>Scorer</dt><dd><code>{data.evaluation.scorer_sha256}</code></dd></div>
      </dl>
    </details>
    {data.rows.length === 0 ? <p role="status">No compatible retained Runs are available for this baseline.</p> : <>
      <Leaderboard rows={data.rows} />
      <div className="architecture-baseline-table-scroll" role="region" aria-label="Architecture baseline comparison" tabIndex={0}>
        <table className="architecture-baseline-table">
          <caption>Compatible Benchmark v4 results, grouped by registered architecture</caption>
          <thead><tr>
            <th scope="col">Architecture</th><th scope="col">Arm</th><th scope="col">Semantic assessment</th><th scope="col">Qualified Graph F1</th>
            <th scope="col">Evidence-Adjusted F1</th><th scope="col">Evidence Support</th>
            <th scope="col">Proof Completion</th><th scope="col">Multi-Source Coverage</th><th scope="col">U8 · separate reference</th>
          </tr></thead>
          <tbody>{data.rows.map((row) => <ArchitectureRow key={`${row.architecture}:${row.arm}:${row.run_id}`} row={row} />)}</tbody>
        </table>
      </div>
      <PairedComparisons comparisons={data.comparisons} rows={data.rows} />
      {data.rows.map((row) => <ArchitectureDetails key={`${row.architecture}:${row.arm}:${row.run_id}:details`} row={row}
        inspection={data.lexical_dense_characterization?.runs.find(run => run.run_id === row.run_id)
          ?? data.dense_characterization?.runs.find(run => run.run_id === row.run_id)} />)}
    </>}
    <CIBenchmarkCost />
    <HybridReflectionResults />
  </WorkbenchFrame>;
}

function HybridReflectionResults() {
  const load = useCallback((signal: AbortSignal) => getHybridStudy(signal), []);
  const { data, error, retry } = useRead(load);
  if (error) return <ReadState error={error} retry={retry} />;
  if (!data) return null;
  return <section aria-labelledby="hybrid-reflection-results">
    <h2 id="hybrid-reflection-results">Hybrid Reflection research</h2>
    <div className="architecture-baseline-table-scroll" role="region" aria-label="Hybrid Reflection comparison" tabIndex={0}>
      <table className="architecture-baseline-table">
        <thead><tr>
          <th scope="col">Treatment and arm</th><th scope="col">Qualified Graph F1</th>
          <th scope="col">Evidence-Adjusted F1</th><th scope="col">Evidence Support</th>
          <th scope="col">Proof Completion</th><th scope="col">Multi-Source Coverage</th>
          <th scope="col">U8 F1</th><th scope="col">Canary safety</th>
          <th scope="col">Documentary quality</th><th scope="col">Architecture progression</th>
        </tr></thead>
        <tbody>{data.rows.map(row => <tr key={row.run_id}>
          <th scope="row"><a href={`#workspace=${data.experiment_id}&run=${row.run_id}`}>{row.name} · Arm {row.findings.arm}</a></th>
          <td>{percentMetric(row.graph_f1)}<small>{row.graphs_published}/34 graphs published</small></td>
          <td><ScoreBound bound={row.semantic.evidence_adjusted_f1} /></td>
          <td><ScoreBound bound={row.semantic.evidence_support} /></td>
          <td><ScoreBound bound={row.semantic.proof_completion} /></td>
          <td><ScoreBound bound={row.semantic.multi_source_coverage} /></td>
          <td>{row.u8_f1 === null ? "Unavailable" : percentMetric(row.u8_f1)}</td>
          <td>{row.findings.canary_safety}</td><td>{row.findings.documentary_quality}</td><td>{row.findings.progression}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}

const headlineColumns = [
  ["evidence_adjusted_f1", "Evidence-Adjusted F1"], ["evidence_support", "Evidence Support"],
  ["proof_completion", "Proof Completion"], ["multi_source_coverage", "Multi-Source Coverage"],
] as const;

function Leaderboard({ rows }: { rows: ArchitectureBaselineRow[] }) {
  const designRows = new Map<string, ArchitectureBaselineRow[]>();
  for (const row of rows) {
    const key = `${row.architecture}:${row.version}`;
    designRows.set(key, [...(designRows.get(key) ?? []), row]);
  }
  const designs = [...designRows.entries()].filter(([, arms]) => arms.length === 2 && arms[0].arm !== arms[1].arm)
    .map(([key, arms]) => ({
    key, label: `${arms[0].label} v${arms[0].version}`,
    f1: arms.reduce((sum, row) => sum + row.qualified_graph.f1, 0) / arms.length, arms,
  })).sort((a, b) => b.f1 - a.f1 || a.label.localeCompare(b.label));
  if (!designs.length) return null;
  return <section>
    <h2>Architecture leaderboard</h2>
    <div className="architecture-baseline-table-scroll" role="region" aria-label="Architecture leaderboard" tabIndex={0}>
      <table className="architecture-baseline-table">
        <caption>Equal-weight means across Arms A and B, sorted by Qualified Graph F1</caption>
        <thead><tr><th scope="col">Architecture</th><th scope="col" aria-sort="descending">Qualified Graph F1</th>
          {headlineColumns.map(([key, label]) => <th key={key} scope="col">{label}</th>)}
        </tr></thead>
        <tbody>{designs.map((design) => <tr key={design.key}>
          <th scope="row">{design.label}
            <small>{canonicalStatus(design.arms)}</small></th><td>{percentMetric(design.f1)}</td>
          {headlineColumns.map(([metric]) => <td key={metric}><ScoreBound bound={meanBound(design.arms, metric)} /></td>)}
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}

function canonicalStatus(rows: ArchitectureBaselineRow[]) {
  if (rows.some(row => row.semantic.state === "exact_only")) return "Exact-only diagnostic";
  if (rows.some(row => row.semantic.state === "pending")) return "Canonical evaluation pending";
  return rows.some(row => Object.values(row.semantic.score_bounds).some(bound => !bound.determinate))
    ? "Canonical evaluation settled with bounds" : "Canonical scores complete";
}

function meanBound(arms: ArchitectureBaselineRow[], metric: keyof SemanticScoreBounds): SemanticScoreBound {
  if (arms.some(row => row.semantic.state === "exact_only"))
    return { lower: null, upper: null, determinate: false };
  const bounds = arms.map((row) => row.semantic.score_bounds[metric]);
  if (bounds.some((bound) => bound.lower === null || bound.upper === null)) {
    return { lower: null, upper: null, determinate: false };
  }
  return {
    lower: bounds.reduce((sum, bound) => sum + (bound.lower ?? 0), 0) / bounds.length,
    upper: bounds.reduce((sum, bound) => sum + (bound.upper ?? 0), 0) / bounds.length,
    determinate: bounds.every((bound) => bound.determinate),
  };
}

function ArchitectureRow({ row }: { row: ArchitectureBaselineRow }) {
  return <tr>
    <th scope="row"><strong>{row.label} v{row.version}</strong><small>{row.architecture}</small></th>
    <td>{row.arm}</td>
    <td>{row.semantic.state.replaceAll("_", " ")}<small>{row.semantic.warnings.length} warnings</small></td>
    <td>{percentMetric(row.qualified_graph.f1)}<small>{row.qualified_graph.valid_graphs}/{row.qualified_graph.inputs} graphs published</small></td>
    <td><ScoreBound bound={row.semantic.score_bounds.evidence_adjusted_f1} /></td>
    <td><ScoreBound bound={row.semantic.score_bounds.evidence_support} /></td>
    <td><ScoreBound bound={row.semantic.score_bounds.proof_completion} /></td>
    <td><ScoreBound bound={row.semantic.score_bounds.multi_source_coverage} /></td>
    <td><U8Summary row={row} /></td>
  </tr>;
}

function ScoreBound({ bound }: { bound: SemanticScoreBound }) {
  if (bound.lower === null || bound.upper === null) return <>Unavailable</>;
  const label = bound.lower === bound.upper ? percentMetric(bound.lower)
    : `${percentMetric(bound.lower)}–${percentMetric(bound.upper)}`;
  return <>{label}{!bound.determinate && <small>Conservative range</small>}</>;
}

function U8Summary({ row }: { row: ArchitectureBaselineRow }) {
  const u8 = row.u8;
  return <>{u8.f1 === null ? u8.outcome : percentMetric(u8.f1)}
    <small>{u8.matched_citations === null ? "Citation match unavailable" : `${u8.matched_citations}/${u8.reference_citations} citations`}</small>
  </>;
}

type RetrievalInspection = DenseRunInspection | LexicalDenseRunInspection;

function ArchitectureDetails({ row, inspection }: { row: ArchitectureBaselineRow; inspection?: RetrievalInspection }) {
  const operations = row.operations.graph;
  const judge = row.operations.judge;
  return <details className="architecture-baseline-details">
    <summary>{row.label} v{row.version} · Run {row.run_id} · assessment {row.semantic.state}</summary>
    {inspection && <p><a href={`#workspace=${inspection.experiment_id}&run=${row.run_id}`}>Inspect Arm {row.arm} Run</a></p>}
    <div className="architecture-baseline-detail-grid">
      <section aria-label={`${row.label} per-Matter graph results`}>
        <h2>Per-Matter graph results</h2>
        {row.matters ? <div className="table-scroll" tabIndex={0} role="region" aria-label={`${row.label} Matter results`}>
          <table><thead><tr><th scope="col">Matter</th><th scope="col">Graph F1</th><th scope="col">Published</th><th scope="col">Conditions</th><th scope="col">F1 change</th><th scope="col">Publication change</th><th scope="col">Failure conditions</th></tr></thead>
            <tbody>{row.matters.map((result) => <tr key={result.matter}>
              <th scope="row">{result.matter}</th><td>{percentMetric(result.graph_f1)}</td>
              <td>{result.published}/{result.conditions}</td><td>{result.conditions}</td><td>{delta(result.graph_f1_delta)}</td>
              <td>{countDelta(result.publication_delta)}</td><td>{result.worst_failure_conditions.map(failure => `${failure.condition} (${failure.outcome})`).join(", ") || "None recorded"}</td>
            </tr>)}</tbody>
          </table>
        </div> : <p>Per-Matter breakdown is unavailable in this baseline response.</p>}
      </section>
      <section>
        <h2>{inspection ? "Pipeline accounting" : "Graph execution"}</h2>
        <dl className="architecture-baseline-usage">
          <div><dt>Incremental provider cost</dt><dd>{cost(operations.incremental.estimated_cost)}</dd></div>
          <div><dt>{inspection ? "Reconciliation at the reference rate" : "Incremental reference-rate cost"}</dt>
            <dd>{referenceCost(row.operations.reference_rate_cost.incremental)}</dd></div>
          {inspection && operations.reconciliation && <div><dt>Reconciliation tokens</dt>
            <dd>{count(operations.reconciliation.tokens.input_tokens)} input · {count(operations.reconciliation.tokens.output_tokens)} output · {count(operations.reconciliation.tokens.cached_tokens)} cached</dd>
          </div>}
          <div><dt>Full pipeline provider cost</dt><dd>{cost(operations.full_pipeline.estimated_cost)}</dd></div>
          <div><dt>Attempts</dt><dd>{operations.full_pipeline.attempts} · {operations.full_pipeline.unpriced_attempts} unpriced</dd></div>
          <div><dt>Input tokens</dt><dd>{count(operations.full_pipeline.tokens.input_tokens)}</dd></div>
          <div><dt>Output tokens</dt><dd>{count(operations.full_pipeline.tokens.output_tokens)}</dd></div>
          <div><dt>Cached tokens</dt><dd>{count(operations.full_pipeline.tokens.cached_tokens)}</dd></div>
          <div><dt>Provider time</dt><dd>{seconds(operations.full_pipeline.provider_seconds)}</dd></div>
          <div><dt>{inspection ? "Pipeline latency excluding local retrieval" : "End-to-end latency"}</dt><dd>{seconds(operations.full_pipeline_seconds)}</dd></div>
          <div><dt>Inherited extraction cost</dt><dd>{cost(operations.inherited_extraction?.estimated_cost)}</dd></div>
          <div><dt>Inherited reference-rate cost</dt><dd>{referenceCost(row.operations.reference_rate_cost.inherited)}</dd></div>
          <div><dt>Origin Run</dt><dd>{operations.origin_run_id ?? "Fresh extraction"}</dd></div>
        </dl>
      </section>
      <section>
        <h2>Semantic assessment operations</h2>
        <dl className="architecture-baseline-usage">
          <div><dt>Reserved / sealed attempts</dt><dd>{judge.reserved_attempts} / {judge.sealed_attempts}</dd></div>
          <div><dt>Valid outcomes</dt><dd>{judge.valid_outcomes ?? "Unavailable"}</dd></div>
          <div><dt>Unknown usage</dt><dd>{judge.unknown_usage}</dd></div>
          <div><dt>Attempt cost estimate</dt><dd>{usd.format(Number(judge.estimated_peak_usd))}</dd></div>
          <div><dt>Known uncached cost</dt><dd>{usd.format(Number(judge.known_uncached_peak_usd))}</dd></div>
          <div><dt>Usage cost ceiling</dt><dd>{usd.format(Number(judge.bound_usd))}</dd></div>
          <div><dt>Tokens</dt><dd>{count(judge.tokens.input_tokens)} input · {count(judge.tokens.output_tokens)} output · {count(judge.tokens.cached_tokens)} cached</dd></div>
          <div><dt>Provider time</dt><dd>{seconds(judge.provider_seconds)}</dd></div>
        </dl>
        {row.semantic.campaign_stop && <p role="alert">Campaign stop: {row.semantic.campaign_stop}</p>}
        <h3>Warnings</h3>
        {row.semantic.warnings.length ? <ul>{row.semantic.warnings.map((warning, index) => <li key={`${warning.condition}:${warning.status}:${index}`}>
          <strong>{warning.condition} · {warning.status}</strong><p>{warning.message}</p>
        </li>)}</ul> : <p>No semantic assessment warnings.</p>}
      </section>
      {inspection && <RetrievalDetails inspection={inspection} />}
    </div>
  </details>;
}

const retrievalPhaseLabels = {
  freeze: "Freeze", independent_roster_replay: "Independent roster replay",
  execution_roster_replay: "Execution roster replay", pre_dispatch_verification: "Pre-dispatch verification",
} as const;

function RetrievalDetails({ inspection }: { inspection: RetrievalInspection }) {
  const coverage = inspection.proof_coverage;
  return <section aria-label="Retrieval inspection">
    <h2>Retrieval inspection</h2>
    <h3>Availability transitions</h3>
    <dl className="architecture-baseline-usage">
      {inspection.availability.map(transition => <div key={transition.comparator}>
        <dt>{transition.comparator}</dt>
        <dd>Newly unavailable · {transition.newly_unavailable.map(conditionLabel).join(", ") || "None"}</dd>
        <dd>Newly available · {transition.newly_available.map(conditionLabel).join(", ") || "None"}</dd>
      </div>)}
    </dl>
    <h3>Evaluated proof coverage</h3>
    <dl className="architecture-baseline-usage">
      <div><dt>Retrieved excerpts</dt><dd>{coverage.excerpts_complete}/{coverage.proof_targets} targets with a complete route</dd></div>
      <div><dt>Registered worker quotations</dt><dd>{coverage.worker_quotations_complete}/{coverage.proof_targets} targets with a complete route</dd></div>
      <div><dt>Combined material</dt><dd>{coverage.combined_complete}/{coverage.proof_targets} targets with a complete route</dd></div>
      <div><dt>U8 reference quotations in excerpts</dt><dd>{coverage.u8_retrieved_reference_quotes}</dd></div>
    </dl>
    <h3>Local retrieval overhead</h3>
    <dl className="architecture-baseline-usage">
      {inspection.local_retrieval.map(observation => <div key={observation.phase}>
        <dt>{retrievalPhaseLabels[observation.phase]}</dt>
        <dd>{seconds(observation.wall_seconds)} · {observation.matrix_builds} matrix builds · {observation.matrix_reuses} reuses
          {"peak_process_mib" in observation && ` · ${format.format(observation.peak_process_mib)} MiB peak process memory`}</dd>
      </div>)}
    </dl>
  </section>;
}

function conditionLabel(condition: string) {
  return condition.replace(/^v4_/, "").toUpperCase();
}

function PairedComparisons({ comparisons, rows }: { comparisons: ArchitectureComparison[]; rows: ArchitectureBaselineRow[] }) {
  const labels = new Map(rows.map(row => [row.run_id, row.label]));
  return <section className="architecture-baseline-paired" aria-labelledby="architecture-paired-heading">
    <h2 id="architecture-paired-heading">Paired semantic changes</h2>
    <p>Bounds compare each architecture with its compatible control within the same arm. Unavailable comparisons remain explicit.</p>
    {comparisons.length ? <div className="table-scroll" role="region" aria-label="Paired semantic score changes" tabIndex={0}>
      <table><caption>Paired conservative score-change bounds</caption><thead><tr>
        <th scope="col">Architecture</th><th scope="col">Arm</th><th scope="col">Shared upstream</th><th scope="col">Evidence-Adjusted F1</th>
        <th scope="col">Evidence Support</th><th scope="col">Proof Completion</th><th scope="col">Multi-Source Coverage</th>
      </tr></thead><tbody>{comparisons.map((comparison) => <tr key={`${comparison.arm}:${comparison.left_run_id}:${comparison.right_run_id}`}>
        <th scope="row">{comparison.architecture}<small>{labels.get(comparison.left_run_id) ?? comparison.left_run_id} → {labels.get(comparison.right_run_id) ?? comparison.right_run_id}</small></th>
        <td>{comparison.arm}</td><td>{comparison.shared_upstream ? "Yes" : "No"}</td>
        <td>{pairedBound(comparison.comparable ? comparison.paired_bounds?.evidence_adjusted_f1 : undefined)}</td>
        <td>{pairedBound(comparison.comparable ? comparison.paired_bounds?.evidence_support : undefined)}</td>
        <td>{pairedBound(comparison.comparable ? comparison.paired_bounds?.proof_completion : undefined)}</td>
        <td>{pairedBound(comparison.comparable ? comparison.paired_bounds?.multi_source_coverage : undefined)}</td>
      </tr>)}</tbody></table>
    </div> : <p role="status">No compatible paired semantic comparisons are available.</p>}
  </section>;
}

function cost(value: number | null | undefined) {
  return value == null ? "Unavailable" : usd.format(value);
}

function seconds(value: number | null | undefined) {
  return value == null ? "Unavailable" : `${format.format(value)} seconds`;
}

function count(value: number | null | undefined) {
  return value == null ? "Unavailable" : format.format(value);
}

function delta(value: number | null | undefined) {
  return value == null ? "Unavailable" : `${value > 0 ? "+" : ""}${(value * 100).toFixed(2)} pp`;
}

function countDelta(value: number | null | undefined) {
  return value == null ? "Unavailable" : `${value > 0 ? "+" : ""}${value}`;
}

function referenceCost(stage: ArchitectureReferenceRateStage | null | undefined) {
  if (!stage) return "Unavailable";
  const known = usd.format(stage.known_estimated_usd);
  const unknown = stage.usage_unknown.length;
  const additional = stage.additional_unknown_usage_peak_bound_usd;
  return `${known} known${unknown ? ` · ${unknown} unknown usage${additional ? ` · up to ${usd.format(Number(additional))} additional` : ""}` : ""}`;
}

function pairedBound(bound: SemanticScoreBound | undefined) {
  if (!bound || bound.lower === null || bound.upper === null) return "Unavailable";
  const pp = (value: number) => `${value > 0 ? "+" : ""}${(value * 100).toFixed(2)} pp`;
  return bound.lower === bound.upper ? pp(bound.lower) : `${pp(bound.lower)} to ${pp(bound.upper)}`;
}
