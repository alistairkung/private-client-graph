# Section I · Build

**Draft awaiting approval.** [Editable section](section.html) · [180 dpi PNG](previews/section-i-build.png) · [Vector PDF](previews/section-i-build.pdf)

## Proposed allocation

The standalone canvas is **793 × 305 mm**. It fits the working A0 grid between its 24 mm outer side margins. The current full-poster mockup allocates 182 mm from the start of Act I to the end of its architecture region. Assembly will need to rebalance the remaining acts against the additional 123 mm in this standalone proof. [Existing A0 grid](../../design-exploration/layouts.json)

| Region | Width × height | Treatment |
| --- | ---: | --- |
| Act heading | 793 × 23 mm | Same rule, numerals and baseline as the Flow-led act headings |
| Practitioner story and screenshot | 793 × 122 mm | 287 mm for context, an 11 mm gutter and 495 mm for the paired crops |
| Workflow | 793 × 24 mm | Compact icons and labels between two thin rules |
| Architectural evolution | 793 × 124 mm | Full-width band with the Editorial lanes SVG at 766 × 102 mm |
| Gaps between regions | 4 mm each | Space beyond the module comes from the parent poster grid |

Editorial lanes fills about 97% of the available width. The diagram’s component names print at about 22 pt and its pattern annotations at 15 pt. The relationship graph prints at 179 mm wide, up from 145 mm in the earlier proof.

## Visual and scientific rationale

The introduction follows the covering lawyer’s need to understand an unfamiliar Matter, from client continuity to documentary verification. The motivation follows *Private Client Graph — Project Planning*, revised v2, Q2–Q5. The attributed Practitioner insight beneath the Evidence crop paraphrases the single qualitative interview reported in Q5 and Q8.

The selected graph edge and highlighted Source passage are paired by the editorial relationship label. The workflow strip distinguishes acquiring Sources, creating a Matter Proposal, inspecting exact Evidence and confirming the proposal. The approved Editorial lanes figure retains its original footprint and caption identifying Dense RAG as an opt-in synthetic pilot. [Editable figure](../../diagrams/architecture/pilots/editorial-lanes.svg) · [Dense integration status](../../../../docs/workflows/live-dense-rag-integration.md)

**Gather Sources** covers PDF intake and the separate synthetic Workspace pilot. Workspace discovery uses direct Google APIs. Remote MCP is a future evaluation. **Review and confirm** follows the actual `Confirm proposal` action and is the point marked **Human in the Loop**. [Workspace pilot boundary](../../../../docs/workflows/workspace-pilot.md) · [Professional confirmation](../../../../docs/adr/0006-require-professional-confirmation-before-current-matter-state.md)

## Screenshot provenance

The two panels are registered CSS crops of the same genuine, versioned [practitioner desktop capture](../../../../docs/artifacts/ui-consolidation/practitioner-evidence-desktop.png). The 1512 × 982 px image shows the locally seeded synthetic Evergreen Current Matter, its selected Parent of relationship and the application’s own highlighted Source words. The Current Matter illustrates graph and Evidence inspection. The confirmation action described in the workflow belongs to the Matter Proposal route. [Original capture procedure](../../../../docs/artifacts/ui-consolidation/README.md)

The crop rectangles are recorded in [content.json](content.json), in source pixels from the top-left corner. The original image remains the single raster source. CSS clips the two windows and leaves the native pixels, relationship and highlight intact. The original SHA-256 is `995b63f47f524787ef9b693b36a3cd071641140631383494c8d62cb2cb544a2e`. The [original architecture wireframe](../../diagrams/architecture/pcg-architecture.svg) records the approved topology.

## Print typography

| Role | Actual size |
| --- | ---: |
| Act heading / numeral / secondary heading | 54 / 46 / 24 pt |
| Architecture heading | 31 pt |
| Context headings / context body | 23 / 20 pt |
| Practitioner insight and attribution | 15.5 pt |
| Captured Matter title / relationship label / scope and captions | 26 / 24 / 17 pt |
| Workflow heading / step / supporting text | 23 / 20 / 16 pt |

The section imports the poster’s [Public Sans and Forest & Chalk tokens](../../design-exploration/tokens.css). The printed PDF retains vector text, icons and architecture artwork. The authentic screenshot is raster.

## Edit and render

Edit the [copy and crop geometry](content.json) and [layout CSS](layout.css) separately. From the repository root, regenerate and render only Section I. The renderer uses the existing web workspace’s Playwright install, desktop Chrome and Poppler.

```sh
python3 research/poster/diagrams/architecture/pilots/generate.py
python3 research/poster/sections/build/build.py
node research/poster/sections/build/render.cjs research/poster/sections/build/previews
```

The renderer checks both font weights, original screenshot dimensions, section bounds and the single-page PDF size. The PNG is 5621 × 2163 pixels at 180 dpi. The full A0 composition remains the separate working baseline.
