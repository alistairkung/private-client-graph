import { useState } from "react";
import type { RunObservation } from "../shared/contracts";

const outcomeExplanation = {
  parse_failure: "The model response could not be read as relationship data.",
  validation_failure: "The extracted relationships did not pass graph validation.",
  provider_failure: "The model provider request failed before a graph could be built.",
  uncertain: "This Run did not record a verified prediction for this input.",
  scored: "The saved graph could not be read. Reload the Run to try again.",
};

export function UnavailablePrediction({
  observation,
  inspectExpectedRelationships,
}: {
  observation: RunObservation;
  inspectExpectedRelationships?: () => void;
}) {
  const condition = observation.benchmark;
  const resolving = observation.configuration === "generative_full_source";
  const candidates = condition?.parsed_prediction?.relationships;
  const diagnostic = condition?.failure_detail ?? observation.reason;
  const outcome = condition?.outcome;
  const explanation = outcome === "not_attempted"
    ? (resolving ? "This input is awaiting resolution." : "This input is awaiting extraction.")
    : outcome ? outcomeExplanation[outcome] : "This Run has no saved prediction for this input.";
  const sources = observation.sources ?? [];
  const [sourceIndex, setSourceIndex] = useState(0);
  const source = sources[sourceIndex];
  return (
    <section
      className="prediction-unavailable"
      aria-label="Unavailable prediction"
    >
      <h4>Predicted graph unavailable</h4>
      <p role={outcome === "scored" ? "alert" : undefined}>{explanation}</p>
      <p>The Expected graph is available below.{inspectExpectedRelationships && " Its relationships link to reference Evidence."}</p>
      {inspectExpectedRelationships && <button className="secondary" type="button" onClick={inspectExpectedRelationships}>
        Inspect expected relationships
      </button>}
      {diagnostic && <details>
        <summary>Prediction diagnostics</summary>
        <p>{diagnostic}</p>
      </details>}
      {candidates && (
        <details>
          <summary>Retained candidates · {candidates.length}</summary>
          {candidates.length ? (
            <ol className="failure-records" aria-label="Parsed candidates">
              {candidates.map((row, index) => (
                <li key={index}>
                  <strong>
                    {row.source_name} ·{" "}
                    {row.relationship_type.replaceAll("_", " ")} ·{" "}
                    {row.target_name}
                  </strong>
                  <p>
                    {row.source_id} · <q>{row.supporting_text}</q>
                  </p>
                </li>
              ))}
            </ol>
          ) : (
            <p>The parsed result contained no candidates.</p>
          )}
        </details>
      )}
      {source && (
        <details>
          <summary>Frozen Sources · {sources.length}</summary>
          <label>
            Source in retained order
            <select
              value={sourceIndex}
              onChange={(event) => setSourceIndex(Number(event.target.value))}
            >
              {sources.map((item, index) => (
                <option key={item.id} value={index}>
                  {index + 1}. {item.title} · {item.id}
                </option>
              ))}
            </select>
          </label>
          <div
            className="failure-records"
            tabIndex={0}
            role="region"
            aria-label="Full frozen Source"
          >
            {source.text}
          </div>
        </details>
      )}
    </section>
  );
}
