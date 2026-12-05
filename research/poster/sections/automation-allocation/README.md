# Proposed Section II and III allocation

**For composition review.** [Section II.C editable proof](section-ii-c.html) · [Section III editable proof](section-iii.html) · [Three-region RSI vector](rsi-three-regions.svg)

The Section II sequence is methodology, architectural results, then **Towards autonomous benchmark construction**. The new 45 mm closing subsection connects Section II.A's coverage-expansion loop with implemented goal-driven Case authoring and independent qualification. Its nine development cohorts provide preliminary funnel observations. Successful autonomous completion of a live study objective remains unverified.

Section III gives RSI the full-width architecture lane. The owner-configured mandate governs the trusted Improver Harness, isolated Development Docker and Evaluation Harness. Canonical Evaluation sits outside the two execution containers. The results retain the fixed 34-Condition development roster, differentiate blocked proposals from evaluated interventions and show the separate changes in Graph F1 and Evidence-Adjusted F1. The Hackathon Baseline remained incumbent after both paired trials. R4's mixed delivery yielded an inconclusive hypothesis verdict and its guardrails blocked promotion. The concluding band frames the integrated operation as future work with independent human approval. [Retained outcome verification and scientific qualifications](../automate/README.md#scientific-verification)

## Physical budget

The 841 × 1189 mm A0 sheet retains the established 793 mm usable width and 1,165 mm vertical interval. This option transfers 45 mm from the previous 173 mm Act III reservation to Section II.C. It uses the current II.A and II.B proofs as the composition context.

| Region | Prior height | Revised height |
| --- | ---: | ---: |
| Masthead and headline findings | 159 mm | 159 mm |
| I · Build | 305 mm | 305 mm |
| II.A · Evaluation methodology | 239 mm | 239 mm |
| II.B · Architecture evolution and experimental results | 260 mm | 260 mm |
| II.C · Towards autonomous benchmark construction | — | 45 mm |
| III · Automate, including the future vision | 173 mm | 128 mm |
| Assembly spacing and footer | 29 mm | 29 mm |
| **Usable height** | **1,165 mm** | **1,165 mm** |

Section II totals **544 mm** in this option. The principal II.B quantitative chart band remains **185 mm**, including the **427 mm** quality column and the **350 mm** cost and latency column. [Existing II.B chart and section allocations](../evaluate-results/README.md#physical-allocation)

Section III uses **21 mm** for the heading, **45 mm** for the architecture, **25 mm** for the results and **31 mm** for the conclusion. Three 2 mm gaps bring it to 128 mm. The RSI image uses the full 793 mm width, up from 466 mm in the previous proof. Public Sans is shared via the existing poster tokens. The Section II.C heading is 28 pt, the Section III title is 48 pt, and the RSI heading is 30 pt. Context is 16–20 pt and the results table is 15–15.5 pt.

## Reproduce

Run from the repository root with Python, Playwright/Chrome and Poppler. The build reads the existing authoring and RSI numeric projection. The authoring loop, qualification funnel and proposed integrated figure reuse the existing vectors.

```sh
PYTHONPATH=research/poster/diagrams/methodology python3 research/poster/sections/automation-allocation/build.py
node research/poster/sections/automation-allocation/render.cjs
```

The renderer checks the vector and the two print layouts for clipping. It exports two independent one-page PDFs and 180 dpi PNGs. The 173 mm Act III draft is [available for side-by-side review](../automate/README.md).
