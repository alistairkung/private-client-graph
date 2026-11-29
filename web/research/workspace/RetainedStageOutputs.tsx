import type {
  DocumentaryFinding, ParallelDiscoveryInspection, ParallelMergeInspection, ParallelWorkerInspection,
  RunDetail, RunObservation, SourcedRelationshipCandidate,
} from "../shared/contracts";

export function RetainedStageOutputs({ run }: { run: RunDetail }) {
  const conditions = run.observations.flatMap(observation =>
    observation.parallel_discovery ? [{ observation, discovery: observation.parallel_discovery }] : [],
  );
  const workerAttemptIds = new Set(conditions.flatMap(({ discovery }) =>
    discovery.workers.map(worker => worker.attempt_id),
  ));
  const attempts = run.attempts?.filter(attempt => !workerAttemptIds.has(String(attempt.attempt_id))) ?? [];
  if (!conditions.length && !attempts.length) return null;
  return <details>
    <summary>Retained stage outputs</summary>
    <p>The evaluation uses the final graph.</p>
    {run.pipeline_usage?.origin_run_id && <p>Extraction receipts are retained in Run {run.pipeline_usage.origin_run_id}.</p>}
    {conditions.map(({ observation, discovery }) =>
      <ConditionOutputs key={observation.id} observation={observation} discovery={discovery} />,
    )}
    {attempts.map((attempt, index) => {
      const request = attempt.request as { stage?: string } | undefined;
      const response = attempt.response as { payload?: unknown; error_type?: string } | undefined;
      return <details key={String(attempt.attempt_id ?? index)}>
        <summary>{request?.stage ?? "Provider stage"} · {String(attempt.attempt_id)} · {String(attempt.status)}</summary>
        <pre>{JSON.stringify(response?.payload ?? { error: response?.error_type ?? attempt.error_type ?? null }, null, 2)}</pre>
      </details>;
    })}
  </details>;
}

function ConditionOutputs({ observation, discovery }: { observation: RunObservation; discovery: ParallelDiscoveryInspection }) {
  const { benchmark, case_id: caseId } = observation;
  return <details>
    <summary>{benchmark ? `${benchmark.family} · ${benchmark.condition}` : caseId}</summary>
    {discovery.pair_seconds != null && <p>Worker pair elapsed time · {discovery.pair_seconds.toFixed(2)} s</p>}
    <WorkerOutput label="Graph Worker" worker={discovery.workers.find(worker => worker.role === "graph_worker")} />
    <WorkerOutput label="Evidence Worker" worker={discovery.workers.find(worker => worker.role === "evidence_worker")} />
    <MergeOutput merge={discovery.merge} />
  </details>;
}

function WorkerOutput({ label, worker }: { label: string; worker?: ParallelWorkerInspection }) {
  return <details>
    <summary>{label} · {worker ? worker.status.replaceAll("_", " ") : "Unavailable"}</summary>
    {worker && <p>Attempt {worker.attempt_id}</p>}
    {worker?.failure_detail && <p>{worker.failure_detail}</p>}
    {worker?.payload ? <>
      <CandidateRows label="Original relationship candidates" candidates={worker.payload.relationships} />
      <Findings label="Documentary Findings" findings={worker.payload.findings} />
    </> : <p>No structured worker output was retained.</p>}
    {!worker?.payload && worker?.raw_response && <details>
      <summary>Retained provider response</summary>
      <pre>{JSON.stringify(worker.raw_response, null, 2)}</pre>
    </details>}
  </details>;
}

function MergeOutput({ merge }: { merge: ParallelMergeInspection | null }) {
  return <details>
    <summary>Deterministic Merge</summary>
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

function CandidateRows({ label, candidates }: { label: string; candidates: SourcedRelationshipCandidate[] }) {
  if (!candidates.length) return <p>{label} · None</p>;
  return <div className="table-scroll">
    <table>
      <caption>{label}</caption>
      <thead><tr>
        <th scope="col">From</th><th scope="col">Relationship</th><th scope="col">To</th>
        <th scope="col">Source ID</th><th scope="col">Exact quotation</th>
      </tr></thead>
      <tbody>{candidates.map((candidate, index) => <tr key={index}>
        <td>{candidate.source_name}</td><td>{candidate.relationship_type}</td><td>{candidate.target_name}</td>
        <td>{candidate.source_id}</td><td className="retained-stage-quotation">{candidate.supporting_text}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

function Findings({ label, findings }: { label: string; findings: DocumentaryFinding[] }) {
  if (!findings.length) return <p>{label} · None</p>;
  return <>
    <h4>{label}</h4>
    <ul>{findings.map((finding, index) => <li key={index}>
      <strong>{finding.kind.replaceAll("_", " ")} · {finding.source_name} · {finding.relationship_type} · {finding.target_name}</strong>
      <p>{finding.explanation}</p>
      <ul>{finding.quotations.map((quote, index) => <li key={index}>
        {quote.source_id}<blockquote className="retained-stage-quotation">{quote.supporting_text}</blockquote>
      </li>)}</ul>
    </li>)}</ul>
  </>;
}
