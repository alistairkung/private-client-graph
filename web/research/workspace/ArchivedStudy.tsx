import { useCallback } from "react";
import { experiment } from "../shared/api";
import type { CanonicalState, ExperimentDetail, Observation, Sample, Source } from "../shared/contracts";
import { mode, number, ReadState, RecordedDetails } from "../shared/presentation";
import { useRead } from "../shared/useRead";
import { edgeKey } from "./benchmarkEdges";
import { EvidenceExplorer, type EvidenceSample } from "./EvidenceExplorer";
import { EvaluationPanel, MetricValues, PerformanceMetricCard } from "./PCGEvaluation";
import { RunRelationshipMatrix } from "./RunRelationshipMatrix";
import { WorkbenchFrame } from "./WorkbenchFrame";
import { WorkbenchRunBar } from "./WorkbenchRunBar";
import type { Status } from "./ConditionInspection";

const outcomeFilters = [
  ["all", "All relationships"], ["missing", "Missing"], ["extra", "Unsupported"],
  ["provenance_failure", "Provenance failures"], ["matched", "Correct"],
] as const;
const statuses: Record<string, Status | "all"> = { missing: "missing", extra: "unsupported", provenance_failure: "provenance_failure", matched: "correct" };

export function ArchivedStudy({ id, params, historyLink, executable = false, embedded = false, refresh = "" }: {
  id: string;
  params: URLSearchParams;
  historyLink: string;
  executable?: boolean;
  embedded?: boolean;
  refresh?: string;
}) {
  const load = useCallback(
    (signal: AbortSignal) => experiment(id, signal),
    [id, refresh],
  );
  const { data, error, retry } = useRead(load);
  const history = data?.history;
  return (
    <WorkbenchFrame
      title={embedded ? undefined : history?.artifact_path ?? "Legacy study"}
      back={embedded ? undefined : historyLink}
      summary={!embedded && history && <>{mode(history.kind)} · {history.lifecycle} · Read-only</>}
    >
      {!data ? <ReadState error={error} retry={retry} /> :
        data.history.integrity === "verified" && data.history.freshness === "current" ? (
          <>
            <ArchiveNotices data={data} />
            {!embedded && executable && [2, 3].includes(Number(data.configuration.plan_version)) && (
              <p><a href={`#${new URLSearchParams({ plan: data.history.artifact_path })}`}>Execution status and controls</a></p>
            )}
            <ArchivedResults data={data} params={params} />
          </>
        ) : (
          <section role="alert">
            <h2>Artifact cannot be inspected</h2>
            <p>{data.history.integrity_reason}</p>
          </section>
        )}
    </WorkbenchFrame>
  );
}

function ArchiveNotices({ data }: { data: ExperimentDetail }) {
  const { kind, lifecycle } = data.history;
  const replay = data.configuration.execution_mode === "replay";
  return <>
    {replay && <p className="notice">Saved replay · No resolution · No provider calls.</p>}
    {kind === "demonstration" && !replay && <p className="notice">Recorded provider responses from a demonstration.</p>}
    {lifecycle === "incomplete" && <p className="notice">Incomplete experiment. Unattempted and uncertain observations remain visible.</p>}
    {lifecycle === "failed" && <p className="notice">This experiment contains failed or unavailable observations.</p>}
  </>;
}

function observationLabel(observation: Observation) {
  return observation.configuration === "noop" ? "Baseline" : `Treatment · Repetition ${observation.repetition ?? "—"}`;
}

function recordedObservation(sample: Sample, id: string | null) {
  return sample.observations.find(item => item.id === id) ?? sample.observations[0];
}

