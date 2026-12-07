import { useState } from "react";
import { costAxisTicks } from "../../shared/research/RunPerformanceChart";
import { RunPerformancePlot, type PlotPoint } from "../../shared/research/RunPerformancePlot";
import { percentMetric, researchText } from "../../shared/research/presentation";
import { metricNames, type Evaluation, type LiveCampaign, type Round } from "./live-contract";
import "./trajectory.css";

const scoreMetrics = ["graph_f1", "evidence_adjusted_f1", "proof_completion"] as const;
const axes = {
  round: "Research rounds",
  application_usd: "Application inference cost",
  research_ledger_usd: "Cumulative research expenditure",
} as const;
const definitions = {
  graph_f1: "Relationship precision and recall combined.",
  evidence_adjusted_f1: "Graph F1 with a penalty for recovered relationships whose Evidence proof is incomplete.",
};
const implementations = {
  started: "Coding started",
  sealed: "Implementation sealed",
  failed: "Implementation failed",
  eligible_for_evaluation: "Passed trusted implementation tests",
};
const reviewLabels = {
  pending: "Pending",
  faithful: "Faithful",
  unfaithful: "Unfaithful",
  uncertain: "Uncertain",
};
const dispositions = {
  untested: "Untested",
  disconfirmed: "Disconfirmed",
  inconclusive: "Inconclusive",
  supported: "Supported",
};
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 4 });
type Axis = keyof typeof axes;
type Score = (typeof scoreMetrics)[number];
type Entry = {
  id: string;
  name: string;
  round?: Round;
  evaluation?: Evaluation;
  recovered?: boolean;
};

type Recovery = { id: string; label: string };

function entries(campaign: LiveCampaign, recovery?: Recovery): Entry[] {
  const byId = new Map(campaign.evaluations.map(item => [item.id, item]));
  const baseline = { id: "baseline", name: "Starting baseline", evaluation: byId.get(campaign.baseline ?? "") };
  const rounds = campaign.rounds.map((round, index) => ({
    id: round.id, name: `Round ${index + 1}`, round, evaluation: byId.get(round.evaluation ?? ""),
  }));
  const linked = new Set([baseline.evaluation?.id, ...rounds.map(entry => entry.evaluation?.id)]);
  const remaining = campaign.evaluations.filter(item => !linked.has(item.id));
  return [baseline, ...rounds, ...remaining.map((evaluation, index) => ({
    evaluation, id: evaluation.id, name: recovery?.id === evaluation.id ? recovery.label : `Evaluation ${index + 1}`,
    recovered: recovery?.id === evaluation.id,
  }))];
}

