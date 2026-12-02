import type {
  DocumentaryFinding, ParallelMergeInspection, ParallelWorkerInspection,
  RunDetail, RunObservation, SourcedRelationshipCandidate,
} from "../shared/contracts";
import { DeterministicProcessing, ReconciliationOutputs } from "./ReconciliationOutputs";
import { CompletenessOutputs } from "./CompletenessOutputs";
import { RecoveryOutputs } from "./RecoveryOutputs";
import { ReflectionOutputs } from "./ReflectionOutputs";
import { usesRetainedWorkers } from "./run-configuration";

type WorkerInput = NonNullable<RunObservation["reconciliation"]>["inputs"][number];

export function RetainedStageOutputs({ run }: { run: RunDetail }) {
  const conditions = run.observations.filter(observation =>
    observation.parallel_discovery || observation.reconciliation || observation.reflection || observation.recovery || observation.result?.completeness,
  );
  const groupedAttemptIds = new Set(conditions.flatMap(({ parallel_discovery, reconciliation, reflection, recovery }) => [
    ...(parallel_discovery?.workers.map(worker => worker.attempt_id) ?? []),
    reconciliation?.attempt_id,
    reflection?.attempt_id,
    ...(recovery?.flags.flatMap(flag => [flag.planning.attempt_id, flag.reassessment?.attempt_id]) ?? []),
  ]));
  const attempts = run.attempts?.filter(attempt => !groupedAttemptIds.has(String(attempt.attempt_id))) ?? [];
  if (!conditions.length && !attempts.length) return null;
  const parentExperimentId = run.plan?.preview.proposal.retained_experiment_id ?? run.experiment_id;
  return <details>
    <summary>Retained stage outputs</summary>
    <p>The evaluation uses the final graph.</p>
    {run.pipeline_usage?.origin_run_id && <p>
      {usesRetainedWorkers(run.agent_design) ? "Worker" : run.observations.some(item => item.result?.completeness) ? "Reflector" : "Extraction"} receipts are retained in Run {run.pipeline_usage.origin_run_id}.
    </p>}
    {conditions.map(observation => <details key={observation.id}>
      <summary>{observation.benchmark
        ? `${observation.benchmark.family} · ${observation.benchmark.condition}` : observation.case_id}</summary>
      <ConditionStageOutputs observation={observation} parentExperimentId={parentExperimentId} />
    </details>)}
    {attempts.map((attempt, index) => {
      const request = attempt.request as { stage?: string } | undefined;
      const response = attempt.response as { payload?: unknown; raw_response?: unknown; error_type?: string } | undefined;
      const completeness = request?.stage?.startsWith("completeness");
      return <details key={String(attempt.attempt_id ?? index)}>
        <summary>{request?.stage ?? "Provider stage"} · {String(attempt.attempt_id)} · {String(attempt.status)}</summary>
        <pre>{JSON.stringify(response?.payload ?? (completeness ? response?.raw_response : undefined) ?? { error: response?.error_type ?? attempt.error_type ?? null }, null, 2)}</pre>
      </details>;
    })}
  </details>;
}

export function ConditionStageOutputs({ observation, parentExperimentId }: {
  observation: RunObservation; parentExperimentId: string;
}) {
  const { parallel_discovery: discovery, reconciliation, reflection, recovery } = observation;
  if (observation.result?.completeness) {
    return <CompletenessOutputs audit={observation.result.completeness} parentExperimentId={parentExperimentId} />;
  }
  return <>
    {recovery && <RecoveryOutputs recovery={recovery} parentExperimentId={parentExperimentId} />}
    {reflection && <ReflectionOutputs reflection={reflection} parentExperimentId={parentExperimentId} />}
    {discovery?.pair_seconds != null && <p>Worker pair elapsed time · {discovery.pair_seconds.toFixed(2)} s</p>}
    {!recovery && <WorkerOutput label="Graph Worker" worker={discovery?.workers.find(worker => worker.role === "graph_worker")}
      inputs={reconciliation?.inputs} />}
    {!recovery && <WorkerOutput label="Evidence Worker" worker={discovery?.workers.find(worker => worker.role === "evidence_worker")}
      inputs={reconciliation?.inputs} />}
    {!recovery && (reconciliation ? <ReconciliationOutputs observation={observation} reconciliation={reconciliation} />
      : <MergeOutput merge={discovery?.merge ?? null} parent={!!reflection} />)}
    {reconciliation?.deterministic_processing &&
      <DeterministicProcessing processing={reconciliation.deterministic_processing} />}
  </>;
}

