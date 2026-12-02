import type { CompletenessAudit } from "../shared/contracts";

const outcomes: Record<CompletenessAudit["status"], string> = {
  completed: "Completed",
  empty_graph: "Inherited empty graph",
  fallback: "Parent graph preserved after enrichment failure",
  inherited_unavailable: "Inherited unavailable graph",
  not_selected: "Outside the selected panel",
};

export function CompletenessOutputs({ audit, parentExperimentId }: {
  audit: CompletenessAudit; parentExperimentId: string;
}) {
  const rejections = new Map(audit.rejections?.map(rejection => [rejection.index, rejection]));
  return <section>
    <h4>Evidence Completeness · {outcomes[audit.status]}</h4>
    <p>Verified Reflector origin · <a href={`#${new URLSearchParams({ workspace: parentExperimentId, run: audit.parent_run_id })}`}>
      {audit.parent_run_id}
    </a></p>
    {audit.failure_detail && <p>{audit.failure_detail}</p>}
    <p>{audit.eligible_relationship_ids.length} eligible relationships · {audit.unresolved.length} preserved flags ·{" "}
      {audit.published_indices.length} additions · {audit.duplicate_indices.length} duplicates
      {rejections.size > 0 && ` · ${rejections.size} rejected`}</p>
    {audit.attempt_id && <p>Attempt {audit.attempt_id}</p>}
    {[audit.receipt_sha256, audit.selection_receipt_sha256].filter(Boolean).map(hash => <p key={hash}>Verified receipt · {hash}</p>)}
    {audit.proposed.length > 0 && <ul>
      {audit.proposed.map((item, index) => {
        const rejection = rejections.get(index);
        const disposition = audit.published_indices.includes(index) ? "Published" :
          audit.duplicate_indices.includes(index) ? "Duplicate" : rejection ? "Rejected" : "Unpublished";
        return <li key={index}>
          <strong>{item.relationship_id} · {item.source_id} · {disposition}</strong>
          <blockquote className="retained-stage-quotation">{item.quotation}</blockquote>
          <p>{item.explanation}</p>
          {rejection && <p>{rejection.detail}</p>}
        </li>;
      })}
    </ul>}
    {audit.unresolved.length > 0 && <details>
      <summary>Inherited uncertainty flags</summary>
      <ul>{audit.unresolved.map((item, index) => <li key={index}>
        {item.relationship.source_name} · {item.relationship.relationship_type} · {item.relationship.target_name}
        <p>{item.rationale}</p>
      </li>)}</ul>
    </details>}
    {audit.search_plan.length > 0 && <details>
      <summary>Search queries and returned passages</summary>
      <pre>{JSON.stringify({ queries: audit.search_plan, searches: audit.searches }, null, 2)}</pre>
    </details>}
  </section>;
}
