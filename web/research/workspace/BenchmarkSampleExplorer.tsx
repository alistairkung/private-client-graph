import type { RunDetail } from "../shared/contracts";
import { ConditionFacts } from "./ConditionFacts";
import { EvidenceExplorer, type EvidenceSample, type SampleMetric } from "./EvidenceExplorer";
import { FamilyResearchPanel } from "./FamilyResearchPanel";
import { awaitingRunScores, conditionPerformance, evidenceMetricLabels } from "./benchmark-metrics";

export function BenchmarkSampleExplorer({ run }: { run: RunDetail }) {
  const samples = run.observations.flatMap((observation): EvidenceSample[] => {
    const condition = observation.benchmark;
    if (!condition) return [];
    const consensus = condition.role === "consensus";
    const group = consensus ? "Consensus" : `Family ${condition.family}`;
    const family = run.family_context?.families[condition.family];
    const familyMetrics = run.benchmark?.families[condition.family];
    const waiting = awaitingRunScores(run.lifecycle) && condition.outcome === "not_attempted";
    const { graphF1, graphPending, proofCompletion, proofPending } = conditionPerformance(condition, waiting);
    const { complete_proofs, planned_proofs } = condition.metrics;
    const metrics: SampleMetric[] = [];
    if (condition.graph || graphPending) metrics.push({ label: "Graph F1", value: graphF1, rate: condition.graph?.f1 ?? null, pending: graphPending });
    if (planned_proofs) metrics.push({ label: evidenceMetricLabels.complete_proof, value: proofCompletion, rate: complete_proofs / planned_proofs, pending: proofPending });
    return [{
      id: observation.id,
      label: condition.condition,
      title: consensus ? condition.condition : `${group} · ${condition.condition}`,
      group,
      text: consensus ? "Consensus adjudication" : family?.condition_intents[condition.condition]
        ?? (condition.role === "natural" ? undefined : condition.contrast ?? undefined),
      search: [condition.role, condition.contrast, family?.description, family?.primary_axis, ...(family?.secondary_axes ?? [])],
      facts: <ConditionFacts observation={observation} awaitingResult={waiting} />,
      research: !consensus && (family || familyMetrics) && <>
        {family && <FamilyResearchPanel context={family} axisDefinitions={run.family_context?.axis_definitions ?? {}} />}
        {familyMetrics && <p>{familyMetrics.valid_graphs}/{familyMetrics.planned_conditions} valid graphs · {familyMetrics.exact_graphs}/{familyMetrics.planned_conditions} exact graphs</p>}
      </>,
      metrics,
      inspection: { observation },
    }];
  });
  const firstSample = run.observations.find(item => item.benchmark?.role === "natural")?.id;
  return <EvidenceExplorer runId={run.id} samples={samples} firstSample={firstSample}
    showSemanticEvidence={run.benchmark_v4?.state === "complete"} />;
}