function WorkerOutput({ label, worker, inputs }: {
  label: string; worker?: ParallelWorkerInspection; inputs?: WorkerInput[];
}) {
  const workerInputs = inputs?.filter(input => input.role === worker?.role) ?? [];
  const references = (kind: WorkerInput["kind"]) => new Map(workerInputs.filter(input => input.kind === kind)
    .map(input => [input.index, input.reference]));
  return <details>
    <summary>{label} · {worker ? worker.status.replaceAll("_", " ") : "Unavailable"}</summary>
    {worker && <p>Attempt {worker.attempt_id}</p>}
    {worker?.failure_detail && <p>{worker.failure_detail}</p>}
    {worker?.payload ? <>
      <CandidateRows label="Original relationship candidates" candidates={worker.payload.relationships}
        references={references("candidate")} />
      <Findings label="Documentary Findings" findings={worker.payload.findings} references={references("finding")} />
    </> : <p>No structured worker output was retained.</p>}
    {!worker?.payload && worker?.raw_response && <details>
      <summary>Retained provider response</summary>
      <pre>{JSON.stringify(worker.raw_response, null, 2)}</pre>
    </details>}
  </details>;
}

function MergeOutput({ merge, parent }: { merge: ParallelMergeInspection | null; parent: boolean }) {
  return <details>
    <summary>{parent ? "Parent Deterministic Merge" : "Deterministic Merge"}</summary>
    {merge ? <>
      {merge.failure_detail && <p>Validation failure · {merge.failure_detail}</p>}
      {!!merge.attempt_ids.length && <p>Worker receipts · {merge.attempt_ids.join(" · ")}</p>}
      <p>Duplicate evidence rows removed · {merge.duplicates_removed}</p>
      <CandidateRows label="Final retained candidates and pooled evidence" candidates={merge.retained_candidates} />
      <Findings label="Unresolved challenges" findings={merge.unresolved_challenges} />
      {merge.directed_conflicts.length > 0 &&
        <CandidateRows label="Conflicting directions" candidates={merge.directed_conflicts} />}
    </> : <p>No deterministic merge was retained.</p>}
  </details>;
}

function CandidateRows({ label, candidates, references }: {
  label: string; candidates: SourcedRelationshipCandidate[]; references?: Map<number, string>;
}) {
  if (!candidates.length) return <p>{label} · None</p>;
  const showReferences = Boolean(references?.size);
  return <div className="table-scroll">
    <table>
      <caption>{label}</caption>
      <thead><tr>
        {showReferences && <th scope="col">Reference</th>}
        <th scope="col">From</th><th scope="col">Relationship</th><th scope="col">To</th>
        <th scope="col">Source ID</th><th scope="col">Exact quotation</th>
      </tr></thead>
      <tbody>{candidates.map((candidate, index) => <tr key={index}>
        {showReferences && <td>{references?.get(index)}</td>}
        <td>{candidate.source_name}</td><td>{candidate.relationship_type}</td><td>{candidate.target_name}</td>
        <td>{candidate.source_id}</td><td className="retained-stage-quotation">{candidate.supporting_text}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

function Findings({ label, findings, references }: {
  label: string; findings: DocumentaryFinding[]; references?: Map<number, string>;
}) {
  if (!findings.length) return <p>{label} · None</p>;
  return <>
    <h4>{label}</h4>
    <ul>{findings.map((finding, index) => <li key={index}>
      <strong>{references?.has(index) && `${references.get(index)} · `}{finding.kind.replaceAll("_", " ")} · {finding.source_name} · {finding.relationship_type} · {finding.target_name}</strong>
      <p>{finding.explanation}</p>
      <ul>{finding.quotations.map((quote, index) => <li key={index}>
        {quote.source_id}<blockquote className="retained-stage-quotation">{quote.supporting_text}</blockquote>
      </li>)}</ul>
    </li>)}</ul>
  </>;
}
