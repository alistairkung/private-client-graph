# FTEC5660 working poster

[Section review tracker](REVIEW.md) · [A0 print proof](design-exploration/previews/flow-led.pdf) · [150 dpi full preview](design-exploration/previews/flow-led.png) · [Editable HTML](design-exploration/flow-led.html)

The editorial Flow-led layout is the working composition on [draft PR #304](https://github.com/alistairkung/private-client-graph/pull/304). It uses an 841 × 1189 mm portrait page and the PCG landing palette and typography. The dark opening and closing bands frame the headline findings and **Build → Evaluate & Improve → Automate**. The experimental results, complementary autonomous systems and integrated future-state conclusion retain their existing placements. Figure selection, claims, wording and byline are provisional until reviewed section by section.

## Workspace map

| Area | Source of record |
| --- | --- |
| Canonical poster extracts | [M1/M2 JSON and CSV](data/) and [measurement coverage](COVERAGE.md). Original sealed research artifacts remain in their existing custody. |
| A0 chart inputs | [Verified chart projection and tables](quantitative/data/), derived from the canonical extract and additional retained comparisons. |
| Quantitative figures and tables | [Current figure inventory](quantitative/README.md), [contact sheet](quantitative/contact-sheet.png), [captions and shortlist](quantitative/CAPTIONS.md). Covers architecture quality, cost and duration, architecture comparisons, Reflection, Knowledge Retrieval, live U8, Benchmark Authoring and RSI. |
| Supplementary and earlier charts | [Functional M1/M2 chart pack](figures/) and [its captions](CAPTIONS.md). These support review and supply alternate treatments. |
| Editable diagrams | [Baseline-to-Dense RAG architecture](diagrams/architecture/pcg-architecture.svg) and [methods diagram index](diagrams/methodology/README.md). |
| Figure-generation scripts | [Architecture generator](diagrams/architecture/draw_architecture.py), [methods generator](diagrams/methodology/draw_methodology.py), [functional chart renderer](render.py), [A0 chart and table renderer](render_quantitative.py). |
| Narrative and qualifications | [Provisional copy](design-exploration/flow-content.json), [pattern mapping](PATTERN_MAPPING.md), [methods captions](diagrams/methodology/README.md#captions) and [open measurements](REVIEW.md#open-scientific-measurements). |
| Layout and visual theme | [Millimetre grid](design-exploration/layouts.json), [shared CSS tokens](design-exploration/tokens.css), [layout CSS](design-exploration/poster.css) and [Impeccable exploration and physical dimensions](design-exploration/README.md). |
| Application imagery | [Screenshot index](SCREENSHOTS.md) references the original approved synthetic UI captures. The poster stores a single copy of each diagram and references these captures at their original paths. |
| Working poster output | [Flow-led SVG-backed layout](design-exploration/flow-led.html) and [print and screen proofs](design-exploration/previews/). The earlier [results-led HTML](design-exploration/research-led.html) and its source remain available for comparison. Generate its raster and PDF previews on demand. |

## Reproduce

Render from the repository root. Figure rendering uses Python, Matplotlib 3.10.8 and CairoSVG 2.8.2 for optional diagram previews. Poster printing uses the web workspace’s Playwright dependency, desktop Chrome and Poppler tools `pdfinfo` and `pdftoppm`. The layout loads the repository’s Public Sans fonts locally.

```sh
poster_output=$(mktemp -d)
uv run --locked --with matplotlib==3.10.8 python research/poster/render.py --output "$poster_output/functional"
uv run --locked --with matplotlib==3.10.8 python research/poster/render_quantitative.py --output "$poster_output/quantitative"
python3 research/poster/diagrams/architecture/draw_architecture.py --output "$poster_output/architecture"
python3 research/poster/diagrams/methodology/draw_methodology.py --output "$poster_output/methodology"
python3 research/poster/design-exploration/build.py
node research/poster/design-exploration/render.cjs "$poster_output/composition"
uv run --locked --with matplotlib==3.10.8 pytest research/poster/test_poster.py research/poster/test_quantitative.py
```

The renderers use the committed, reviewed exports. The poster renderer checks image and font loading, fit and single-page A0 size. It renders a vector PDF, a 150 dpi PNG and a region measurement report. Keep working render experiments in the temporary destination. Update the versioned Flow-led proofs when an intentional composition change passes visual review.

### Diagram previews

Add `--png` to the architecture generator or `--png --webp` to the methodology generator. One provider-free invocation with dependencies for the latter is shown below. On macOS with Homebrew Cairo, set `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` if the dynamic loader cannot locate Cairo.

```sh
uv run --no-project --with cairosvg==2.8.2 --with pillow python research/poster/diagrams/methodology/draw_methodology.py --png --webp --output "$poster_output/methodology"
```

### Canonical extracts

Extraction and projection are separate from figure rendering. `extract.py` requires the owner-only Benchmark v4 input and reference custody as well as the retained runs. `quantitative_data.py` uses the committed M1/M2 JSON and the additional retained local runs. Pass `--runs` to relocate the run tree and `--output` to verify outside the workspace. See the [frozen reference audit](diagrams/methodology/README.md#reproduce-and-audit) for the B1, population and matrix checks. Keep all owner-only inputs, credentials, raw provider bodies and full reference graphs in their approved custody.

```sh
uv run --locked python research/poster/extract.py --custody "$PCG_BENCHMARK_V4_CUSTODY" --output "$poster_output/extracted"
uv run --locked python research/poster/quantitative_data.py --output "$poster_output/projected"
```

The JSON preserves the experimental populations, score and uncertainty types, historical Q8 verdicts, timing basis, cost assumptions and artifact digests. CSV flattens structured columns for inspection. None of these commands dispatch a model.

## Canonical extract tables

| CSV | Grain |
| --- | --- |
| [v4_designs.csv](data/v4_designs.csv) | One equal-arm row per Workbench comparable Agent Design |
| [v4_arms.csv](data/v4_arms.csv) | One Workbench row per design and arm, including score bounds, lineage, usage, cost and time |
| [v4_conditions.csv](data/v4_conditions.csv) | One delivered or unavailable outcome per arm and Condition, with Benchmark v4 U8 identified as consensus |
| [v4_proof_targets.csv](data/v4_proof_targets.csv) | One semantic Evidence target per arm where target details reconcile with the adopted score bounds |
| [v4_retrieval_savings.csv](data/v4_retrieval_savings.csv) | Historical matched input or cost savings by treatment, comparator, metric and scope |
| [v4_full_roster_arms.csv](data/v4_full_roster_arms.csv) · [v4_supplementary_designs.csv](data/v4_supplementary_designs.csv) | Full-roster Reflector-led Recovery and Completeness studies |
| [v4_reflector_variants.csv](data/v4_reflector_variants.csv) · [v4_selector_verdicts.csv](data/v4_selector_verdicts.csv) | Earlier independently scoped Reflector variants and documentary selector decisions |
| [u8_arms.csv](data/u8_arms.csv) · [u8_attempts.csv](data/u8_attempts.csv) | Live U8, one arm or provider slot per packet |
| [v5_authoring_studies.csv](data/v5_authoring_studies.csv) · [v5_qualification.csv](data/v5_qualification.csv) | Benchmark v5 live authoring studies and commissioned Case outcomes |
| [v5_rsi_trajectory.csv](data/v5_rsi_trajectory.csv) · [v5_rsi_assessments.csv](data/v5_rsi_assessments.csv) | Protected fixed-development rounds and retained assessed Runs |

JSON keeps the three experimental populations in separate top-level objects and preserves structured fields. CSV uses dotted column names for nested objects, JSON arrays for repeated fields and empty fields for missing values. The JSON also records V4 paired comparisons, progression verdicts, campaign accounting, historical Workbench clocks and artifact hashes relative to `runs/`.
