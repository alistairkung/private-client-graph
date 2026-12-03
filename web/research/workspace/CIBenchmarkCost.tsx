import { useState } from "react";
import { percentMetric, researchText } from "../../src/shared/research/presentation";
import { costAxisTicks } from "../../src/shared/research/RunPerformanceChart";
import { RunPerformancePlot, type PlotPoint } from "../../src/shared/research/RunPerformancePlot";
import type { BenchmarkCostResult } from "../shared/contracts";
import { ReadState } from "../shared/presentation";
import { useRead } from "../shared/useRead";
import { getCIBenchmarkCost } from "./api";

export function CIBenchmarkCost() {
  const { data, error, retry } = useRead(getCIBenchmarkCost);
  if (!data?.length && !error) return null;
  return <section aria-labelledby="ci-benchmark-cost-heading" className="architecture-baseline-paired">
    <h2 id="ci-benchmark-cost-heading">CI Benchmark results</h2>
    {error ? <ReadState error={error} retry={retry} /> : <CICostResults results={data ?? []} />}
  </section>;
}

function CICostResults({ results }: { results: BenchmarkCostResult[] }) {
  const [selected, select] = useState<string | null>(null);
  const groups = new Map<string, { currency: string; rows: BenchmarkCostResult[] }>();
  for (const row of results) {
    const { currency, estimated_cost } = row.cost;
    if (currency === null || estimated_cost === null) continue;
    const key = `${row.provider}:${currency}`;
    const group = groups.get(key) ?? { currency, rows: [] };
    group.rows.push(row);
    groups.set(key, group);
  }
  const scopes = new Set(results.map(row => `${row.scope_sha256}:${row.scoring_sha256}`));
  return <>
    <p>Full pipeline cost estimates use recorded token usage and frozen rates. Substituted-provider values reflect fixture usage.</p>
    {scopes.size > 1 && <p className="scope-notice">Runs use different Benchmark scopes or scorers.</p>}
    {!groups.size && <p>No Runs have a complete cost estimate.</p>}
    {[...groups.entries()].sort(([left], [right]) => left.localeCompare(right)).map(([key, { currency, rows }]) =>
      <CICostPlot key={key} currency={currency} results={rows} selected={selected} select={select} />)}
    <div className="table-scroll" role="region" aria-label="CI Run scores and costs" tabIndex={0}>
      <table><thead><tr><th scope="col">Run</th><th scope="col">Provider</th><th scope="col">Qualified Graph F1</th>
        <th scope="col">Full pipeline cost</th><th scope="col">Input / cached / output tokens</th></tr></thead>
        <tbody>{results.map(row => <tr key={row.run_id}>
          <th scope="row">{row.design.name}<small> Run {row.run_id}</small></th>
          <td>{providerLabel(row.provider)}</td>
          <td>{percentMetric(row.qualified_f1)} · {row.graphs_published}/{row.qualified_conditions} graphs</td>
          <td>{row.cost.estimated_cost === null ? "Unavailable" : `${row.cost.currency} ${row.cost.estimated_cost}`}
            {row.cost.unpriced_attempts > 0 && ` · ${row.cost.unpriced_attempts} unpriced ${row.cost.unpriced_attempts === 1 ? "attempt" : "attempts"}`}</td>
          <td>{row.cost.tokens.input_tokens ?? "Unavailable"} / {row.cost.tokens.cached_tokens ?? "Unavailable"} / {row.cost.tokens.output_tokens ?? "Unavailable"}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </>;
}

function CICostPlot({ results, currency, selected, select }: {
  results: BenchmarkCostResult[];
  currency: string;
  selected: string | null;
  select: (id: string) => void;
}) {
  const { ticks, max } = costAxisTicks(Math.max(0.0001, ...results.map(row => row.cost.estimated_cost ?? 0)));
  const points: PlotPoint[] = results.map((row, index) => ({
    number: index + 1,
    x: (row.cost.estimated_cost ?? 0) / max,
    run: {
      id: row.run_id, designId: row.design.id, designName: row.design.name,
      designDescription: `Run ${row.run_id} · ${providerLabel(row.provider)}`,
      lifecycle: "complete", recorded: row.provider === "substituted", resolver: false,
      inputMode: null, model: null, f1: row.qualified_f1, metricLabel: "Qualified Graph F1",
      scoreState: "complete", coverage: { scored: row.graphs_published, planned: row.qualified_conditions },
      cost: { total: row.cost.estimated_cost, currency }, scopeIdentity: row.scope_sha256,
      eligibility: { f1_by_run: true, f1_vs_cost: true, f1_reasons: [], cost_reasons: [] },
    },
  }));
  return <RunPerformancePlot title="Qualified Graph F1 vs cost" description={providerLabel(results[0].provider)}
    axis={`Estimated full pipeline cost (${currency})`} points={points} ticks={ticks}
    selected={selected} select={select} showCost t={researchText} />;
}

function providerLabel(provider: BenchmarkCostResult["provider"]) {
  return provider === "substituted" ? "Substituted provider" : "Recorded provider usage";
}
