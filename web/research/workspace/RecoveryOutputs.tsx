import type { RecoveryAttemptAudit, RecoveryFlagAudit, RunObservation } from "../shared/contracts";

type Recovery = NonNullable<RunObservation["recovery"]>;

export function RecoveryOutputs({ recovery, parentExperimentId }: {
  recovery: Recovery; parentExperimentId: string;
}) {
  const originLink = (run: string) => `#${new URLSearchParams({ workspace: parentExperimentId, run })}`;
  return <details>
    <summary>Evidence Recovery · {recovery.status.replaceAll("_", " ")}</summary>
    <p><a href={originLink(recovery.parent_run_id)}>Exact-Edge Reflector parent Run <code>{recovery.parent_run_id}</code></a></p>
    <p><a href={originLink(recovery.discovery_run_id)}>Parallel Discovery origin Run <code>{recovery.discovery_run_id}</code></a></p>
    {recovery.failure_detail && <p>{recovery.failure_detail}</p>}
    {recovery.status === "fallback" && <p>The verified parent graph and original flags were published. Proposed changes were withheld.</p>}
    {recovery.status === "no_flags" && <p>No unresolved parent flags; no recovery calls were needed.</p>}
    {recovery.status === "inherited_unavailable" && <p>The parent graph was unavailable; no recovery calls were made.</p>}
    {recovery.flags.map(flag => <FlagOutput key={flag.flag.flag_id} flag={flag} />)}
    {Object.entries(recovery.responses ?? {}).map(([identity, response]) => <details key={identity}>
      <summary>Retained provider response · {identity}</summary>
      <pre>{JSON.stringify(response, null, 2)}</pre>
    </details>)}
    <p>Applied decisions describe graph publication. Documentary correctness requires independent review.</p>
  </details>;
}

function FlagOutput({ flag: audit }: { flag: RecoveryFlagAudit }) {
  const { flag, search } = audit;
  const plan = audit.plan?.decision;
  const decision = audit.decision?.decision;
  const relationship = flag.relationship;
  return <details>
    <summary>{audit.applied ? "Applied" : "Unresolved / withheld"} · {relationship.source_name} · {relationship.relationship_type.replaceAll("_", " ")} · {relationship.target_name}</summary>
    <p>Original uncertainty · {flag.rationale}</p>
    <p>Flag <code>{flag.flag_id}</code></p>
    {audit.diagnostic && <p>{audit.diagnostic}</p>}
    <AttemptOutput label="Planning" attempt={audit.planning} />
    {plan?.status === "search" && <>
      <p>Missing fact · {plan.missing_fact}</p>
      <ul aria-label="Search hints">{plan.hints.map(hint => <li key={hint.id}>{hint.kind.replaceAll("_", " ")} · {hint.text}</li>)}</ul>
    </>}
    {plan?.status === "skip" && <p>{audit.planning.status === "completed" ? "Valid skip" : "Rejected skip"} · {plan.reason.replaceAll("_", " ")} · {plan.explanation}</p>}
    <details><summary>Existing Evidence and Reflector citations</summary>
      <h4>Original attached Evidence</h4>
      {flag.existing_evidence.map((quote, index) => <blockquote key={index}>Source {quote.source_id}: {quote.quotation}</blockquote>)}
      <h4>Reflector citations</h4>
      {flag.citations.map((quote, index) => <blockquote key={index}>Source {quote.source_id}: {quote.quotation}</blockquote>)}
    </details>
    {search && <details>
      <summary>Source search · {search.passages.length} verified passages</summary>
      <p>Literal matches locate passages; they do not establish documentary support.</p>
      {!search.passages.length && <p>No passages located. A retrieval miss does not justify removal.</p>}
      {search.coverage.map(row => <p key={row.source_id}>Source {row.source_id} · {row.covered_hits} / {row.eligible_hits} hits covered · {row.omitted_source_cap + row.omitted_flag_cap} omitted by caps</p>)}
      {search.passages.map(passage => <details key={passage.id}>
        <summary>{passage.id} · Source {passage.source_id} · characters {passage.start}–{passage.end}</summary>
        <blockquote className="retained-stage-quotation">{passage.text}</blockquote>
        <p>Source SHA-256 <code>{search.source_hashes[passage.source_id]}</code></p>
      </details>)}
    </details>}
    {audit.reassessment && <AttemptOutput label="Reassessment" attempt={audit.reassessment} />}
    {decision && <>
      <p>{audit.applied ? "Applied verdict" : "Retained verdict; not applied"} · {decision.status}</p>
      <p>{decision.rationale}</p>
      {decision.status === "unresolved" && <p>{decision.reason.replaceAll("_", " ")}</p>}
      <p>Passages · {decision.passage_ids.join(" · ") || "None"}</p>
      {decision.status === "confirm" && decision.attachments.map((attachment, index) => <blockquote key={index}>
        Proposed attachment from {attachment.passage_id}: {attachment.quotation}<p>{attachment.explanation}</p>
      </blockquote>)}
    </>}
    {audit.added_attachments.map((quote, index) => <blockquote key={index}>
      Applied addition · Source {quote.source_id} · characters {quote.start}–{quote.end}: {quote.quotation}
      <p>{quote.explanation} · Passage {quote.passage_id} · Receipt {quote.receipt_id}</p>
    </blockquote>)}
  </details>;
}

function AttemptOutput({ label, attempt }: { label: string; attempt: RecoveryAttemptAudit }) {
  return <details>
    <summary>{label} · {attempt.status.replaceAll("_", " ")}</summary>
    <p>Attempt {attempt.attempt_id}</p>
    {attempt.failure_detail && <p>{attempt.failure_detail}</p>}
    {attempt.status === "uncertain" && <p>This reservation counts toward the budget and will not be retried.</p>}
    <p>Provider latency · {attempt.provider_seconds == null ? "Unavailable" : `${attempt.provider_seconds.toFixed(2)} s`}</p>
    {attempt.returned_model && <p>Returned model · {attempt.returned_model}</p>}
    <details><summary>Retained usage and validation record</summary><pre>{JSON.stringify(attempt, null, 2)}</pre></details>
  </details>;
}
