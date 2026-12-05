# Section II.B · Experimental results

**Draft awaiting approval.** [Editable layout](section.html) · [Current A0 proof](../../assembly/final/print/pcg-a0.pdf) · [Earlier standalone preview](previews/section-ii-b-experimental-results.png)

The charts use one [selected paired observation](../../quantitative/data/v4-selected-observations.json) per Agent Design. The completed targeted replications replace the historical Hybrid Reconciliation, BM25 Hybrid and Hybrid + Evidence Completeness observations in the principal charts. Their quality, cost, runtime and availability travel together. Pruning retains its historical known cost subtotal and reports the stopped replication. The supplementary table preserves both series.

## Physical allocation

The standalone proof measures **793 × 260 mm**. The 427:350 mm column split is approximately 55:45. The quality figure leads with solid Evidence-Adjusted F1 bars, followed by translucent Graph F1 bars. Its numbered rows are the key for both trade-off figures, which share the same quality axis and palette. The bottom strip leads with benchmark-wide documentary gains. The observed live U8 comparison appears in a smaller application note below the quality findings.

| Region | Physical size |
| --- | ---: |
| Results heading | 793 × 23 mm |
| Chart band | 793 × 185 mm |
| Architecture quality artwork | 427 × 114 mm |
| Cost and latency artwork | 350 × 68 mm each |
| Gutter between columns | 16 mm wide |
| Benchmark v4 documentary quality strip | 793 × 44 mm |
| Gaps between bands | 2 × 4 mm |

### Cumulative A0 budget

The existing grid provides **1165 mm** between its 18 mm top edge and 1183 mm footer edge. A 290 mm module would exceed the 244 mm results reservation by 46 mm. The 260 mm proof uses 16 mm of the previous assembly allowance and preserves the full Act III reservation. The remaining 29 mm covers the footer and gaps between modules. [A0 grid](../../design-exploration/layouts.json) · [Previous allocation](../evaluate-methodology/README.md#cumulative-a0-space-budget)

| Region | Reserved height |
| --- | ---: |
| Masthead and headline findings | 159 mm |
| Section I | 305 mm |
| Section II.A | 239 mm |
| Section II.B | 260 mm |
| Section III and future vision | 173 mm |
| Between-section spacing and footer | 29 mm |
| **Total inside the top and bottom margins** | **1165 mm** |

### Print typography

| Role | Print size |
| --- | ---: |
| Results title / framing | 45 / 23 pt |
| Subsection headings | 25 pt |
| Findings / measurement notes | 17 / 16 pt |
| Quality column headings / design labels | 19 / 16.5 pt |
| Bar values / graph counts / family key | 15 / 15.5 / 14.1 pt |
| Scatter axis labels / ticks / identifiers | 16 / 15 / 13.7–15 pt |
| Benchmark gains / metric names / scores | 36 / 18 / 16.5 pt |
| Supplementary U8 heading and note | 18 / 15.5 pt |

## Scientific verification

- **Matched Benchmark v4 quality.** All 14 designs appear once with their selected graph delivery. Each plotted score gives the two benchmark runs equal weight after scoring their respective 34 qualified Conditions. Published graphs pool deliveries across 68 qualified inputs. Graph scoring retains missing or failed deliveries. Evidence-Adjusted F1 is unavailable for Reflector + Recovery because its Evidence comparison is exact-only. The original per-Condition outcomes and comparison scopes remain recorded. [Supplementary architecture results](../../quantitative/architecture/results.md) · [M1/M2 Condition ledger](../../data/v4_conditions.csv)
- **Historical documentary quality headline.** The strip uses the original matched Hackathon Baseline and full-context Hybrid Reconciliation comparison on 34 qualified Conditions per run. It shows gains of 3.62 points in Evidence-Adjusted F1, 21.83 in Proof Completion, and 30.19–30.53 in Multi-Source Coverage. The last range is bounded by unresolved semantic credit. Graph F1 moved from 87.15% to 86.26%. [Supplementary architecture results](../../quantitative/architecture/results.md)
- **Reflection.** The Exact-Edge Reflector improved graph and Evidence-Adjusted F1 versus its Parallel Discovery parent while decreasing Proof Completion. Hybrid Pruning removed qualified true positives. Evidence Completeness delivered small or bounded gains. The supplementary Reflection comparisons retain their own parent and Evidence basis. [Paired Reflection results](../../quantitative/reflection/matched_results.md) · [Hybrid child experiments](../../../../docs/agent_architectures/hybrid-child-experiments.md)
- **Cost, latency and uncertainty.** Cost is the whole architecture’s cache-aware provider estimate at the frozen reference tariff, including inherited graph stages. The horizontal capped ranges preserve bounded usage estimates. An open arrow begins at a known subtotal with no verified upper bound. The scatter places uncertainty across each observed range and identifies bounded cost at its midpoint for annotation only. Vertical caps and the quality bars preserve unresolved semantic score bounds. Benchmark v4 latency is reconstructed per 35-Condition arm, including the U8 operational slot, and unavailable when common clocks are missing. Reconciliation-only savings are kept in their separate stage comparison. [Data coverage and measurement scope](../../quantitative/COVERAGE.md#provider-cost-and-reconstructed-operational-duration) · [Reconciliation comparison](../../quantitative/retrieval/comparison.md)
- **Retrieval progression.** BM25, Dense RAG and lexical–dense RRF all failed the original Q8 checks. BM25 had a newly unavailable A2 in arm B. Dense had a newly unavailable B0 and missed the arm B Multi-Source floor. RRF had newly unavailable AG001 in arm A and B0 in arm B. Dense is the leading deployment candidate on the retained trade-offs. Full-context Hybrid remains the benchmark quality incumbent. [Canonical retrieval closeout](../../../../docs/agent_architectures/retrieval-benchmark-v4-closeout.md#progression-and-settlement)
- **Live U8.** The application note uses the settled revised-prompt pair on the same synthetic 65-Source Matter. Both designs recovered six adjudicated relationships. Exact matches went from 6/87 to 15/87 and observed time to private result went from 2.25 to 22.56 seconds. The first Dense comparison stopped in Discovery. Formal Proof Completion, substantive citation usefulness and review effort are unmeasured for the live pair. [Settled paired results](../../quantitative/live-u8/paired_comparison.md) · [Deployment qualification](../../../../docs/workflows/live-dense-rag-integration.md)

## Reproduce

The three transparent vector charts share the selected-observation dataset, which is verified against the historical and replication projections. The historical benchmark strip and live U8 application note use their original observations. Rebuilding uses retained results and makes no provider calls.

Section II.B’s architecture, Reflection, retrieval and settled U8 inputs reproduced exactly against the canonical projection. Full-pack regeneration stopped at the separate RSI follow-on review gate because it found a newer retained RSI outcome.

```sh
uv run python research/poster/selected_observations.py
uv run --locked --with matplotlib==3.10.8 --with brotli python research/poster/draw_results.py
PYTHONPATH=research/poster uv run --locked --with matplotlib==3.10.8 --with brotli python research/poster/sections/evaluate-results/build.py
node research/poster/sections/evaluate-results/render.cjs
```

[Quality SVG](figures/architecture-quality.svg) · [Provider cost SVG](figures/evidence-f1-vs-cost.svg) · [Operational latency SVG](figures/evidence-f1-vs-latency.svg) · [Canonical chart input](../../quantitative/data/quantitative.json)
