import type { RunObservation, SourcedRelationshipCandidate } from "../shared/contracts";
import { edgeKey } from "./benchmarkEdges";

type Reconciliation = NonNullable<RunObservation["reconciliation"]>;
type Decision = NonNullable<Reconciliation["decisions"]>[number];
type Supported = NonNullable<Reconciliation["final_supported"]>["relationships"][number];
type Processing = NonNullable<Reconciliation["deterministic_processing"]>;
type VerifiedEvidence = Reconciliation["evidence"][number];
type Relationship = Pick<SourcedRelationshipCandidate, "source_name" | "relationship_type" | "target_name">;

const dispositionLabels: Record<Decision["disposition"], string> = {
  retain: "Retain",
  add: "Add",
  correct: "Correct",
  remove: "Remove",
  unresolved: "Unresolved",
};

export function ReconciliationOutputs({ observation, reconciliation }: {
  observation: RunObservation; reconciliation: Reconciliation;
}) {
  const supported = reconciliation.final_supported;
  const processing = reconciliation.deterministic_processing;
  return <details>
    <summary>{processing ? "Hybrid Reconciler" : "Reconciler"} · {reconciliation.status.replaceAll("_", " ")}</summary>
    {reconciliation.attempt_id && <p>Attempt {reconciliation.attempt_id}</p>}
    {reconciliation.failure_detail && !processing?.failure_detail && <p>{reconciliation.failure_detail}</p>}
    {!supported && reconciliation.decisions === null && <p>No structured reconciliation output was retained.</p>}
    {reconciliation.decisions?.length === 0 && <p>No relationships required adjudication.</p>}
    {reconciliation.decisions?.map((decision, index) => (
      <DecisionDetails key={index} observation={observation} reconciliation={reconciliation} decision={decision} />
    ))}
    {supported?.relationships.map(item => <SupportedDetails key={relationshipLabel(item.relationship)}
      reconciliation={reconciliation} item={item} />)}
    {supported?.unresolved?.map((issue, index) => <details key={index}>
      <summary>Unresolved · {issue.anchor_refs.join(", ")}</summary>
      <p>{issue.rationale}</p>
      <EvidenceReferences label="Documentary rationale quotations" references={issue.evidence_refs ?? []}
        evidence={new Map(reconciliation.evidence.map(pair => [pair.reference, pair]))} />
    </details>)}
    {supported && supported.relationships.length === 0 && <p>No supported relationships were selected.</p>}
    {!supported && reconciliation.decisions === null && reconciliation.raw_response && <details>
      <summary>Retained reconciliation response</summary>
      <pre>{JSON.stringify(reconciliation.raw_response, null, 2)}</pre>
    </details>}
  </details>;
}

const processingStatuses: Record<Processing["status"], string> = {
  not_run: "Deterministic processing did not run.",
  validation_failed: "Candidate validation failed.",
  construction_failed: "Canonical graph construction failed.",
  awaiting_publication: "Validated from the sealed response. Awaiting graph publication.",
  constructed: "Canonical graph constructed.",
};

export function DeterministicProcessing({ processing }: { processing: Processing }) {
  const groups = [
    ["Retained candidates", processing.retained],
    ["Supported relationships added", processing.added],
    ["Omitted candidates", processing.omitted],
  ] as const;
  return <details>
    <summary>Deterministic Processing</summary>
    <p>{processingStatuses[processing.status]}</p>
    {processing.failure_detail && <p>{processing.failure_detail}</p>}
    {groups.map(([label, edges]) => !!edges?.length && <section key={label}>
      <h5>{label}</h5>
      <ul>{edges.map(edge => <li key={JSON.stringify(edge)}>{tripleLabel(edge)}</li>)}</ul>
    </section>)}
    {!!processing.corrections?.length && <section>
      <h5>Corrections</h5>
      <ul>{processing.corrections.map(({ anchor, original, final }) =>
        <li key={JSON.stringify(final)}>{anchor} · {tripleLabel(original)} → {tripleLabel(final)}</li>,
      )}</ul>
    </section>}
  </details>;
}

