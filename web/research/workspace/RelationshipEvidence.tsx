import { useCallback, useState } from "react";
import type {
  EvidenceQuote,
  ProofTarget,
  ProofMember,
  RunObservation,
  SemanticEvidenceReport,
  SemanticTarget,
  Source,
} from "../shared/contracts";
import { useRead } from "../shared/useRead";
import { getEvaluation } from "./api";
import { edgeKey } from "./benchmarkEdges";
import { evidenceMetricLabels } from "./benchmark-metrics";
import { SourceReader, type Passage } from "./SourceReader";
import { percentMetric } from "../../src/shared/research/presentation";
import "./relationship-evidence.css";

type Edge = [string, string, string];
type ProofAssessment = {
  state: SemanticEvidenceReport["state"] | "loading" | "unavailable";
  target?: SemanticTarget;
};
const assessmentLabels: Record<ProofAssessment["state"], string> = {
  loading: "Exact-only proof · checking assessment status",
  unavailable: "Exact-only proof · evidence equivalence unavailable",
  exact_only: "Exact-only baseline · evidence equivalence pending",
  pending: "Exact-only baseline · evidence equivalence pending or interrupted",
  complete: "Exact and equivalent matches",
  complete_with_failures: "Exact and equivalent matches · assessment finished with failures",
};
const proofLabels = {
  complete: "Complete proof",
  incomplete: "Incomplete proof",
  missed: "Missed relationship",
  without_graph: "Prediction unavailable",
};

export function RelationshipEvidence({
  observation,
  edge,
  semanticRunId,
  onBack,
}: {
  observation: RunObservation;
  edge: Edge;
  semanticRunId?: string;
  onBack: () => void;
}) {
  const key = edgeKey(...edge);
  const sameEdge = (item: { edge: Edge }) => edgeKey(...item.edge) === key;
  const row = observation.relationships.find(sameEdge);
  const benchmark = observation.benchmark;
  const approved = benchmark?.expected_relationships.find(sameEdge);
  const target = benchmark?.proof_targets.find(sameEdge);
  const evaluationId = target && semanticRunId;
  const load = useCallback((signal: AbortSignal) =>
    evaluationId ? getEvaluation(evaluationId, signal) : Promise.resolve(undefined), [evaluationId]);
  const { data, error } = useRead(load);
  const report = data && data.run_id === evaluationId ? data : undefined;
  const assessedTarget = report?.targets.find(item => item.condition === benchmark?.condition && sameEdge(item));
  const assessment: ProofAssessment | undefined = evaluationId ? {
    state: assessedTarget && report ? report.state : (error || data ? "unavailable" : "loading"),
    target: assessedTarget,
  } : undefined;
  return (
    <EvidenceComparison
      key={JSON.stringify([observation.id, key])}
      edge={edge}
      target={target}
      assessment={assessment}
      qualifiedExpected={Boolean(approved && (benchmark?.role === "natural" || benchmark?.role === "matched"))}
      expected={approved?.quotes ?? row?.expected ?? []}
      predicted={benchmark?.outcome === "scored" ? (row?.predicted ?? []) : []}
      sources={observation.sources ?? []}
      onBack={onBack}
    />
  );
}

type OpenPassage = (passage: Passage, trigger: HTMLButtonElement) => void;

function QuoteButton({
  passage,
  label,
  open,
}: {
  passage: Passage;
  label: string;
  open: OpenPassage;
}) {
  return (
    <button
      className="quote-preview"
      type="button"
      aria-label={`Read ${label} quotation from ${passage.source_id}: ${passage.text.slice(0, 72)}${passage.text.length > 72 ? "…" : ""}`}
      onClick={(event) => open(passage, event.currentTarget)}
    >
      <span className="quote-origin">
        {label} · {passage.source_id}
      </span>
      <q>{passage.text}</q>
    </button>
  );
}