export function Trajectory({ campaign, recovery, benchmarkName }: {
  campaign: LiveCampaign;
  recovery?: Recovery;
  benchmarkName?: string;
}) {
  const items = entries(campaign, recovery);
  const [selection, setSelection] = useState<string | null>(null);
  const [axis, setAxis] = useState<Axis>("round");
  const [scope, setScope] = useState<string | null>(null);
  const selected = items.find(item => item.id === selection)
    ?? items.filter(item => item.evaluation).at(-1) ?? items.at(-1) ?? items[0];
  const benchmarks = new Map(campaign.evaluations.map(evaluation => [evaluation.benchmark, evaluation.cases]));
  const benchmark = scope && benchmarks.has(scope) ? scope : selected.evaluation?.benchmark ?? benchmarks.keys().next().value;
  const incumbent = campaign.evaluations.find(item => item.id === campaign.incumbent);
  const comparatorId = selected.recovered ? campaign.baseline : selected.round?.comparator;
  const comparator = campaign.evaluations.find(item => item.id === comparatorId);
  const select = (id: string) => {
    setSelection(id);
    const next = items.find(item => item.id === id)?.evaluation?.benchmark;
    if (next) setScope(next);
  };

  return <section className="obs-panel obs-trajectory" aria-labelledby="live-trajectory">
    <div className="obs-trajectory-header">
      <div>
        <h2 id="live-trajectory">Measured research trajectory</h2>
        <p>{benchmark ? benchmarkLabel(benchmark, benchmarks.get(benchmark), benchmarkName) : "Waiting for a sealed canonical Evaluation."}</p>
      </div>
      {incumbent && <div className="obs-current-incumbent">
        <strong>Retained incumbent</strong>
        <span>{items.find(item => item.evaluation?.id === incumbent.id)?.name}</span>
        <span>{percentMetric(incumbent.graph_f1)} Graph F1 · {percentMetric(incumbent.evidence_adjusted_f1)} Evidence-adjusted F1</span>
      </div>}
    </div>
    {benchmark && <>
      <div className="obs-chart-controls">
        <label>Chart view
          <select value={axis} onChange={event => setAxis(event.target.value as Axis)}>
            {Object.entries(axes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        {benchmarks.size > 1 && <label>Benchmark
          <select value={benchmark} onChange={event => {
            const value = event.target.value;
            setScope(value);
            setSelection(items.filter(item => item.evaluation?.benchmark === value).at(-1)?.id ?? null);
          }}>
            {[...benchmarks].map(([id, count]) => <option key={id} value={id}>{benchmarkLabel(id, count, benchmarkName)}</option>)}
          </select>
        </label>}
      </div>
      <TrajectoryPlots items={items} axis={axis} benchmark={benchmark} selected={selected.id} select={select} />
      <ul className="obs-point-legend" aria-label="Chart markers">
        <li data-marker="baseline">Starting baseline</li><li data-marker="measured">Measured</li>
        <li data-marker="exploratory">Exploratory</li><li data-marker="promoted">Promoted</li>
      </ul>
      {axis === "application_usd" && <p className="obs-cost-note">Only Evaluations with recorded application prices appear on this axis. The candidate details retain every Evaluation.</p>}
      {axis === "research_ledger_usd" && <p className="obs-cost-note">Cumulative conservative ledger charges recorded when each Evaluation sealed. These can include settlement at authorization bounds.</p>}
    </>}
    <div className="obs-rounds">
      <label htmlFor="obs-round">Inspect an Evaluation or round</label>
      <select id="obs-round" value={selected.id} onChange={event => select(event.target.value)}>
        {items.map(item => <option key={item.id} value={item.id}>{item.name}{item.round?.topic ? " · Extract and canonicalize" : ""}{item.round && !item.evaluation ? " · No Evaluation" : ""}</option>)}
      </select>
    </div>
    <RoundDetails selected={selected} comparator={comparator} items={items} benchmarkName={benchmarkName} />
  </section>;
}

function TrajectoryPlots({ items, axis, benchmark, selected, select }: {
  items: Entry[]; axis: Axis; benchmark: string; selected: string; select: (id: string) => void;
}) {
  const positions = items.map((_, index) => (index + 1) / (items.length + 1));
  const costs = items.flatMap(({ evaluation }) => evaluation?.benchmark === benchmark && axis !== "round"
    ? [evaluation[axis] ?? 0] : []);
  const scale = costAxisTicks(Math.max(0.0001, ...costs));
  const costPosition = (fraction: number) => 0.07 + 0.86 * fraction;
  const step = Math.max(1, Math.ceil((items.length - 1) / 4));
  const ticks = axis === "round" ? items.flatMap((item, index) => index % step === 0 || index === items.length - 1
    ? [{ at: positions[index], label: index === 0 ? "Baseline" : item.name.replace("Round ", "R") }] : []) : scale.ticks.map(tick => ({ ...tick, at: costPosition(tick.at) }));

  return <div className="research-visual run-chart-comparison obs-performance-plots">
    {(["graph_f1", "evidence_adjusted_f1"] as const).map(metric => {
      let retained: number | null = null;
      const reference: { x: number; score: number }[] = [];
      const points: PlotPoint[] = items.flatMap((item, index) => {
        const evaluation = item.evaluation;
        const score = evaluation?.benchmark === benchmark ? evaluation[metric] : null;
        if (index === 0 || item.round?.promotion) retained = score;
        const position = positions[index];
        if (retained !== null) reference.push({ x: position, score: retained });
        if (!evaluation || score === null) return [];
        const cost = axis === "round" ? null : evaluation[axis];
        if (axis !== "round" && cost === null) return [];
        const name = item.round?.promotion ? "Promoted" : item.round?.exploratory || item.recovered ? "Exploratory" : index === 0 ? "Baseline" : "Measured";
        return [{ number: index, x: cost === null ? position : costPosition(cost / scale.max), run: {
          id: item.id, displayName: item.name, resolver: index > 0, f1: score,
          metricLabel: metricNames[metric], scoreState: name, coverage: { scored: evaluation.cases, planned: evaluation.cases },
          scoreBasis: `${evaluation.cases} benchmark cases`, cost: { total: cost, currency: "USD" },
        } }];
      });
      if (retained !== null) reference.push({ x: 1, score: retained });
      return <RunPerformancePlot key={metric} title={metricNames[metric]} description={definitions[metric]}
        points={points} ticks={ticks} axis={axis === "round" ? axes[axis] : `${axes[axis]} (USD)`}
        selected={selected} select={select} t={researchText}
        reference={axis === "round" && reference.length > 1 ? { label: "Retained incumbent", points: reference } : undefined}
        message={points.length ? undefined : "No comparable values available for this view."} />;
    })}
  </div>;
}

function RoundDetails({ selected, comparator, items, benchmarkName }: {
  selected: Entry;
  comparator?: Evaluation;
  items: Entry[];
  benchmarkName?: string;
}) {
  const { round, evaluation } = selected;
  const baselineName = items.find(item => item.evaluation?.id === comparator?.id)?.name;
  return <section className="obs-round-detail" aria-labelledby="obs-detail-title">
    <h3 id="obs-detail-title">{selected.name}{round?.topic ? " · Extract and canonicalize" : ""}</h3>
    {round && <>
      <p>{round.topic && "Extract relationship claims, then apply deterministic canonicalization. "}
        The committed hypothesis predicts a {round.hypothesis.direction === "increase" ? "gain" : "decrease"} in {metricNames[round.hypothesis.metric]}.
        The directional delta must reach {signed(round.hypothesis.support_at_least)} for support or fall to {signed(round.hypothesis.disconfirm_at_most)} for disconfirmation.
      </p>
      <dl className="obs-round-status">
        <div><dt>Independent fidelity review</dt><dd>{reviewLabels[round.review]}</dd></div>
        <div><dt>Scientific disposition</dt><dd>{round.disposition ? dispositions[round.disposition] : "Pending"}</dd></div>
        <div><dt>Research status</dt><dd>{round.promotion ? "Promoted" : round.exploratory ? "Exploratory" : evaluation ? "Measured" : "Committed"}</dd></div>
      </dl>
      {round.attempts.length > 0 && <ol className="obs-attempts" aria-label="Implementation attempts">
        {round.attempts.map((state, index) => <li key={index}>{index === 0 ? "Initial attempt" : "Correction"} · {implementations[state]}</li>)}
      </ol>}
    </>}
    {evaluation ? <>
      <p className="obs-measurement-basis">{benchmarkLabel(evaluation.benchmark, evaluation.cases, benchmarkName)}
        {comparator && ` · Paired with ${baselineName ?? "the recorded comparator"}`}
      </p>
      {selected.recovered && <p>Exploratory observation from a separate owner-authorized recovery. Independent fidelity review remains unavailable.</p>}
      <table className="obs-result-table">
        <thead><tr><th scope="col">Metric</th>{comparator && <th scope="col">Comparator</th>}
          <th scope="col">{round ? "Candidate" : "Measured"}</th>{comparator && <th scope="col">Change</th>}</tr></thead>
        <tbody>{scoreMetrics.map(metric => <MetricRow key={metric} metric={metric} evaluation={evaluation}
          comparator={comparator} round={round} />)}</tbody>
      </table>
      <p className="obs-cost-note">Proof completion is the share of formal Evidence targets with a complete proof.</p>
      <dl className="obs-round-status obs-measurement-costs">
        <div><dt>Application inference</dt><dd>{evaluation.application_usd === null ? "Price unavailable" : usd.format(evaluation.application_usd)}</dd></div>
        <div><dt>Research ledger at Evaluation</dt><dd>{usd.format(evaluation.research_ledger_usd)}</dd></div>
      </dl>
    </> : <p>No canonical Evaluation has been published for this {round ? "round" : "baseline"}.</p>}
  </section>;
}

function MetricRow({ metric, evaluation, comparator, round }: {
  metric: Score; evaluation: Evaluation; comparator?: Evaluation; round?: Round;
}) {
  const delta = round?.deltas[metric];
  return <tr><th scope="row">{metricNames[metric]}</th>
    {comparator && <td>{percentMetric(comparator[metric])}</td>}
    <td>{percentMetric(evaluation[metric])}</td>
    {comparator && <td>{delta === undefined ? "Unavailable" : signed(delta)}</td>}
  </tr>;
}

function signed(value: number) {
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${(Math.abs(value) * 100).toFixed(2)} pp`;
}

function benchmarkLabel(benchmark: string, cases?: number, name = "Benchmark v5") {
  return `${name} · ${cases ?? "Unknown"} cases · scope ${benchmark.slice(0, 8)}`;
}