function ArchivedResults({ data, params }: { data: ExperimentDetail; params: URLSearchParams }) {
  const sample = data.samples.find(item => item.id === params.get("sample")) ?? data.samples[0];
  const requested = params.get("observation") || params.get("treatment");
  const observation = sample && recordedObservation(sample, requested);
  const caseFilter = params.get("case_outcome") ?? "all";
  const initialFilter = statuses[params.get("outcome") ?? ""] ?? "all";
  const linkEdge = observation?.relationships.find(item => item.id === params.get("relationship"))?.edge;
  const initialView = params.has("outcome") || params.has("relationship") || params.get("view") === "investigate" ? "relationships" : "graphs";
  function navigate(changes: Record<string, string>, replace = false) {
    const next = new URLSearchParams(window.location.hash.slice(1));
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    if (replace) window.history.replaceState(null, "", `#${next}`);
    else window.location.hash = next.toString();
  }

  return <>
    <WorkbenchRunBar selectionLabel="Observation" options={sample?.observations.map(item => ({ id: item.id, label: observationLabel(item), lifecycle: item.status })) ?? []}
      selected={observation?.id} select={id => navigate({ observation: id, treatment: "", relationship: "" })}
      record={<ArchivedRunRecord data={data} />} recordOpen={params.get("view") === "execution" || undefined} />
    {sample && observation?.evaluation && <ArchivedEvaluation sample={sample} observation={observation} />}
    <details className="case-evidence-disclosure" open>
      <summary>Cases &amp; evidence</summary>
      <EvidenceExplorer key={data.history.id} runId={data.history.id}
        samples={data.samples.map(item => archiveSample(item, recordedObservation(item, observation?.id ?? requested)))}
        sampleSelection={sample && { id: sample.id, select: id => navigate({ sample: id, observation: observation?.id ?? "", relationship: "" }) }}
        initialView={initialView} initialFilter={initialFilter} initialEdge={linkEdge && edgeKey(...linkEdge)}
        onEdgeChange={key => {
          const relationship = observation?.relationships.find(item => edgeKey(...item.edge) === key);
          if (relationship) navigate({ view: "investigate", relationship: relationship.id, outcome: "" }, true);
        }}
        searchLabel="Find a case or sample"
        filters={{
          controls: <label>Samples with outcome<select value={caseFilter} onChange={event => navigate({ case_outcome: event.target.value })}>
            {outcomeFilters.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select></label>,
          includes: id => caseFilter === "all" || !!data.samples.find(item => item.id === id)?.outcome_filters.includes(caseFilter),
        }} />
    </details>
  </>;
}

function archiveSample(sample: Sample, observation?: Observation): EvidenceSample {
  const { sources } = sample;
  const score = observation?.evaluation?.f1;
  return {
    id: sample.id, label: sample.id, group: sample.cohort.replace(/^./, letter => letter.toUpperCase()), title: sample.case_id,
    text: observation ? `${observationLabel(observation)} · ${observation.status.replaceAll("_", " ")}` : sample.unavailable_reason ?? undefined,
    metrics: score == null ? [] : [{ label: "Graph F1", value: number(score), rate: score }],
    research: (observation || sources.length > 0) && <>
      {observation?.identity && <RecordedDetails title="Identity diagnostics" value={observation.identity} />}
      {observation?.identity_reason && <p>{observation.identity_reason}</p>}
      {observation?.stage && <p>{observation.stage} stage{observation.error_type && ` · ${observation.error_type}`}</p>}
      {sources.map(source => <details key={source.id}><summary>{source.title}</summary><pre>{source.text}</pre></details>)}
    </>,
    inspection: { archive: { id: `${sample.id}:${observation?.id ?? "unrecorded"}`, label: sample.case_id, recorded: observation,
      expected: canvas(sample.expected_graph, sources), prediction: canvas(observation?.predicted_graph, sources), sources } },
  };
}

function canvas(graph: Observation["predicted_graph"] | undefined, sources: Source[]): CanonicalState | undefined {
  return graph ? { ...graph, sources, evidence: [] } : undefined;
}

function ArchivedEvaluation({ sample, observation }: { sample: Sample; observation: Observation }) {
  const score = observation.evaluation;
  if (!score) return null;
  const metrics = [
    ["Precision", score.precision, "Correct predictions among predicted relationships"],
    ["Recall", score.recall, "Expected relationships recovered"],
    ["Provenance accuracy", score.provenance_passed + score.provenance_failed > 0 ? score.provenance_accuracy : null, "Supporting evidence for matched relationships"],
  ] as const;
  return <EvaluationPanel label={observationLabel(observation)}>
    <p className="evaluation-state">Recorded scores · {sample.id}</p>
    <div className="evaluation-performance" role="group" aria-label="Performance metrics">
      <PerformanceMetricCard loading={false} detailLabel="Relationship confusion matrix"
        metric={{ label: "Graph F1", rate: score.f1, description: "Relationship correctness", basis: "" }}>
        <RunRelationshipMatrix counts={score} scope={sample.id} />
      </PerformanceMetricCard>
    </div>
    <dl className="quality-card-grid evaluation-evidence" aria-label="Recorded observation metrics">
      {metrics.flatMap(([label, rate, description]) => rate === null ? [] : [<div key={label}><MetricValues metric={{ label, rate, description, basis: "" }} loading={false} /></div>])}
    </dl>
  </EvaluationPanel>;
}

function ArchivedRunRecord({ data }: { data: ExperimentDetail }) {
  const { history } = data;
  return <>
    {history.scored != null && history.planned != null && <p>{history.scored}/{history.planned} observations scored</p>}
    <p>{mode(history.kind)} · {history.integrity} · {history.freshness}</p>
    <RecordedDetails title="Artifact identity and integrity" value={{
      experiment_id: history.experiment_id, artifact_version: history.artifact_version,
      api_version: data.api_version, digest: history.digest, indexed_at: history.indexed_at,
    }} />
    <RecordedDetails title="Recorded configuration" value={data.configuration} />
    <RecordedDetails title="Accounting and verified provenance" value={{ operations: data.operations, provenance: data.provenance, checkpoints: data.sessions }} />
    {data.cohort_summaries.some(cohort => cohort.metrics.some(metric => metric.baseline_mean != null || metric.treatment_mean != null)) && (
      <details><summary>Recorded cohort scores</summary>
        {data.cohort_summaries.map(cohort => <section key={cohort.cohort}><h4>{cohort.cohort} cohort</h4><dl>
          {cohort.metrics.filter(metric => metric.baseline_mean != null || metric.treatment_mean != null).map(metric => (
            <div key={metric.name}>
              {metric.baseline_mean != null && <><dt>Baseline {metric.name.replaceAll("_", " ")}</dt><dd>{number(metric.baseline_mean)}</dd></>}
              {metric.treatment_mean != null && <><dt>Treatment {metric.name.replaceAll("_", " ")}</dt><dd>{number(metric.treatment_mean)}</dd></>}
            </div>
          ))}
        </dl></section>)}
      </details>
    )}
  </>;
}