export function EvidenceComparison({
  edge,
  target,
  assessment,
  qualifiedExpected = false,
  expected,
  predicted,
  sources,
  note,
  onBack,
}: {
  edge: Edge;
  target?: ProofTarget;
  assessment?: ProofAssessment;
  qualifiedExpected?: boolean;
  expected: EvidenceQuote[];
  predicted: EvidenceQuote[];
  sources: Source[];
  note?: string;
  onBack: () => void;
}) {
  const [reader, setReader] = useState<{
    passage: Passage;
    trigger: HTMLButtonElement;
    sequence: number;
  }>();
  const open: OpenPassage = (passage, trigger) => {
    setReader((previous) => ({
      passage,
      trigger,
      sequence: (previous?.sequence ?? 0) + 1,
    }));
  };
  function closeReader() {
    reader?.trigger.focus();
    setReader(undefined);
  }
  return (
    <section
      className="relationship-evidence"
      aria-label="Selected relationship evidence"
      tabIndex={-1}
    >
      <header>
        <h4>Supporting evidence</h4>
        <button className="secondary" type="button" onClick={onBack}>
          Return to selected relationship
        </button>
      </header>
      <p className="evidence-edge">
        {edge[0]} · {edge[1].replaceAll("_", " ")} · {edge[2]}
      </p>
      {note && <p>{note}</p>}
      {target ? (
        <ProofAlternatives
          target={target}
          assessment={assessment}
          predicted={predicted}
          open={open}
          onChange={() => setReader(undefined)}
        />
      ) : qualifiedExpected && (
        <p>No formal proof target is annotated for this expected relationship.</p>
      )}
      {(!target || expected.length > 0 || predicted.length > 0) && (
        <details
          className="ordinary-quotes"
          open={target ? undefined : true}
          onToggle={(event) => {
            if (
              !event.currentTarget.open &&
              reader &&
              event.currentTarget.contains(reader.trigger)
            )
              setReader(undefined);
          }}
        >
          <summary>
            Other relationship quotations · {expected.length} approved ·{" "}
            {predicted.length} predicted
          </summary>
          <div>
            {expected.map((q) => (
              <QuoteButton key={q.id} passage={q} label="Approved" open={open} />
            ))}
            {predicted.map((q) => (
              <QuoteButton key={q.id} passage={q} label="Predicted" open={open} />
            ))}
            {!expected.length && !predicted.length && (
              <p>No retained quotations for this relationship.</p>
            )}
          </div>
        </details>
      )}
      {reader && (
        <SourceReader
          key={reader.sequence}
          passage={reader.passage}
          source={sources.find((s) => s.id === reader.passage.source_id)}
          onClose={closeReader}
        />
      )}
    </section>
  );
}

