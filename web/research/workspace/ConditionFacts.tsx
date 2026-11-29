import type { RunObservation } from "../shared/contracts";
import { conditionPerformance, evidenceMetricLabels, formatF1Basis } from "./benchmark-metrics";

export function ConditionFacts({ observation, awaitingResult = false }: {
  observation: RunObservation;
  awaitingResult?: boolean;
}) {
  const condition = observation.benchmark;
  if (!condition) return null;
  const { graph, metrics } = condition;
  const { graphF1, graphPending, proofCompletion } = conditionPerformance(condition, awaitingResult);
  if (!graph && !graphPending && !metrics.planned_proofs) return null;
  return (
    <dl className="condition-facts">
      {(graph || graphPending) && <div>
        <dt>Graph F1</dt>
        <dd><strong>{graphF1}</strong>{graph && <small>{formatF1Basis(graph.tp, graph.fp, graph.fn)}</small>}</dd>
      </div>}
      {metrics.planned_proofs > 0 && <div>
        <dt>{evidenceMetricLabels.complete_proof}</dt>
        <dd><strong>{proofCompletion}</strong><small>Annotated relationships</small></dd>
      </div>}
    </dl>
  );
}
