import type { RunObservation } from "../shared/contracts";
import { conditionPerformance, evidenceMetricLabels, formatF1Basis } from "./benchmark-metrics";
import type { ConditionProofAssessment } from "./proof-assessment";

export function ConditionFacts({ observation, awaitingResult = false, assessment }: {
  observation: RunObservation;
  awaitingResult?: boolean;
  assessment?: ConditionProofAssessment;
}) {
  const condition = observation.benchmark;
  if (!condition) return null;
  const { graph, metrics } = condition;
  const { graphF1, graphPending, proofCompletion, proofBasis } = conditionPerformance(condition, awaitingResult, assessment);
  if (!graph && !graphPending && !metrics.planned_proofs) return null;
  return (
    <dl className="condition-facts">
      {(graph || graphPending) && <div>
        <dt>Graph F1</dt>
        <dd><strong>{graphF1}</strong>{graph && <small>{formatF1Basis(graph.tp, graph.fp, graph.fn)}</small>}</dd>
      </div>}
      {metrics.planned_proofs > 0 && <div>
        <dt>{evidenceMetricLabels.complete_proof}</dt>
        <dd><strong>{proofCompletion}</strong><small>Annotated relationships{proofBasis && ` · ${proofBasis}`}</small></dd>
      </div>}
    </dl>
  );
}
