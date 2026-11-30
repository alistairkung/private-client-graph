import type { RunObservation } from "../shared/contracts";

type Reflection = NonNullable<RunObservation["reflection"]>;
type Decision = NonNullable<Reflection["decisions"]>[number];

const outcomeLabels: Record<Exclude<Reflection["status"], "completed">, string> = {
  not_attempted: "No attempt made",
  awaiting_publication: "Awaiting graph publication",
  inherited_unavailable: "Parent graph unavailable",
  provider_error: "Provider failed",
  uncertain: "Provider outcome uncertain",
  parse_error: "Response could not be read",
  decision_error: "Decision validation failed",
  graph_error: "Graph publication failed",
};

const citationOrigins: Record<NonNullable<Decision["citation_origin"]>, string> = {
  worker_recovered: "Worker-recovered quotations",
  source_only: "Newly identified Source quotations",
  both: "Worker-recovered and newly identified Source quotations",
};

export function ReflectionOutputs({ reflection, parentExperimentId }: {
  reflection: Reflection; parentExperimentId: string;
}) {
  const { status, decisions, parent_run_id: parentId } = reflection;
  const published = status === "completed";
  const removed = published ? decisions?.filter(decision => decision.status === "remove").length ?? 0 : 0;
  const outcome = published
    ? removed ? "Pruned graph published" : "Unchanged graph published"
    : outcomeLabels[status];
  const parent = new URLSearchParams({ workspace: parentExperimentId, run: parentId });
  return <details>
    <summary>Reflector · {outcome}</summary>
    <p><a href={`#${parent}`}>Parent Run <code>{parentId}</code></a></p>
    {reflection.attempt_id && <p>{status === "not_attempted" ? "Planned attempt" : "Attempt"} {reflection.attempt_id}</p>}
    {status === "awaiting_publication" && <p>The retained Reflector attempt counts toward the budget. The child graph is pending publication.</p>}
    {!published && status !== "not_attempted" && status !== "awaiting_publication" && <p>The child graph is unavailable.</p>}
    {status === "inherited_unavailable" && <p>The Reflector requires a published parent graph.</p>}
    {status === "uncertain" && <p>The reserved attempt counts toward the budget.</p>}
    {reflection.failure_detail && <p>{reflection.failure_detail}</p>}
    {removed > 0 && <p>{removed} {removed === 1 ? "relationship" : "relationships"} removed from the parent graph.</p>}
    {published && decisions?.length === 0 && <p>The Reflector returned no decisions.</p>}
    {decisions?.map(decision => <ReflectionDecision key={decision.relationship_id}
      decision={decision} published={published} />)}
    {decisions === null && reflection.raw_response && <details>
      <summary>Retained Reflector response</summary>
      <pre>{JSON.stringify(reflection.raw_response, null, 2)}</pre>
    </details>}
  </details>;
}

function ReflectionDecision({ decision, published }: { decision: Decision; published: boolean }) {
  const { source_name, relationship_type, target_name } = decision.relationship;
  const citations = decision.citations ?? [];
  const removed = decision.status === "remove";
  const label = published ? (removed ? "Removed" : "Unresolved")
    : removed ? "Proposed removal" : "Proposed unresolved flag";
  return <details>
    <summary>{label} · {source_name} · {relationship_type.replaceAll("_", " ")} · {target_name}</summary>
    <p>{decision.rationale}</p>
    {!removed && <p>The Reflector found the documentary basis uncertain.{published && " The relationship and its Evidence carried forward."}</p>}
    {decision.citation_origin && <p>{citationOrigins[decision.citation_origin]}</p>}
    {citations.length > 0 && <ul aria-label="Reflector citations">
      {citations.map(({ source_id, quotation }, index) => <li key={index}>
        Source {source_id}
        <blockquote className="retained-stage-quotation">{quotation}</blockquote>
      </li>)}
    </ul>}
  </details>;
}
