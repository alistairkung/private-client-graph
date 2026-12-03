import { useCallback, useMemo } from "react";
import type { RunDetail, SemanticTarget } from "../shared/contracts";
import { ConditionFacts } from "./ConditionFacts";
import { EvidenceExplorer, type EvidenceSample, type SampleMetric } from "./EvidenceExplorer";
import { FamilyResearchPanel } from "./FamilyResearchPanel";
import { awaitingRunScores, conditionPerformance, evidenceMetricLabels, scorePublication, hasUnifiedEvaluation } from "./benchmark-metrics";
import { useRead } from "../shared/useRead";
import { getEvaluation } from "./api";
import { edgeKey } from "./benchmarkEdges";
import type { ConditionProofAssessment } from "./proof-assessment";
import { ConditionStageOutputs } from "./RetainedStageOutputs";

export function BenchmarkSampleExplorer({ run }: { run: RunDetail }) {
  const unified = hasUnifiedEvaluation(run);
  const waitingForRun = awaitingRunScores(run.lifecycle);
  const evaluationId = run.benchmark_v4?.state === "complete" && !(unified && waitingForRun) ? run.id : undefined;
  const load = useCallback(async (signal: AbortSignal) =>
    evaluationId ? { report: await getEvaluation(evaluationId, signal), lifecycle: run.lifecycle } : undefined,
  [evaluationId, run.lifecycle]);
  const { data, error } = useRead(load);
  const report = data && data.lifecycle === run.lifecycle && data.report.run_id === evaluationId ? data.report : undefined;
  const publication = scorePublication(run, report?.state, error);
  const published = publication === "published";
  const byCondition = useMemo(() => {
    const conditions = new Map<string, Map<string, SemanticTarget>>();
    for (const target of report?.targets ?? []) {
      const edges = conditions.get(target.condition) ?? new Map<string, SemanticTarget>();
      edges.set(edgeKey(...target.edge), target);
      conditions.set(target.condition, edges);
    }
    return conditions;
  }, [report]);

  const samples = run.observations.flatMap((observation): EvidenceSample[] => {
    const condition = observation.benchmark;
    if (!condition) return [];
    const consensus = condition.role === "consensus";
    const group = consensus ? "Consensus" : `Family ${condition.family}`;
    const family = run.family_context?.families[condition.family];
    const familyMetrics = run.benchmark?.families[condition.family];
    const waiting = waitingForRun && condition.outcome === "not_attempted";
    const targets = byCondition.get(condition.condition);
    const { planned_proofs } = condition.metrics;
    const verified = targets?.size === planned_proofs && condition.proof_targets.length === planned_proofs
      && condition.proof_targets.every(target => targets.has(edgeKey(...target.edge)));
    const assessment: ConditionProofAssessment | undefined = evaluationId && !consensus ? {
      state: verified && report ? report.state : data || error ? "unavailable" : "loading",
      targets: verified ? targets : new Map(),
    } : undefined;
    const { graphF1, graphPending, proofCompletion, proofPending, completeProofs } =
      conditionPerformance(condition, waiting, assessment, publication);
    const metrics: SampleMetric[] = [];
    if (condition.graph || graphPending || unified) {
      metrics.push({ label: "Graph F1", value: graphF1, rate: published ? condition.graph?.f1 ?? null : null, pending: graphPending });
    }
    if (planned_proofs) metrics.push({ label: evidenceMetricLabels.complete_proof, value: proofCompletion, rate: completeProofs === null ? null : completeProofs / planned_proofs, pending: proofPending });
    return [{
      id: observation.id,
      label: condition.condition,
      title: consensus ? condition.condition : `${group} · ${condition.condition}`,
      group,
      text: consensus ? "Consensus adjudication" : family?.condition_intents[condition.condition]
        ?? (condition.role === "natural" ? undefined : condition.contrast ?? undefined),
      search: [condition.role, condition.contrast, family?.description, family?.primary_axis, ...(family?.secondary_axes ?? [])],
      facts: <ConditionFacts observation={observation} awaitingResult={waiting} assessment={assessment} publication={publication} />,
      research: !consensus && (family || (published && familyMetrics)) && <>
        {family && <FamilyResearchPanel context={family} axisDefinitions={run.family_context?.axis_definitions ?? {}} />}
        {published && familyMetrics && <p>{familyMetrics.valid_graphs}/{familyMetrics.planned_conditions} valid graphs · {familyMetrics.exact_graphs}/{familyMetrics.planned_conditions} exact graphs</p>}
      </>,
      retainedStages: (observation.reflection || observation.result?.completeness) && <ConditionStageOutputs observation={observation}
        parentExperimentId={run.plan.preview.proposal.retained_experiment_id ?? run.experiment_id} />,
      metrics,
      inspection: { observation, assessment },
    }];
  });
  const firstSample = run.observations.find(item => item.benchmark?.role === "natural")?.id;
  return <EvidenceExplorer runId={run.id} samples={samples} firstSample={firstSample} />;
}