function ProofAlternatives({
  target,
  assessment,
  predicted,
  open,
  onChange,
}: {
  target: ProofTarget;
  assessment?: ProofAssessment;
  predicted: EvidenceQuote[];
  open: OpenPassage;
  onChange: () => void;
}) {
  const completed = assessment?.state === "complete" || assessment?.state === "complete_with_failures";
  const assessed = completed ? assessment.target : undefined;
  const equivalents = equivalentMembers(assessed, predicted);
  const alternatives = target.alternatives.map(({ members }, index) => {
    const route = assessed?.routes[index];
    const count = route?.matched_members.length ?? members.filter(member => member.attached).length;
    return { members, count, complete: route?.complete ?? (members.length > 0 && count === members.length) };
  });
  const [selected, setIndex] = useState<number>();
  const completedIndex = alternatives.findIndex(alternative => alternative.complete);
  const index = selected ?? Math.max(0, completedIndex);
  const status = completedIndex >= 0 ? "complete" : target.status;
  const coverage = assessed && target.joint_only
    ? Math.max(...assessed.routes.map(route => route.matched_members.length / route.members.length))
    : target.best_alternative_coverage;
  return (
    <section aria-label="Sufficient Evidence Alternatives">
      <h5>Sufficient Evidence Alternatives</h5>
      <p>
        {proofLabels[status]}
        {target.joint_only && " · Multiple Sources required"}
      </p>
      {assessment && <p role="status">{assessmentLabels[assessment.state]}</p>}
      {coverage != null && (
        <p>{evidenceMetricLabels.joint_only_coverage} for this relationship · {percentMetric(coverage)}</p>
      )}
      {alternatives.length > 1 && (
        <div
          className="proof-choices"
          role="group"
          aria-label="Choose evidence alternative"
        >
          {alternatives.map(({ members, count, complete }, i) => (
              <button
                type="button"
                key={i}
                aria-pressed={i === index}
                aria-label={`Alternative ${i + 1}, ${complete ? "complete" : "incomplete"}, ${count} of ${members.length} ${assessed ? "matched" : "attached"}`}
                onClick={() => {
                  setIndex(i);
                  onChange();
                }}
              >
                <b>
                  {i + 1} {complete ? "✓" : "○"}
                </b>
                <small>
                  {count}/{members.length}
                </small>
              </button>
          ))}
        </div>
      )}
      <ul
        className="proof-members"
        aria-label={`Members of alternative ${index + 1}`}
      >
        {alternatives[index]?.members.map((member) => {
          const attached = predicted.filter(
            (q) => q.source_id === member.source_id,
          );
          const match = equivalents.get(passageKey(member));
          const status = memberStatus(target.status, member, attached, Boolean(match));
          return (
            <li key={passageKey(member)}>
              <span className="member-status" data-kind={status.kind}>
                <span aria-hidden="true">{status.glyph}</span>{" "}
                <span>{status.label}</span>
              </span>
              <QuoteButton passage={member} label="Approved" open={open} />
              {(match?.quotations ?? (status.kind === "mismatch" ? attached : [])).map((q) => (
                <QuoteButton key={q.id} passage={q} label="Attached" open={open} />
              ))}
              {match?.context.map(({ quotation_id, span }) => (
                <div key={`${quotation_id}/${span.id}`}>
                  <span className="quote-origin">Context used · {member.source_id}{span.clause && ` · ${span.clause}`}</span>
                  <q className="semantic-source-span">{span.text}</q>
                </div>
              ))}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function memberStatus(
  status: ProofTarget["status"],
  member: ProofMember,
  attached: EvidenceQuote[],
  equivalent: boolean,
) {
  if (status === "without_graph")
    return { kind: "unavailable", glyph: "○", label: "Prediction unavailable" };
  if (status === "missed")
    return { kind: "missing", glyph: "−", label: "Relationship missing" };
  if (member.attached)
    return { kind: "exact", glyph: "✓", label: "Exact quotation attached" };
  if (equivalent)
    return { kind: "equivalent", glyph: "✓", label: "Equivalent quotation credited" };
  return attached.length
    ? { kind: "mismatch", glyph: "≠", label: "Quotation differs" }
    : {
        kind: "missing",
        glyph: "−",
        label: "Source missing from this relationship",
      };
}

function passageKey({ source_id, text }: Pick<Passage, "source_id" | "text">) {
  return JSON.stringify([source_id, text]);
}

function equivalentMembers(target: SemanticTarget | undefined, predicted: EvidenceQuote[]) {
  const credited = new Set(target?.semantic_members);
  return new Map(target?.members.filter(member => credited.has(member.id)).map(member => {
    const quotationIds = new Set(target.decisions.filter(decision =>
      decision.member_id === member.id && decision.verdict === "Equivalent",
    ).map(decision => decision.quotation_id));
    const creditedPassages = new Set(target.quotations.filter(quote => quotationIds.has(quote.id)).map(passageKey));
    return [passageKey(member), {
      quotations: predicted.filter(quote => creditedPassages.has(passageKey(quote))),
      context: (target.context_findings ?? []).filter(finding =>
        finding.member_id === member.id && quotationIds.has(finding.quotation_id),
      ),
    }];
  }));
}
