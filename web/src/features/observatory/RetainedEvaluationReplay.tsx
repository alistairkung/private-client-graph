import { useState } from "react";
import { RunPerformancePlot } from "../../shared/research/RunPerformancePlot";
import { percentMetric, researchText } from "../../shared/research/presentation";
import { metricNames } from "./live-contract";
import type { RetainedAttempt, RetainedMeasurementSet, RetainedScores } from "./retainedMeasurements";
import "./trajectory.css";

const scores = ["graph_f1", "evidence_adjusted_f1", "proof_completion"] as const;
const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

const attemptId = ({ round, attempt }: RetainedAttempt) => `r${round}-${attempt === "Correction" ? 2 : 1}`;
const coverage = (scored: number, cases: number) => `${scored}/${cases} scored Cases`;
const attemptName = ({ round, attempt }: RetainedAttempt) => `Round ${round} · ${attempt}`;

export function RetainedEvaluationReplay({ measurement }: { measurement: RetainedMeasurementSet }) {
  const [selected, setSelected] = useState("baseline");
  const correctedRounds = new Set(measurement.attempts.filter(attempt => attempt.attempt === "Correction").map(attempt => attempt.round));
  const entries = [
    { id: "baseline", label: "Sealed starter", tick: "Baseline", measured: measurement.comparator, scored: measurement.cases },
    ...measurement.attempts.map(attempt => ({
      id: attemptId(attempt), label: attemptName(attempt),
      tick: `R${attempt.round}${attempt.attempt === "Correction" ? "b" : correctedRounds.has(attempt.round) ? "a" : ""}`,
      measured: attempt.scores, scored: attempt.scoredCases,
    })),
  ];
  const position = (index: number) => (index + 1) / (entries.length + 1);
  const ticks = entries.map((entry, index) => ({ at: position(index), label: entry.tick }));

  return <section className="obs-panel obs-trajectory" aria-labelledby="retained-evaluation-title">
    <div className="obs-trajectory-header">
      <div>
        <h2 id="retained-evaluation-title">Recovered exploratory measurements</h2>
        <p>{measurement.cases} Cases · {measurement.benchmark} · Paired against the sealed starter</p>
      </div>
      <div className="obs-current-incumbent">
        <strong>Recovery ledger charges</strong>
        <span>{dollars.format(measurement.ledgerUsd)} · {measurement.requests} requests</span>
      </div>
    </div>
    <div className="research-visual run-chart-comparison obs-performance-plots">
      {scores.slice(0, 2).map(metric => <RunPerformancePlot key={metric}
        title={metricNames[metric]}
        points={entries.map((entry, index) => ({
          x: position(index), number: index, run: {
            id: entry.id, displayName: entry.label, resolver: index !== 0, f1: entry.measured[metric],
            scoreState: index === 0 ? "Baseline" : "Exploratory", metricLabel: metricNames[metric],
            coverage: { scored: entry.scored, planned: measurement.cases }, coverageLabel: "scored Cases",
            cost: { total: null, currency: null },
          },
        }))}
        ticks={ticks} runSlots={entries.length + 1} axis="Sealed implementation attempt"
        selected={selected} select={setSelected} t={researchText}
        reference={{ label: "Retained incumbent", points: [
          { x: position(0), score: measurement.comparator[metric] },
          { x: 1, score: measurement.comparator[metric] },
        ] }}
      />)}
    </div>
    <p className="obs-cost-note">Every candidate had uncertain fidelity in the performance-blind recovery. The original scientific disposition was untested for all six.</p>
    <table className="obs-result-table obs-recovery-table" aria-label="Paired recovery results">
      <thead><tr><th scope="col">Attempt</th><th scope="col">Original fidelity</th>
        {scores.map(metric => <th key={metric} scope="col">{metricNames[metric]}</th>)}</tr></thead>
      <tbody>
        <tr data-selected={selected === "baseline"}>
          <th scope="row">
            <ResultButton id="baseline" label="Sealed starter" selected={selected} select={setSelected} />
            <small>{coverage(measurement.cases, measurement.cases)}</small>
          </th>
          <td>Comparator</td><ScoreCells values={measurement.comparator} />
        </tr>
        {measurement.attempts.map(attempt => {
          const id = attemptId(attempt);
          return <tr key={id} data-selected={selected === id}>
            <th scope="row">
              <ResultButton id={id} label={attemptName(attempt)} selected={selected} select={setSelected} />
              <small>{coverage(attempt.scoredCases, measurement.cases)}</small>
            </th>
            <td>{attempt.originalFidelity}</td><ScoreCells values={attempt.scores} />
          </tr>;
        })}
      </tbody>
    </table>
  </section>;
}

function ScoreCells({ values }: { values: RetainedScores }) {
  return <>{scores.map(metric => <td key={metric}>{percentMetric(values[metric])}</td>)}</>;
}

function ResultButton({ id, label, selected, select }: {
  id: string; label: string; selected: string; select: (id: string) => void;
}) {
  return <button type="button" aria-pressed={selected === id} onClick={() => select(id)}>{label}</button>;
}
