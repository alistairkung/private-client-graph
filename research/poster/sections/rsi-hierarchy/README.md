# Section III · RSI-led composition

**For standalone composition review.** [Editable HTML](section.html) · [Restored architecture SVG](rsi-architecture.svg) · [Previous allocation study](../automation-allocation/README.md)

The 793 × 192 mm proof puts a 506 mm architecture column beside a 271 mm outcome column, with a 16 mm gutter. This gives the architecture nearly two thirds of the content width. The three original regions retain vertically ordered research roles, the isolated development handoff, separate incumbent and candidate execution, and canonical scoring outside their containers. The owner-configured mandate and the empirical feedback arrow bookend the architecture. The Goal Setting and Monitoring annotation covers the owner-defined objective and trusted progress checks. Planning covers the Coordinator’s precommitment of the intervention and comparison. The approximately 62 mm conclusion gives the integrated future-state diagram the full width of the dark panel beneath its heading.

| Region | Physical dimensions |
| --- | ---: |
| Act heading | 793 × 23 mm |
| RSI architecture and outcomes | 793 × 101 mm |
| Architecture artwork | 506 × 100.4 mm |
| Outcomes column | 271 × 101 mm |
| Proposed integration | 793 × 62 mm, rounded |
| Inter-region gaps | 2 × 3 mm |

Public Sans is shared with the poster. The Act title, RSI heading and outcomes heading print at 54, 34 and 29 pt respectively. Outcome counts are 55 pt, the paired changes 32 pt and outcome notes 17–20 pt. The architecture text is approximately 17–22 pt at its placed width. The future heading is 28 pt, and its artwork is 751 mm wide.

## Proposed cumulative A0 budget

The existing usable interval is **1,165 mm** on the 841 × 1189 mm sheet. This option adds **64 mm** to Section III. The other allocations are proposals for later composition work. The proof changes Section III alone.

| Region | Prior allocation | Proposed allocation | Source of space |
| --- | ---: | ---: | --- |
| Masthead and headline findings | 159 mm | 139 mm | Merge repeated framing and tighten masthead spacing |
| I · Build | 305 mm | 280 mm | Tighten vertical gaps and redundant screenshot framing around the existing product showcase |
| II.A · Evaluation methodology | 239 mm | 228 mm | Reduce repeated figure captions and tighten inter-band gaps |
| II.B · Experimental results | 260 mm | 260 mm | Retain the 185 mm chart band, quantitative callouts and live application note |
| II.C · Towards autonomous benchmark construction | 45 mm | 37 mm | Shorten the intro and rebalance the loop and qualification inset |
| III · Automate | 128 mm | 192 mm | Give RSI and the future vision dedicated regions |
| Assembly spacing and footer | 29 mm | 29 mm | Retain the current allowance |
| **Usable height** | **1,165 mm** | **1,165 mm** | |

The allocated savings require print-fit checks during assembly. Keep product captures, the approved II.A scientific content, the II.B chart sizes and II.C qualification counts legible. [Section II.B chart allocation](../evaluate-results/README.md#physical-allocation)

## Scientific verification

The outcome figures were checked against the retained Round 2 verified replay and the recovered Round 4 verified replay and its two sealed comparison arms. The provider-free [projection script](../automate/derive_outcomes.py) reproduced the [public outcomes file](../automate/outcomes.json) byte for byte. Both trials use the same 34-Condition development roster. Round 2 asked the extractor to emit distinct supporting Evidence and resolve unambiguous local trust references. It was disconfirmed at −5.09 percentage points. Round 4 tested a valid empty-result fallback when the extractor could not produce a valid relationship candidate. It was inconclusive at −2.04 percentage points under its precommitted mixed-delivery rule, and failed promotion guardrails. The Hackathon Baseline remained incumbent with zero promotions. Independent final Evaluation remains pending. The subsequent unattended campaign directory contained planning and custody records at review time. [Full round-by-round notes, including blocked proposals and Graph F1](../automate/README.md#recursive-self-improvement)

## Reproduce

From the repository root with Python, Chrome/Playwright and Poppler:

```sh
PYTHONPATH=research/poster/diagrams/methodology python3 research/poster/sections/rsi-hierarchy/build.py
node research/poster/sections/rsi-hierarchy/render.cjs
```

The render exports a standalone vector PDF and 180 dpi PNG. The results come from the verified public projection and the future-state artwork reuses the existing editable SVG.
