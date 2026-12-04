import type { PerformanceTableRun } from "./PerformanceRunTable";

export type IncompleteCost = {
  knownSubtotal: number | null;
  currency: string | null;
  unpricedAttempts: number;
  unknownUsageAttempts: number;
  upperBound: number | null;
  basis: "frozen_rates" | "reference_rate" | "sealed_graph_reference_rate";
};

const rateLabels: Record<IncompleteCost["basis"], string> = {
  frozen_rates: "Frozen rates", reference_rate: "Reference rates",
  sealed_graph_reference_rate: "Graph stages at sealed reference rates",
};

function amount(value: number | null, currency: string | null, upper = false) {
  if (value === null || !currency || !Number.isFinite(value)) return "Unavailable";
  const displayed = upper ? Math.ceil(value * 10_000) / 10_000 : value;
  return `${currency} ${displayed.toFixed(4)}`;
}

export function IncompleteRunCosts({ rows }: { rows: PerformanceTableRun[] }) {
  const estimates = rows.flatMap(({ run, number }) => run.incompleteCost
    ? [{ id: run.id, name: run.displayName ?? `Run ${number}`, cost: run.incompleteCost }] : []);
  if (!estimates.length) return null;
  return (
    <div className="table-scroll">
      <p>Incomplete cost estimates are shown separately. The plots compare complete pipeline estimates.</p>
      <table>
        <caption>Incomplete cost estimates</caption>
        <thead><tr>
          <th scope="col">Run</th><th scope="col">Known subtotal</th>
          <th scope="col">Unpriced attempts</th><th scope="col">Missing or invalid usage</th>
          <th scope="col">Conservative upper bound</th>
        </tr></thead>
        <tbody>{estimates.map(({ id, name, cost }) => (
          <tr key={id}>
            <th scope="row">{name}</th>
            <td>{amount(cost.knownSubtotal, cost.currency)}<small> · {rateLabels[cost.basis]}</small></td>
            <td>{cost.unpricedAttempts}</td><td>{cost.unknownUsageAttempts}</td>
            <td>{amount(cost.upperBound, cost.currency, true)}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}
