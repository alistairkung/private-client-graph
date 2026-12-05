"""Assemble the selected Section II.B comparison and historical headline."""

from decimal import Decimal
from html import escape
import json
from pathlib import Path

from draw_results import EAF, HYBRID, design_rows, load_data, paired_u8, poster_design_rows
from quantitative_data import GRAPH, MULTI, PROOF
from selected_observations import load_selected

HERE = Path(__file__).resolve().parent


def score_bounds(design, metric):
    score = design["scores"][metric]
    return Decimal(str(score["lower"])), Decimal(str(score["upper"]))


def score_label(bounds):
    lower, upper = bounds
    return f"{lower:.2%}" if lower == upper else f"{lower * 100:.2f}–{upper * 100:.2f}%"


def benchmark_strip(rows, data, *, print_headline=False):
    designs = {row["design_id"]: row for _, row in rows}
    baseline, hybrid = (designs[key] for key in ("extractor-v1", HYBRID))
    arms = {arm["run_id"]: arm for arm in data["architecture"]["arms"]}
    baseline_scope, hybrid_scope = (
        {arms[key]["arm"]: arms[key]["qualified_graph"]["inputs"] for key in design["arms"]}
        for design in (baseline, hybrid)
    )
    if baseline_scope != hybrid_scope or set(baseline_scope) != {"A", "B"} or len(set(baseline_scope.values())) != 1:
        raise ValueError("The headline comparison requires matched qualified arms.")
    conditions = baseline_scope["A"]

    metrics = []
    for metric, title in ((EAF, "Evidence-Adjusted F1"), (PROOF, "Proof Completion"), (MULTI, "Multi-Source Coverage")):
        before, after = (score_bounds(design, metric) for design in (baseline, hybrid))
        lower, upper = (after[0] - before[1]) * 100, (after[1] - before[0]) * 100
        if print_headline:
            gain = f"{lower:+.1f}" if lower == upper else f"{lower:+.1f}–{upper:.1f}"
        else:
            gain = f"{lower:+.2f}" if lower == upper else f"{lower:+.2f} to {upper:+.2f}"
        metrics.append(f"""<div><strong>{gain} pp</strong>
        <div class="benchmark-detail"><h3>{title}</h3><p>{score_label(before)} → {score_label(after)}</p></div>
      </div>""")

    graph_before, graph_after = (score_label(score_bounds(design, GRAPH)) for design in (baseline, hybrid))
    scope = (
        f"Two matched benchmark runs · {conditions} qualified Conditions per run"
        if print_headline else f"Matched benchmark runs A and B · {conditions} qualified Conditions per run"
    )
    return f"""<section class="benchmark" data-region="Benchmark v4 documentary gains">
    <header><h2>Documentary quality across Benchmark v4</h2>
      <p>Historical comparison · Hackathon Baseline → full-context Hybrid Reconciliation · {scope}</p></header>
    <div class="benchmark-measures">{"".join(metrics)}</div>
    <p class="benchmark-note">Documentary quality improved while Graph F1 stayed broadly comparable ({graph_before} → {graph_after}).
      The Multi-Source range reflects unresolved semantic credit. Deltas use unrounded scores.</p>
  </section>"""


def coverage_note(rows):
    pruning, = (i for i, row in rows if row["design_id"] == "hybrid-pruning")
    exact_only, = (i for i, row in rows if EAF not in row["scores"])
    return (f"{pruning:02d} has a historical cost subtotal with no verified upper bound or comparable runtime. "
            f"{exact_only:02d} has exact-only Evidence. Caps show semantic bounds.")


def pruning_note(canary):
    failed = canary["conditions"] - canary["published"]
    removed = canary["confirmed_true_positives_removed"]
    return f"Pruning paused after {failed} canary graph failures and {removed} true relationship removal."


def live_note(data, content):
    standard, dense = paired_u8(data)
    source_count = standard["source_count"]
    recovered = standard["adjudicated_recovered"]
    reference = standard["adjudicated_reference"]
    citation_count = standard["reference_citations"]
    standard_citations = standard["exact_reference_citations"]
    dense_citations = dense["exact_reference_citations"]
    standard_time = standard["observed_wall_seconds"]
    dense_time = dense["observed_wall_seconds"]
    qualification = content.get("live_note")
    qualification_markup = f"\n      <p>{escape(qualification)}</p>" if qualification else ""
    return f"""<aside class="live-note" aria-labelledby="live-title">
      <h3 id="live-title">Live U8 · synthetic {source_count}-Source Matter</h3>
      <p>Both recovered {recovered}/{reference} relationships. Standard → Dense RAG matched
        {standard_citations}/{citation_count} → {dense_citations}/{citation_count} exact citations.
        Observed time to private result was {standard_time:.2f} → {dense_time:.2f} s.</p>{qualification_markup}
    </aside>"""


def build(content, data):
    width, height = content["page_mm"]
    selection = load_selected()
    rows = poster_design_rows(selection)
    canary = pruning_note(selection["pruning_canary"])
    findings = dict(content["findings"])
    findings["Reflection"] = f"{canary} {findings['Reflection']}"
    findings_html = "".join(f"<p><strong>{escape(label)}.</strong> {escape(text)}</p>"
                            for label, text in findings.items())
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>II.B — Experimental results | Private Client Graph</title>
<link rel="stylesheet" href="../../design-exploration/tokens.css">
<link rel="stylesheet" href="layout.css">
<style>
@page {{ size: {width}mm {height}mm; margin: 0; }}
:root {{ --sheet-width: {width}mm; --sheet-height: {height}mm; }}
</style>
</head>
<body>
<main class="sheet">
  <header class="heading" data-region="Results heading">
    <h1>{escape(content["title"])}</h1><p>{escape(content["subtitle"])}</p>
  </header>
  <div class="charts">
    <section class="quality" data-region="Architecture quality and findings">
      <h2>{escape(content["quality_heading"])}</h2>
      <figure><img src="figures/architecture-quality.svg" alt="Selected Evidence-Adjusted F1, Graph F1 and publication counts for 14 Agent Designs, one paired observation per design."></figure>
      <div class="findings">{findings_html}</div>
      {live_note(data, content)}
    </section>
    <section class="tradeoffs" data-region="Architecture cost and latency">
      <h2>{escape(content["tradeoffs_heading"])}</h2>
      <figure><img src="figures/evidence-f1-vs-cost.svg" alt="Selected Evidence-Adjusted F1 versus reference provider cost per benchmark run. The arrow for 08 represents a known historical subtotal."></figure>
      <figure><img src="figures/evidence-f1-vs-latency.svg" alt="Selected Evidence-Adjusted F1 versus reconstructed runtime per benchmark run for each design with both measurements."></figure>
      <div class="coverage">
        <p>Completed targeted replications replace historical observations with incomplete measurements.</p>
        <p>{escape(content["tradeoff_notes"])}</p>
        <p>{escape(coverage_note(rows))}</p>
      </div>
    </section>
  </div>
  {benchmark_strip(design_rows(data), data)}
</main>
</body>
</html>
"""


if __name__ == "__main__":
    content = json.loads((HERE / "content.json").read_text(encoding="utf-8"))
    (HERE / "section.html").write_text(build(content, load_data()), encoding="utf-8")
