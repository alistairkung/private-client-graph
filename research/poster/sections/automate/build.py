"""Assemble the standalone Section III print module."""

from html import escape
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ASSETS = "../../diagrams/methodology/editorial-automation"


def figure(file, alt):
    return f'<figure><img src="{ASSETS}/{file}.svg" alt="{escape(alt, quote=True)}"></figure>'


def build(content, data):
    copy = {key: escape(value) for key, value in content.items() if isinstance(value, str)}
    first, second = [escape(line) for line in content["future_heading"]]
    width, height = content["page_mm"]
    cohorts = data["authoring"]["cohorts"]
    rsi = data["rsi"]
    conditions = rsi["conditions"]
    baseline = f'{rsi["incumbent_evidence_adjusted_f1"]:.1%}'
    promotions = rsi["promotions"]
    commissioned, frozen, reviewed, admitted = data["authoring"]["milestones"]
    funnel_alt = (f"{commissioned} Cases commissioned, {frozen} reached frozen Sources, "
                  f"{reviewed} reached review, and {admitted} were admitted.")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>III — Automate | Private Client Graph</title>
<link rel="stylesheet" href="../../design-exploration/tokens.css">
<link rel="stylesheet" href="layout.css">
<style>
@page {{ size: {width}mm {height}mm; margin: 0; }}
:root {{ --sheet-width: {width}mm; --sheet-height: {height}mm; }}
</style>
</head>
<body>
<main class="sheet">
  <header class="act" data-region="Act heading">
    <h1><span>{copy["act"]}</span> {copy["title"]}</h1><p>{copy["subtitle"]}</p>
  </header>
  <p class="motivation" data-region="Research motivation">{copy["motivation"]}</p>
  <div class="systems">
    <section class="system" aria-labelledby="authoring-heading" data-region="Benchmark Authoring">
      <h2 id="authoring-heading">{copy["authoring_heading"]}</h2>
      {figure("autonomous-benchmark-authoring",
              "The Authoring Coordinator monitors gaps and commissions Multi-agent Case generation. "
              "Independent qualification precedes portfolio admission and feeds back to the Coordinator.")}
      <div class="outcomes">
        <header><h3>Benchmark v5 qualification</h3><p class="scope">{cohorts} live development cohorts</p></header>
        {figure("qualification-funnel", funnel_alt)}
        <p class="limit">{copy["authoring_limit"]}</p>
      </div>
    </section>
    <section class="system" aria-labelledby="rsi-heading" data-region="Recursive Self-Improvement">
      <h2 id="rsi-heading">{copy["rsi_heading"]}</h2>
      {figure("recursive-self-improvement",
              "An owner mandate governs the Improver Harness and the Eval Harness. The Research Analyst, "
              "Intervention Designer and Coordinator specify an intervention. OpenCode works in Development Docker. "
              "Incumbent and candidate run separately and Canonical Evaluation returns empirical feedback.")}
      <div class="outcomes">
        <header><h3>Paired trials · {promotions} promotions</h3><p class="scope">Fixed {conditions}-Condition development roster · Baseline {baseline} Evidence-Adjusted F1</p></header>
        {figure("rsi-trajectory",
                "R1 and R3 were blocked. The R2 coding recovery was disconfirmed at −5.09 points. "
                "The recovered R4 fallback was inconclusive at −2.04 points after failing promotion guardrails.")}
        <p class="limit">{copy["rsi_limit"]}</p>
      </div>
    </section>
  </div>
  <section class="future" aria-labelledby="future-heading" data-region="Proposed integration">
    <div>
      <p class="status">{copy["future_status"]}</p>
      <h2 id="future-heading">{first}<br>{second}</h2>
      <p>{copy["future_summary"]}</p>
    </div>
    {figure("integrated-future-state",
            "Protected Canonical Evaluation receives new Cases from authoring and candidate architectures from RSI. "
            "It returns coverage gaps and experimental feedback. Independent human approval is required for PCG improvements.")}
  </section>
</main>
</body>
</html>
"""


if __name__ == "__main__":
    content = json.loads((HERE / "content.json").read_text(encoding="utf-8"))
    outcomes = json.loads((HERE / "outcomes.json").read_text(encoding="utf-8"))
    (HERE / "section.html").write_text(build(content, outcomes), encoding="utf-8")
