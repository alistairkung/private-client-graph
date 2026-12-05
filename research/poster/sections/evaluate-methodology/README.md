# Section II.A · Evaluation methodology

**Composition-approved and frozen at `fa3ecb34`.** [Editable layout](section.html) · [180 dpi preview](previews/section-ii-a-evaluation-methodology.png) · [Print PDF](previews/section-ii-a-evaluation-methodology.pdf) · [Final assembly notes](../../REVIEW.md#section-iia-final-assembly-notes)

## Physical allocation

The standalone proof measures **793 × 239 mm** within the Flow-led A0 grid’s 24 mm side margins. The human-led loop leads, followed by v5 qualification on the left and the v4 B1 proof and equation on the right. The v4 population closes the section with five counts and one shared footer. The previous A0 reservations still fit.

| Region | Print size |
| --- | ---: |
| Shared Act II heading | 793 × 23 mm |
| Human-led evaluation loop | 793 × 45 mm |
| V5 qualification and agent key | 332 × 130 mm |
| Documentary proof and equation | 444 × 130 mm |
| Gutter between features | 17 mm wide |
| V4 population strip | 793 × 29 mm |
| Vertical gaps | 3 × 4 mm, plus 2 mm inside the feature band |

### Cumulative A0 space budget

The existing Flow-led grid starts at 18 mm and ends at 1183 mm, leaving **1165 mm** between those edges. Section I and II.A together occupy **544 mm** including their internal spacing. The following reservations are for later assembly. [A0 working grid](../../design-exploration/layouts.json) · [Section I dimensions](../build/README.md)

| Region | Height reserved |
| --- | ---: |
| Masthead and headline findings | 159 mm |
| Section I · Build | 305 mm |
| Section II.A · Evaluation methodology | 239 mm |
| Section II.B · Results, including live U8 | 244 mm |
| Section III · Autonomous systems and future vision | 173 mm |
| Between-section spacing and footer | 45 mm |
| **Total inside the existing top and bottom margins** | **1165 mm** |

II.A takes 20.5% of the usable height. After the masthead, Section I and II.A, 462 mm remain for the results, autonomous systems, conclusion and assembly spacing. Reserve the full 244 mm for II.B until the chart and U8 proofs can be assessed at print size.

### Print typography

| Role | Actual print size |
| --- | ---: |
| Act heading / numeral / subtitle | 54 / 46 / 24 pt |
| Subsection headings / population heading | 24 / 22 pt |
| Context | 19.5 pt |
| Captions | 16 pt |
| Main SVG labels / compact tags | 18–23 / 16–19 pt |
| Evidence-Adjusted F1 title / fraction / weight | 30 / 24–26 / 27 pt |
| Population values / labels | 34 / 19 pt |

## Scientific verification

- **B1 proof.** The frozen key requires both the relayed statement and the attendance extract for `Kellan Hugh Sorrel — parent_of → Leonie Tess Rindle`. The excerpts preserve the two matching DP-7316 lines and the name and parentage wording. They are selections from the longer approved quotations. The three attachment states are explanatory illustrations. [Approved quotations and commitments](../../diagrams/methodology/reference.json) · [Research catalogue](../../../../benchmark_v3/RESEARCH-CATALOGUE.md#b--attribution-of-a-relayed-family-statement)
- **Evidence-Adjusted F1.** The verified v4 formula is `2TP / (2TP + FP + FN + αU)`, with `α = 71/113`. Counts are pooled over the 34 qualified Conditions. `U` counts recovered formal targets without one complete approved route. Zero credited members and a partially recovered route each contribute one to `U`. Unrecovered relationships contribute false negatives through graph scoring. The weight is the fixed v4 annotation-coverage convention. [Metric implementation](../../../../private_client_graph/research/semantic_evidence/reporting.py) · [Evaluation methodology](../../../../docs/evaluation-methodology.md#evidence-adjusted-f1)
- **Evidence matching.** Proof members are Source–quotation pairs attributed to the recovered edge. Exact matches retain credit. Eligible same-Source attachments can receive binary member credit through the bounded semantic judge. Evidence Support counts targets with any credit, Proof Completion counts targets with a complete route, and Multi-Source coverage averages the best approved route’s credited fraction across the Multi-Source targets. Unresolved eligible semantic judgments can produce conservative score bounds. [Matching rules and limits](../../../../docs/evaluation-methodology.md#how-the-evidence-matcher-works)
- **Population and control.** The v4 qualified development cohort contains 19 histories, 34 Conditions, 113 expected relationship instances, 71 formal targets and 30 Multi-Source targets. Arms A and B reuse the same ordered roster. For retained-stage interventions, a comparison can reuse the arm’s frozen upstream output. U8 is a separate 65-Source challenge with six consensus relationships and zero formal proof targets. Its graph and citation-overlap diagnostics are reported separately. [Frozen population and execution](../../diagrams/methodology/README.md#verified-population) · [Reproduction and custody verifier](../../diagrams/methodology/verify_reference.py)
- **Qualification and iteration.** The v3 method inherited by v4 used two blind readings, documentary reconciliation and an audited admission. The later v5 development profile depicted here uses five blind seats and at least three affirmative votes per proposition before independent Evidence adjudication. Deterministic checks enforce admission. The qualified v4 Cases are development-driven with independent reference review. Held-out generalisation requires a separate population. The loop shows researchers selecting interventions and building tests for later benchmark versions. [Historical and v5 role boundaries](../../diagrams/methodology/README.md#reviewer-counts-and-voting) · [V5 qualification](../../../../private_client_graph/research/benchmark_v5/qualification.py)

## Reproduce

From the repository root, regenerate the editable SVGs and the standalone section. The renderer uses the web workspace’s Playwright install, desktop Chrome and Poppler. It checks text and assets against their print bounds and exports a one-page PDF and a 5621 × 1693 px PNG. The original methodology wireframes remain available independently.

```sh
python3 research/poster/diagrams/methodology/draw_editorial.py
python3 research/poster/sections/evaluate-methodology/build.py
node research/poster/sections/evaluate-methodology/render.cjs
```

[Proof SVG](../../diagrams/methodology/editorial/multi-source-proof.svg) · [Case Generation SVG](../../diagrams/methodology/editorial/multi-agent-case-generation.svg) · [Agent key SVG](../../diagrams/methodology/editorial/multi-agent-case-generation-key.svg) · [Population SVG](../../diagrams/methodology/editorial/benchmark-population.svg) · [Human-led loop SVG](../../diagrams/methodology/editorial/methodology-loop.svg)
