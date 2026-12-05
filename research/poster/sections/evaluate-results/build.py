"""Assemble the standalone Section II.B print module with values from M1/M2."""

from html import escape
import json
from pathlib import Path

from draw_results import EAF, HYBRID, design_rows, load_data, paired_u8
from quantitative_data import PROOF

HERE = Path(__file__).resolve().parent


def proof_callout(rows):
    designs = {row["design_id"]: row for _, row in rows}
    baseline, hybrid = (designs[key]["scores"][PROOF] for key in ("extractor-v1", HYBRID))
    if baseline["lower"] != baseline["upper"] or hybrid["lower"] != hybrid["upper"]:
        raise ValueError("The proof callout requires settled Proof Completion for both designs.")
    return f"""<aside class="proof-callout" aria-label="Proof Completion finding">
      <strong>{baseline["lower"]:.1%} → {hybrid["lower"]:.1%}</strong>
      <div><h3>Proof Completion</h3><p>Hackathon Baseline → full-context Hybrid Reconciliation</p></div>
    </aside>"""


def coverage_note(rows):
    missing_clocks = ", ".join(f"{i:02d}" for i, row in rows if row["reconstructed_seconds"] is None)
    exact_only, = (i for i, row in rows if EAF not in row["scores"])
    return (f"Comparable latency unavailable for IDs {missing_clocks}. ID {exact_only:02d} has exact-only Evidence. "
            "Graphs count published outputs across both qualified arms.")


def live_strip(data, content):
    standard, dense = paired_u8(data)
    source_count = standard["source_count"]
    recovered = standard["adjudicated_recovered"]
    reference = standard["adjudicated_reference"]
    citation_count = standard["reference_citations"]
    standard_citations = standard["exact_reference_citations"]
    dense_citations = dense["exact_reference_citations"]
    standard_time = standard["observed_wall_seconds"]
    dense_time = dense["observed_wall_seconds"]
    return f"""<section class="live" data-region="Live U8 application comparison">
    <header><h2>Live application validation</h2><p>Synthetic {source_count}-Source U8 Matter · Standard → Dense RAG</p></header>
    <div class="live-measures">
      <div><strong>{recovered}/{reference}</strong><p>Adjudicated relationships recovered by both</p></div>
      <div><strong>{standard_citations}/{citation_count} → {dense_citations}/{citation_count}</strong><p>Exact reference citation matches</p></div>
      <div><strong>{standard_time:.2f} → {dense_time:.2f} s</strong><p>Observed time to private result</p></div>
    </div>
    <p class="live-note">{escape(content["live_note"])}</p>
  </section>"""


def build(content, data):
    width, height = content["page_mm"]
    rows = design_rows(data)
    findings = "".join(f"<p><strong>{escape(label)}.</strong> {escape(text)}</p>" for label, text in content["findings"])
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
      <figure><img src="figures/architecture-quality.svg" alt="Evidence-Adjusted F1 appears first with solid bars. Graph F1 follows with translucent bars. The chart includes graph delivery and all 14 designs, grouped by pattern family. The numbered rows are also the scatter plot key."></figure>
      {proof_callout(rows)}
      <div class="findings">{findings}</div>
    </section>
    <section class="tradeoffs" data-region="Architecture cost and latency">
      <h2>{escape(content["tradeoffs_heading"])}</h2>
      <figure><img src="figures/evidence-f1-vs-cost.svg" alt="Evidence-Adjusted F1 versus reference provider cost per arm. Numbered labels match the architecture quality chart. Bounded costs and incomplete usage are shown with caps and right arrows."></figure>
      <figure><img src="figures/evidence-f1-vs-latency.svg" alt="Evidence-Adjusted F1 versus reconstructed operational latency per arm for the designs with both measurements. The same quality axis and identifiers are used as in the cost chart."></figure>
      <div class="coverage">
        <p>{escape(content["tradeoff_notes"])}</p>
        <p>{escape(coverage_note(rows))}</p>
      </div>
    </section>
  </div>
  {live_strip(data, content)}
</main>
</body>
</html>
"""


if __name__ == "__main__":
    content = json.loads((HERE / "content.json").read_text(encoding="utf-8"))
    (HERE / "section.html").write_text(build(content, load_data()), encoding="utf-8")
