import type { PerformanceTableRun } from "./PerformanceRunTable";

export type IncompleteCost = {
  knownSubtotal: number | null;
  currency: string | null;
  unpricedAttempts: number;
  unknownUsageAttempts: number;
  upperBound: number | null;
  basis: "frozen_rates" | "reference_rate";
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
        <caption>Incomplete pipeline cost estimates</caption>
        <thead><tr>
          <th scope="col">Run</th><th scope="col">Known subtotal</th>
          <th scope="col">Unpriced attempts</th><th scope="col">Unknown provider usage</th>
          <th scope="col">Conservative upper bound</th>
        </tr></thead>
        <tbody>{estimates.map(({ id, name, cost }) => (
          <tr key={id}>
            <th scope="row">{name}</th>
            <td>{amount(cost.knownSubtotal, cost.currency)}<small> · {cost.basis === "reference_rate" ? "Reference rates" : "Frozen rates"}</small></td>
            <td>{cost.unpricedAttempts}</td><td>{cost.unknownUsageAttempts}</td>
            <td>{amount(cost.upperBound, cost.currency, true)}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}
