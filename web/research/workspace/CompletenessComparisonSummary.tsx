import type { ReconciliationComparison } from "../shared/contracts";

export function CompletenessComparisonSummary({ comparison }: { comparison: ReconciliationComparison }) {
  const attachments = comparison.verified_attachments;
  return <section aria-label="Paired Evidence Completeness outcomes">
    <h4>Paired Evidence Completeness outcomes</h4>
    <p>Verified attachments · {attachments?.preserved ?? 0} preserved · {attachments?.added ?? 0} added · {attachments?.omitted ?? 0} omitted</p>
    <p>Published graphs lost · {comparison.lost_graphs ?? 0}</p>
    <details>
      <summary>Evidence Completeness by Condition</summary>
      <ul>{comparison.conditions.map(condition => <li key={condition.condition}>
        <strong>{condition.family} · {condition.condition}{condition.reference_scope === "consensus" && " · Consensus"}</strong>
        {condition.reconciliation_status && <p>{condition.reconciliation_status.replaceAll("_", " ")}</p>}
        {condition.child_failure_detail && <p>{condition.child_failure_detail}</p>}
        <p>Attachments added · {condition.verified_attachments.added}</p>
        <ProofTargets label="Newly completed proof targets" edges={condition.newly_completed_proofs ?? []} />
        <ProofTargets label="Regressed proof targets" edges={condition.regressed_proofs ?? []} />
      </li>)}</ul>
    </details>
  </section>;
}

function ProofTargets({ label, edges }: {
  label: string; edges: NonNullable<ReconciliationComparison["conditions"][number]["newly_completed_proofs"]>;
}) {
  if (!edges.length) return null;
  return <>
    <h5>{label}</h5>
    <ul>{edges.map(edge => <li key={JSON.stringify(edge)}>{edge[0]} · {edge[1].replaceAll("_", " ")} · {edge[2]}</li>)}</ul>
  </>;
}
