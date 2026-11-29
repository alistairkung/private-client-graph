import { useId, useRef, useState, type CSSProperties } from "react";
import type { BenchmarkCondition, RunDetail, RunObservation } from "../shared/contracts";
import { ConditionInspection, type ComparisonView } from "./ConditionInspection";
import { ConditionFacts } from "./EnvironmentConditionPanel";
import { FamilyResearchPanel } from "./FamilyResearchPanel";
import { conditionPerformance, evidenceMetricLabels } from "./benchmark-metrics";

type Sample = RunObservation & { benchmark: BenchmarkCondition };

function groupSamples(run: RunDetail) {
  const groups = new Map<string, Sample[]>();
  for (const observation of run.observations) {
    if (!observation.benchmark) continue;
    const condition = observation.benchmark;
    const group = condition.role === "consensus" ? "Consensus" : `Family ${condition.family}`;
    const sample = { ...observation, benchmark: condition };
    const members = groups.get(group);
    if (members) members.push(sample);
    else groups.set(group, [sample]);
  }
  return groups;
}

function sampleRole(condition: BenchmarkCondition) {
  if (condition.role === "natural") return "Natural condition";
  if (condition.role === "matched") return "Matched condition";
  if (condition.role === "consensus") return "Consensus adjudication";
  return "Role unavailable";
}

export function BenchmarkSampleExplorer({ run }: { run: RunDetail }) {
  const [view, setView] = useState<ComparisonView>("graphs");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string>();
  const [selectedEdges, setSelectedEdges] = useState<Record<string, string | null>>({});
  const [browsing, setBrowsing] = useState(false);
  const browserId = useId();
  const browseButton = useRef<HTMLButtonElement>(null);
  const groups = groupSamples(run);
  const samples = [...groups.values()].flat();
  const sample = samples.find(({ id }) => id === selected)
    ?? samples.find(({ benchmark }) => benchmark.role === "natural")
    ?? samples[0];

  if (!sample) return <p role="status">No samples are available for this Run.</p>;

  const condition = sample.benchmark;
  const runInProgress = run.lifecycle === "running" || run.lifecycle === "stopping";
  const family = run.family_context?.families[condition.family];
  const familyMetrics = run.benchmark?.families[condition.family];
  const sampleDescription = family?.condition_intents[condition.condition]
    ?? (condition.role === "natural" ? undefined : condition.contrast);
  const search = query.trim().toLocaleLowerCase().replace(/\s+/g, " ");
  const matches = [...groups].map(([group, members]) => ({
    group,
    samples: members.filter(({ benchmark }) => {
      const context = run.family_context?.families[benchmark.family];
      return [
        group, benchmark.condition, sampleRole(benchmark), benchmark.contrast,
        context?.description, context?.primary_axis, ...(context?.secondary_axes ?? []),
      ].some(value => value?.replaceAll("_", " ").toLocaleLowerCase().includes(search));
    }),
  })).filter(group => group.samples.length);

  function selectSample(id: string) {
    setSelected(id);
    if (browsing) {
      setBrowsing(false);
      requestAnimationFrame(() => {
        if (browseButton.current?.getClientRects().length) browseButton.current.focus();
      });
    }
  }

  return (
    <div className="benchmark-sample-explorer">
      <div className="sample-context">
        <div>
          <h4>{condition.role === "consensus" ? condition.condition : `Family ${condition.family} · ${condition.condition}`}</h4>
          {condition.role === "consensus" && <p>{sampleRole(condition)}</p>}
          {condition.role !== "consensus" && sampleDescription && <p>{sampleDescription}</p>}
        </div>
        <ConditionFacts observation={sample} awaitingResult={runInProgress && condition.outcome === "not_attempted"} />
        {condition.role !== "consensus" && (
          <details className="sample-research-details" key={condition.family}>
            <summary>Research details</summary>
            <FamilyResearchPanel context={family} axisDefinitions={run.family_context?.axis_definitions ?? {}} />
            {familyMetrics && (
              <p>
                {familyMetrics.valid_graphs}/{familyMetrics.planned_conditions} valid graphs
                {" · "}{familyMetrics.exact_graphs}/{familyMetrics.planned_conditions} exact graphs
              </p>
            )}
          </details>
        )}
        <button className="secondary browse-samples" type="button" ref={browseButton}
          aria-controls={browserId} aria-expanded={browsing} onClick={() => setBrowsing(!browsing)}>
          Browse samples
        </button>
      </div>
      <ConditionInspection runId={run.id} observation={sample}
        selectedEdgeKey={selectedEdges[sample.id] ?? null}
        onSelectedEdgeChange={(key) => setSelectedEdges(previous => ({ ...previous, [sample.id]: key }))}
        sampleExplorer={{
          view,
          selectView: setView,
          browser: (
            <aside id={browserId} className="sample-browser" data-open={browsing} aria-label="Samples">
              <h4>Samples</h4>
              <label>
                Find a family or condition
                <input type="search" value={query} placeholder="Search samples"
                  onChange={event => setQuery(event.target.value)} />
              </label>
              <div className="sample-groups">
                {matches.map(({ group, samples }) => (
                  <div key={group}>
                    <h5>{group}</h5>
                    <ul>
                      {samples.map(({ id, benchmark }) => (
                        <li key={id}>
                          <SampleOption
                            condition={benchmark}
                            awaitingResult={runInProgress && benchmark.outcome === "not_attempted"}
                            selected={id === sample.id}
                            select={() => selectSample(id)}
                          />
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
                {!matches.length && <p role="status">No samples match your search.</p>}
              </div>
            </aside>
          ),
        }}
      />
    </div>
  );
}

function SampleOption({ condition, awaitingResult, selected, select }: {
  condition: BenchmarkCondition;
  awaitingResult: boolean;
  selected: boolean;
  select: () => void;
}) {
  const { graphF1, graphPending, proofCompletion, proofPending } =
    conditionPerformance(condition, awaitingResult);
  const { complete_proofs, planned_proofs } = condition.metrics;
  const proofRate = planned_proofs > 0 ? complete_proofs / planned_proofs : null;
  return (
    <button type="button" aria-pressed={selected} onClick={select}>
      <strong className="sample-option-id">{condition.condition}</strong>
      {condition.role === "consensus" && <span>{sampleRole(condition)}</span>}
      <span className="sample-option-metrics">
        <span>Graph F1 <SampleScore value={graphF1} rate={condition.graph?.f1 ?? null} pending={graphPending} /></span>
        <span>{evidenceMetricLabels.complete_proof} <SampleScore value={proofCompletion} rate={proofRate} pending={proofPending} /></span>
      </span>
    </button>
  );
}

function SampleScore({ value, rate, pending }: { value: string; rate: number | null; pending: boolean }) {
  const tone = pending ? "pending" : rate === null ? "unavailable" : rate === 1 ? "perfect" : "imperfect";
  const style = rate !== null && tone === "imperfect"
    ? { "--sample-score-position": `${rate * 100}%` } as CSSProperties
    : undefined;

  return <strong data-score-tone={tone} style={style}>{value}</strong>;
}
