import { useId, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import { metric, percentScore, type ResearchText } from "./presentation";
import type { PerformanceRun } from "./RunPerformanceChart";
import { ScoreLoading } from "./ScoreLoading";

export type PlotTick = { at: number; label: string };
type PlottedRun = Pick<PerformanceRun,
  "id" | "displayName" | "designName" | "designDescription" | "designId" | "resolver" | "f1" |
  "scoreRange" | "scoreState" | "scoreBasis" | "scoreQualifier" | "metricLabel" |
  "coverage" | "coverageLabel" | "cost" | "costBasis">;
export type PlotPoint = { run: PlottedRun; number: number; x: number };
type ReferencePoint = { x: number; score: number };

export function RunPerformancePlot({
  title, description, note, message, loading = false, points, ticks, axis, selected, select, runSlots, inspect, tooltipId, tactile, showCost = false, reference, t,
}: {
  title?: string;
  description?: string;
  note?: string;
  message?: string;
  loading?: boolean;
  points: PlotPoint[];
  ticks: PlotTick[];
  axis: string;
  selected: string | null;
  select: (id: string) => void;
  runSlots?: number;
  inspect?: (id: string | null) => void;
  tooltipId?: string;
  tactile?: boolean;
  showCost?: boolean;
  reference?: { label: string; points: ReferencePoint[] };
  t: ResearchText;
}) {
  const headingId = useId();
  const reducedMotion = useReducedMotion();
  const [hovered, setHovered] = useState<string | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const hasDesigns = !!title && points.some(({ run }) => run.designName);
  const inspected = points.find(({ run }) => run.id === (hovered ?? focused ?? selected))?.run;
  const pointWidth = runSlots ? `min(44px, calc(100% / ${runSlots}))` : undefined;
  const showValues = title && points.length <= 3 && points.every((point, index) =>
    points.slice(index + 1).every(other => Math.abs(point.x - other.x) >= 0.24),
  );
  const plot = (
    <>
      <div className="plot-area">
        {[1, 0.75, 0.5, 0.25, 0].map(value => (
          <div className="plot-grid" key={value} aria-hidden="true" style={{ top: `${(1 - value) * 100}%` }}>
            <span>{title ? `${value * 100}%` : value.toFixed(2)}</span>
          </div>
        ))}
        {reference && reference.points.length > 1 && <ReferenceLine points={reference.points} />}
        {points.map(({ run, number, x }, index) => {
          const pressed = selected === run.id;
          const range = run.scoreRange;
          const center = range ? (range.lower + range.upper) / 2 : run.f1 ?? 0;
          const position = { left: `${x * 100}%`, top: `${(1 - center) * 100}%` };
          const score = title ? percentScore(run.f1, range) : metric(run.f1);
          const descriptionId = run.designDescription ? `${headingId}-design-${index}` : undefined;
          return (
            <div key={run.id}>
              {range && <span className="chart-score-range" aria-hidden="true"
                style={{ left: position.left, top: `${(1 - range.upper) * 100}%`, height: `${(range.upper - range.lower) * 100}%` }} />}
              <button
                type="button"
                className={`chart-point ${run.resolver ? "resolved" : "baseline"} ${run.scoreState === "provisional" ? "provisional" : ""}`}
                style={{ ...position, width: pointWidth }}
                data-score-state={run.scoreState.toLowerCase()}
                data-agent-design={run.designId}
                data-score-range={!!range || undefined}
                aria-label={pointLabel(run, number, score, t)}
                aria-pressed={pressed}
                aria-describedby={descriptionId ?? tooltipId}
                onFocus={() => {
                  if (hasDesigns) {
                    setHovered(null);
                    setFocused(run.id);
                  }
                  inspect?.(run.id);
                }}
                onMouseEnter={() => {
                  if (hasDesigns) setHovered(run.id);
                  inspect?.(run.id);
                }}
                onMouseLeave={() => {
                  if (hasDesigns) setHovered(null);
                  inspect?.(null);
                }}
                onBlur={() => {
                  if (hasDesigns) setFocused(null);
                  inspect?.(null);
                }}
                onClick={() => select(run.id)}
              >
                {tactile && pressed && <motion.i
                  className="chart-selection-ring" aria-hidden="true"
                  initial={reducedMotion ? false : { opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ duration: reducedMotion ? 0 : 0.08 }}
                />}
                <span />
              </button>
              {showValues && <span
                className="chart-point-value"
                data-below={center >= 0.8 || undefined}
                style={position}
                aria-hidden="true"
              >{score}</span>}
              {descriptionId && <span id={descriptionId} hidden>{run.designDescription}</span>}
            </div>
          );
        })}
        {ticks.map(({ at, label }) => (
          <span className="plot-tick" key={at} style={{ left: `${at * 100}%` }} aria-hidden="true">{label}</span>
        ))}
        {loading && <p role="status" className="plot-loading"><ScoreLoading label={message} /></p>}
      </div>
      <div className="plot-axis">{axis}</div>
      {reference && <p className="plot-reference-label">{reference.label}</p>}
      {hasDesigns && <div className="chart-inspection" role="group" aria-label="Inspected Run">
        {inspected?.designName && <>
          <strong>{inspected.designName}</strong>
          <span>{inspected.designDescription}</span>
          <span>{title} {percentScore(inspected.f1, inspected.scoreRange)}</span>
          {showCost && inspected.cost.total !== null && <span>{inspected.cost.currency} {inspected.cost.total.toLocaleString("en", {
            minimumFractionDigits: 4, maximumFractionDigits: 8,
          })}</span>}
        </>}
      </div>}
    </>
  );

  if (!title) return plot;
  return (
    <figure className="performance-plot" aria-labelledby={headingId}>
      <figcaption>
        <h3 id={headingId}>{title}</h3>
        <p>{description}</p>
        {note && <p className="plot-evaluation-basis">{note}</p>}
      </figcaption>
      {message && !loading ? <p role="status" className="plot-status">{message}</p> : plot}
    </figure>
  );
}

function ReferenceLine({ points }: { points: ReferencePoint[] }) {
  const [initial, ...rest] = points;
  const path = [`M ${initial.x * 100} ${(1 - initial.score) * 100}`,
    ...rest.map(point => `H ${point.x * 100} V ${(1 - point.score) * 100}`)].join(" ");
  return <svg className="plot-reference-line" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
    <path d={path} vectorEffect="non-scaling-stroke" />
  </svg>;
}

function pointLabel(run: PlottedRun, number: number, score: string, t: ResearchText) {
  if (run.metricLabel) {
    const name = run.displayName ?? t("Run {run}", { run: number });
    const basis = run.scoreBasis ?? (run.coverageLabel ? `${run.coverage.scored}/${run.coverage.planned} ${run.coverageLabel}` : "");
    const qualifier = run.scoreQualifier ? `, ${run.scoreQualifier}` : "";
    const labelled = run.designName ? `${name} · ${run.designName}` : name;
    return `${labelled}, ${run.metricLabel} ${score}, ${t(run.scoreState)}${basis ? `, ${basis}` : ""}${qualifier}`;
  }
  const values = { f1: score, state: t(run.scoreState), scored: run.coverage.scored, planned: run.coverage.planned };
  if (run.designName) {
    const name = run.displayName ?? t("Run {run}", { run: number });
    return t("{name}, F1 {f1}, {state}, {scored}/{planned} scored", { ...values, name: `${name} · ${run.designName}` });
  }
  return run.displayName
    ? t("{name}, F1 {f1}, {state}, {scored}/{planned} scored", { ...values, name: run.displayName })
    : t("Run {run}, F1 {f1}, {state}, {scored}/{planned} scored", { ...values, run: number });
}