export function SelectedReconciliationDecision({ observation, edge }: {
  observation: RunObservation; edge: [string, string, string];
}) {
  const reconciliation = observation.reconciliation;
  if (!reconciliation || observation.benchmark?.outcome !== "scored") return null;
  const selected = edgeKey(...edge);
  const supported = reconciliation.final_supported?.relationships.find(({ relationship }) =>
    edgeKey(relationship.source_name, relationship.relationship_type, relationship.target_name) === selected);
  if (supported) return <SupportedDetails reconciliation={reconciliation} item={supported} />;
  const decision = reconciliation.decisions?.find(({ relationship }) => relationship
    && edgeKey(relationship.source_name, relationship.relationship_type, relationship.target_name) === selected);
  return decision ? <DecisionDetails observation={observation} reconciliation={reconciliation} decision={decision} /> : null;
}

function SupportedDetails({ reconciliation, item }: { reconciliation: Reconciliation; item: Supported }) {
  return <details>
    <summary>{relationshipLabel(item.relationship)}</summary>
    <p>{item.rationale}</p>
    <p>Worker claim · {item.anchor}</p>
    <EvidenceReferences label={reconciliation.status === "completed" ? "Attached quotations" : "Proposed attachments"}
      references={item.evidence_refs} evidence={new Map(reconciliation.evidence.map(pair => [pair.reference, pair]))} />
  </details>;
}

function DecisionDetails({ observation, reconciliation, decision }: {
  observation: RunObservation; reconciliation: Reconciliation; decision: Decision;
}) {
  const inputs = new Map(reconciliation.inputs.map(input => [input.reference, input]));
  const evidence = new Map(reconciliation.evidence.map(pair => [pair.reference, pair]));
  const attached = new Set(decision.attachments);
  const rationaleOnly = decision.rationale_evidence.filter(reference => !attached.has(reference));
  const describedInput = (reference: string) => {
    const input = inputs.get(reference);
    if (!input) return reference;
    const worker = observation.parallel_discovery?.workers.find(item => item.role === input.role);
    const claim = input.kind === "candidate"
      ? worker?.payload?.relationships[input.index]
      : worker?.payload?.findings[input.index];
    return [reference, `${workerLabel(input.role)} ${input.kind}`, claim && relationshipLabel(claim)]
      .filter(Boolean).join(" · ");
  };

  return <details>
    <summary>{dispositionLabels[decision.disposition]}{decision.relationship && ` · ${relationshipLabel(decision.relationship)}`}</summary>
    <p>{decision.rationale}</p>
    <h5>Worker items addressed</h5>
    <ul>{decision.inputs.map(reference => <li key={reference}>{describedInput(reference)}</li>)}</ul>
    <EvidenceReferences label={reconciliation.status === "completed" ? "Attached quotations" : "Proposed attachments"}
      references={decision.attachments} evidence={evidence} />
    <EvidenceReferences label="Documentary rationale quotations" references={rationaleOnly} evidence={evidence} />
    {!!decision.context_sources.length && <p>Source context · {decision.context_sources.join(", ")}</p>}
  </details>;
}

function EvidenceReferences({ label, references, evidence }: {
  label: string; references: string[]; evidence: Map<string, VerifiedEvidence>;
}) {
  if (!references.length) return null;
  return <>
    <h5>{label}</h5>
    <ul>{references.map((reference, index) => {
      const pair = evidence.get(reference);
      if (!pair) return <li key={index}>Unverified quotation reference · {reference}</li>;
      return <li key={index}>
        {reference} · Source {pair.source_id}
        <blockquote className="retained-stage-quotation">{pair.supporting_text}</blockquote>
        <ul>{pair.occurrences.map((occurrence, index) => <li key={index}>
          {workerLabel(occurrence.role)} · {occurrence.item_reference}
          {occurrence.quotation_index != null && ` · quotation ${occurrence.quotation_index + 1}`}
          {" · attempt "}{occurrence.attempt_id}
        </li>)}</ul>
      </li>;
    })}</ul>
  </>;
}

function relationshipLabel({ source_name, relationship_type, target_name }: Relationship) {
  return tripleLabel([source_name, relationship_type, target_name]);
}

function tripleLabel([source, type, target]: [string, string, string]) {
  return `${source} · ${type.replaceAll("_", " ")} · ${target}`;
}

function workerLabel(role: string) {
  return role === "graph_worker" ? "Graph Worker" : "Evidence Worker";
}
