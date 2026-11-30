import { useId, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { ConditionInspection, type ComparisonView, type InspectionInput, type Status } from "./ConditionInspection";

export type SampleMetric = { label: string; value: string; rate: number | null; pending?: boolean };
export type EvidenceSample = {
  id: string;
  label: string;
  title: string;
  group: string;
  text?: string;
  search?: (string | null | undefined)[];
  facts?: ReactNode;
  research?: ReactNode;
  retainedStages?: ReactNode;
  metrics: SampleMetric[];
  inspection: InspectionInput;
};

export function EvidenceExplorer({
  runId, samples, firstSample, sampleSelection, selectors, initialView = "graphs", initialFilter, initialEdge, onEdgeChange, searchLabel = "Find a family or condition", filters,
}: {
  runId: string;
  samples: EvidenceSample[];
  firstSample?: string;
  sampleSelection?: { id: string; select: (id: string) => void };
  selectors?: ReactNode;
  initialView?: ComparisonView;
  initialFilter?: Status | "all";
  initialEdge?: string;
  onEdgeChange?: (key: string | null) => void;
  searchLabel?: string;
  filters?: { controls: ReactNode; includes: (id: string) => boolean };
}) {
  const [view, setView] = useState(initialView);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string>();
  const [selectedEdges, setSelectedEdges] = useState<Record<string, string | null>>({});
  const [browsing, setBrowsing] = useState(false);
  const browserId = useId();
  const browseButton = useRef<HTMLButtonElement>(null);
  const sample = samples.find(({ id }) => id === (sampleSelection?.id ?? selected))
    ?? samples.find(({ id }) => id === firstSample) ?? samples[0];
  if (!sample) return <p role="status">No samples are available for this Run.</p>;

  const search = normalizeSearch(query);
  const groups = new Map<string, EvidenceSample[]>();
  for (const item of samples) {
    if (filters && !filters.includes(item.id)) continue;
    if (![item.group, item.label, item.title, item.text, ...(item.search ?? [])]
      .some(value => value && normalizeSearch(value).includes(search))) continue;
    const group = groups.get(item.group);
    if (group) group.push(item);
    else groups.set(item.group, [item]);
  }

  function selectSample(id: string) {
    if (sampleSelection) sampleSelection.select(id);
    else setSelected(id);
    if (browsing) {
      setBrowsing(false);
      requestAnimationFrame(() => {
        if (browseButton.current?.getClientRects().length) browseButton.current.focus();
      });
    }
  }

  const inspectionId = sample.inspection.observation ? sample.inspection.observation.id : sample.inspection.archive.id;
  const edge = selectedEdges[inspectionId];
  return (
    <div className="benchmark-sample-explorer">
      <div className="sample-context">
        <div><h4>{sample.title}</h4>{sample.text && <p>{sample.text}</p>}</div>
        {sample.facts}
        {sample.research && <details className="sample-research-details" key={sample.group}>
          <summary>Research details</summary>{sample.research}
        </details>}
        {sample.retainedStages && <details className="sample-research-details" key={sample.id}>
          <summary>Retained stage outputs</summary>{sample.retainedStages}
        </details>}
        {selectors}
        <button className="secondary browse-samples" type="button" ref={browseButton}
          aria-controls={browserId} aria-expanded={browsing} onClick={() => setBrowsing(!browsing)}>
          Browse samples
        </button>
      </div>
      <ConditionInspection runId={runId} {...sample.inspection} initialFilter={initialFilter}
        selectedEdgeKey={edge === undefined ? initialEdge ?? null : edge}
        onSelectedEdgeChange={(key) => {
          setSelectedEdges(previous => ({ ...previous, [inspectionId]: key }));
          onEdgeChange?.(key);
        }}
        sampleExplorer={{
          view,
          selectView: setView,
          browser: (
            <aside id={browserId} className="sample-browser" data-open={browsing} aria-label="Samples">
              <h4>Samples</h4>
              <label>{searchLabel}<input type="search" value={query} placeholder="Search samples"
                onChange={event => setQuery(event.target.value)} /></label>
              {filters?.controls}
              <div className="sample-groups">
                {[...groups].map(([group, members]) => (
                  <div key={group}>
                    <h5>{group}</h5>
                    <ul>{members.map(item => (
                      <li key={item.id}>
                        <button type="button" aria-pressed={item.id === sample.id} onClick={() => selectSample(item.id)}>
                          <strong className="sample-option-id">{item.label}</strong>
                          {item.metrics.length > 0 && <span className="sample-option-metrics">{item.metrics.map(metric => (
                            <span key={metric.label}>{metric.label} <SampleScore {...metric} /></span>
                          ))}</span>}
                        </button>
                      </li>
                    ))}</ul>
                  </div>
                ))}
                {groups.size === 0 && <p role="status">No samples match your search.</p>}
              </div>
            </aside>
          ),
        }}
      />
    </div>
  );
}

function normalizeSearch(value: string) {
  return value.trim().toLocaleLowerCase().replace(/[-_\s]+/g, " ");
}

function SampleScore({ value, rate, pending }: SampleMetric) {
  const tone = pending ? "pending" : rate === null ? "unavailable" : rate === 1 ? "perfect" : "imperfect";
  const style = rate !== null && tone === "imperfect"
    ? { "--sample-score-position": `${rate * 100}%` } as CSSProperties
    : undefined;
  return <strong data-score-tone={tone} style={style}>{value}</strong>;
}
