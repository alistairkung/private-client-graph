# PCG A0 poster design exploration

**Current mockup.** The Flow-led refinement keeps Forest & Chalk, Public Sans and the three-act progression. It gives the Architecture figure a full-width opening band and reserves the largest continuous block for the experimental results. The two autonomous systems follow a short description of the bottlenecks in human-led development. A dark closing band presents the proposed future state.

| Version | Complete previews | Editable layout |
| --- | --- | --- |
| **Editorial Flow-led** | [150 dpi PNG](previews/flow-led.png) · [A0 print proof](previews/flow-led.pdf) | [Flow-led HTML](flow-led.html) |
| Earlier results-led exploration | Render on demand | [Results-led HTML](research-led.html) |

## Reading order

A 107 pt title and 64 pt headline numerals lead into three 54 pt act headings with 46 pt numerals. In **Build**, the architecture leads at approximately 510 mm wide, with the adviser’s workflow described alongside it. In **Evaluate & Improve**, the compact method and proof insets introduce the dominant results block. Architecture-family quality occupies the larger left panel and the two Evidence-Adjusted F1 trade-off plots share the right column. The live U8 table sits under the quality comparison. **Automate** opens with the two bottlenecks and places Benchmark Authoring next to the larger RSI heading before the future-state close.

The copy and byline are provisional. The numerical findings were selected from the retained research. Benchmark v4 quality, the Benchmark v5 qualification procedure, the live U8 comparison and the fixed-roster RSI outcome retain separate labels. Costs are estimates at reference tariffs, and latency uses reconstructed operational duration in the scatter plot. U8 reports observed time to private result. [Canonical poster data and claim scope](../quantitative/COVERAGE.md) · [Quantitative captions](../quantitative/CAPTIONS.md) · [Benchmark v4 protocol and proof](../diagrams/methodology/README.md)

## Proposed physical dimensions

The page is **841 × 1189 mm** in portrait orientation, with **24 mm** side margins and **18 mm** above the masthead. The table gives allocated width × height. The [millimetre grid](layouts.json) also records offsets from the trimmed top-left corner and figure height caps.

| Section | Width × height (mm) |
| --- | ---: |
| Masthead | 793 × 90 |
| Headline findings | 793 × 62 |
| I · Build | 793 × 23 |
| Application architecture and context | 793 × 156 |
| II · Evaluate & Improve | 793 × 23 |
| Manual evaluation loop | 321 × 107 |
| Multi-Source proof | 245 × 107 |
| Case qualification and agent key | 191 × 107 |
| Experimental results heading | 793 × 21 |
| Architecture-family quality | 430 × 229 |
| Evidence-Adjusted F1 vs cost | 343 × 158 |
| Evidence-Adjusted F1 vs latency | 343 × 154 |
| Live U8 comparison | 430 × 82 |
| III · Automate | 793 × 23 |
| Research bottlenecks | 793 × 37 |
| Autonomous Benchmark Authoring | 350 × 142 |
| Recursive Self-Improvement | 423 × 142 |
| Integrated future state | 793 × 75 |
| Footer | 793 × 9 |

## Figure scale and typography

The three experimental chart artworks print at approximately **375 mm** wide for the family comparison, **292 mm** for cost and **286 mm** for latency. The axes and main measurements read at close viewing distance. The dense figure legends, multi-Source example and reviewer key still merit simplification during the individual figure pass. The live U8 comparison uses the existing measurements in an editable three-row table. The original chart files are referenced directly.

| Type role | Print size |
| --- | ---: |
| Poster title | 107 pt |
| Headline numerals | 64 pt |
| Act heading / numeral | 54 pt / 46 pt |
| Experimental results and RSI headings | 39–40 pt |
| Supporting section headings | 24–33 pt |
| Body context | 20–24 pt |
| Captions and measurement notes | 17–19 pt |
| Footer | 16 pt |

## Editable sources and reproduction

- [Provisional copy and asset references](flow-content.json)
- [Millimetre layout grid](layouts.json)
- [Theme tokens](tokens.css) and [layout CSS](poster.css)
- [HTML generator](build.py) and [print renderer](render.cjs)

From the repository root, regenerate the HTML and render with the web workspace’s Playwright installation, desktop Chrome and Poppler.

```sh
python3 research/poster/design-exploration/build.py
node research/poster/design-exploration/render.cjs research/poster/design-exploration/previews
```

The renderer checks font loading, image decoding, content fit and single-page A0 size. Both 150 dpi PNGs are 4967 × 7021 pixels.
