import { useCallback } from "react";
import type { SemanticTarget, SourceContextSpan } from "../shared/contracts";
import { ReadState } from "../shared/presentation";
import { useRead } from "../shared/useRead";
import { getEvaluation } from "./api";

export function QuotationContext({ runId }: { runId: string }) {
  const load = useCallback((signal: AbortSignal) => getEvaluation(runId, signal), [runId]);
  const { data, error, retry } = useRead(load);
  if (!data) return <ReadState error={error} retry={retry} />;
  if (data.run_id !== runId) return <p role="alert">Quotation context belongs to a different Run.</p>;
  const targets = data.targets.filter(target => target.decisions.length || Object.keys(target.exact_matches).length);
  if (!targets.length) return <p>No quotation context assessments are available for this Run.</p>;

  return <>{targets.map(target => (
    <details className="semantic-target" key={target.id}>
      <summary>{target.condition} · {target.edge[0]} · {target.edge[1].replaceAll("_", " ")} · {target.edge[2]}</summary>
      <TargetContext target={target} />
    </details>
  ))}</>;
}

function TargetContext({ target }: { target: SemanticTarget }) {
  const quotation = (id: string) => target.quotations.find(quote => quote.id === id);
  const pairLabel = (member: string, id: string) => `${member} / ${id} · Source ${quotation(id)?.source_id}`;

  return <>
    {target.decisions.map(decision => (
      <section key={`${decision.member_id}/${decision.quotation_id}`}>
        <h4>{pairLabel(decision.member_id, decision.quotation_id)} · {decision.verdict}</h4>
        <p className="semantic-source-span">{quotation(decision.quotation_id)?.text}</p>
        <p>{decision.reason}</p>
        {decision.material_differences.length > 0 &&
          <ul>{decision.material_differences.map((difference, index) => <li key={index}>{difference}</li>)}</ul>}
        {target.context_findings?.filter(finding =>
          finding.member_id === decision.member_id && finding.quotation_id === decision.quotation_id,
        ).map(({ occurrence_id, span }) => (
          <ContextSpan key={span.id} occurrence={occurrence_id} span={span} />
        ))}
        {decision.occurrences?.length ? <ul aria-label="Occurrence findings">{decision.occurrences.map(occurrence => (
          <li key={occurrence.id}>{occurrence.id} · {occurrence.basis.replaceAll("_", " ")}</li>
        ))}</ul> : null}
      </section>
    ))}
    {Object.entries(target.exact_matches).map(([member, id]) => {
      const review = target.exact_context_reviews?.find(entry => entry.member_id === member);
      return <section key={member}>
        <h4>{pairLabel(member, id)} · Exact match</h4>
        <p className="semantic-source-span">{quotation(id)?.text}</p>
        {!review && <p>Context unassessed</p>}
        {review && review.flags.length === 0 && <p>No material qualification flagged</p>}
        {review?.flags.map(({ reason, occurrence_id, span }) => (
          <div key={`${span.id}/${span.start}`}>
            <p>Context flag · {reason}</p>
            <ContextSpan occurrence={occurrence_id} span={span} />
          </div>
        ))}
      </section>;
    })}
    {target.context_occurrences && Object.keys(target.context_occurrences).length > 0 &&
      <details>
        <summary>Inspected Source spans</summary>
        {Object.values(target.context_occurrences).flatMap(occurrences => occurrences.map(occurrence => (
          <section key={occurrence.id}>
            <h4>{occurrence.id} · Attachment starts at character {occurrence.start}</h4>
            {occurrence.spans.map(span => <ContextSpan key={span.id} occurrence={occurrence.id} span={span} />)}
          </section>
        )))}
      </details>}
  </>;
}

function ContextSpan({ occurrence, span }: { occurrence: string; span: SourceContextSpan }) {
  return <figure>
    <figcaption>{occurrence} · Character {span.start}{span.clause && ` · ${span.clause}`}</figcaption>
    <blockquote className="semantic-source-span">{span.text}</blockquote>
  </figure>;
}
