# Section I architecture pilots · awaiting selection

The approved [technical wireframe](../pcg-architecture.svg) remains the source of record. The two pilots use the same [proposed design tokens](../../diagram-tokens.json) and fit the same 793 × 305 mm Section I composition. Both occupy its existing 102 mm-high architecture image area with the screenshot, workflow and caption preserved. [Proposed design system](../../DESIGN-SYSTEM.md)

| Treatment | Art in the 793 mm band | Editable diagram and PNG | Integrated Section I proof |
| --- | ---: | --- | --- |
| **Editorial lanes · recommended** | 766 mm | [SVG](editorial-lanes.svg) · [Transparent PNG](editorial-lanes.png) | [HTML](../../../sections/build/section-i-editorial-lanes.html) · [PNG](../../../sections/build/previews/section-i-editorial-lanes.png) · [Print PDF](../../../sections/build/previews/section-i-editorial-lanes.pdf) |
| Parallel comparison | 763 mm | [SVG](parallel-comparison.svg) · [Transparent PNG](parallel-comparison.png) | [HTML](../../../sections/build/section-i-parallel-comparison.html) · [PNG](../../../sections/build/previews/section-i-parallel-comparison.png) · [Print PDF](../../../sections/build/previews/section-i-parallel-comparison.pdf) |

**Editorial lanes** follows the reader's left-to-right eye movement across the screenshot and workflow. A subdued Hackathon Baseline rail bypasses the main pilot route. The larger route shows the two parallel agents, a direct handoff to reconciliation, and a separate query-and-context branch. The shared validated graph and review remain visually dominant downstream. The documentary Source branch sits below the main signal path.

**Parallel comparison** starts at a common Source input above two routes and joins them at the graph and review below. Its shared starting point makes the comparison explicit. It takes more effort to trace the independently sourced retrieval path and return context through its compact vertical junctions.

Both retain the same eight component IDs and 12 connector roles as the approved SVG. The baseline and pilot start independently from the common Source node. Parallel collection supplies the direct reconciliation input and the retrieval query. Retrieval also receives documentary Source text, then supplies context to reconciliation. Both approaches use the shared validation and practitioner review outputs. The section caption keeps Standard single-pass intake as default and Dense RAG as an opt-in synthetic pilot.

## Reproduce

Run from the repository root with Python, the web workspace's Playwright dependencies, desktop Chrome and Poppler.

```sh
section=research/poster/sections/build
pilots=research/poster/diagrams/architecture/pilots
output=$(mktemp -d)
python3 "$pilots/generate.py"
for name in editorial-lanes parallel-comparison; do
  python3 "$section/build.py" --diagram "$pilots/$name.svg" --output "section-i-$name.html"
  node "$section/render.cjs" "$output" "section-i-$name.html"
done
```

The renderer reports the physical artwork width, checks fonts and bounds, exports the single-page print PDF and 180 dpi section PNG, and renders the transparent diagram PNG. Using separate filenames preserves the [working Section I draft](../../../sections/build/section.html).
