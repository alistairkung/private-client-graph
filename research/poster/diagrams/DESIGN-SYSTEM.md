# PCG diagram design system · proposal

The editorial Flow-led poster and its Section I module set the visual reference. Public Sans, Forest & Chalk, pale Evidence tones and restrained rules carry from the poster into the figures. [Poster tokens](../design-exploration/tokens.css) · [Shared diagram tokens](diagram-tokens.json) · [Architecture pilots](architecture/pilots/README.md)

This proposal is piloted on the Baseline-to-Dense architecture only. Treat the current framework, diagram set and practitioner workflow strip as the technical baseline for later adoption.

## Visual conventions

| Meaning | Visual treatment |
| --- | --- |
| Documentary input or output | Pale paper surface with a page glyph or folded corner. Label the artifact and distinguish frozen or validated states in text. |
| Agent | Soft sage surface, fine outline, restrained corners and an explicit role label. Line up parallel agents and show both fan-out and merge. |
| Deterministic processing | Quiet outline and a verb or result label. Use **Guardrails** as a secondary label where it applies. |
| Retrieval | Parchment surface and ochre outline. Label query and context directions. The accent follows the retrieval colour in the quantitative pack. |
| Independent evaluation or qualification | Reserved teal with a double rule and an explicit independence label. Separate proposer output from the qualification or evaluation result. |
| Human decision | Deep teal for a primary review step, with a check mark and an explicit review or approval label. Use **Human in the Loop** for actual authority. |
| Trust or isolation boundary | Muted dashed perimeter with a clear scope label. Draw it when it carries a real Docker, reviewer or authority boundary. |
| Editorial emphasis | Solid, unfilled sage outline behind nodes and connectors. The Editorial lanes figure uses it to highlight the Dense RAG pilot. |
| Direction and feedback | Solid paths with one head per directed handoff. Mark genuine forks and merges with junction dots. Give feedback a stronger return stroke and a label along the outside route. |
| Icons and compact keys | Use one outline family with consistent stroke and scale. Retain the icon-led Case Generation sequence and adjacent role key when that figure is selected for refinement. |
| Pattern annotations | Use short secondary text, spatially attached to its action or group. Use **Parallelization**, **Multi-Agent Collaboration**, **Knowledge Retrieval**, **Goal Setting and Monitoring**, **Planning**, **Reflection**, **Tool Use**, **Guardrails**, **Evaluation and Monitoring**, and **Human in the Loop** where the wireframe supports them. |

## Type and placement

- Editorial lanes takes its node hierarchy from the practitioner workspace. Paper surfaces and concise leading glyphs identify inputs and operations. Sage identifies the validated graph, and deep teal marks practitioner review. The retrieval accent keeps the query and context branch easy to follow. [Workspace tokens](../../../web/src/styles/workspace.css)
- Public Sans semibold labels actor and route names. Regular text carries pattern tags and edge labels. The SVGs embed the two repository font weights and keep labels as text.
- The pilots use 24-unit node labels, 21-unit route labels and 17-unit secondary annotations. Size the final print typography from the placed figure’s height and viewBox. In Section I, the current pilot node labels print at approximately 20–22 pt and secondary annotations at 14–15 pt.
- Use orthogonal routing and a small, even gutter. Place terminology near its mechanism. A neutral control route recedes beside the primary agent route.
- Keep figure titles, captions and scientific qualifications in the section layout. Preserve accessible SVG metadata. Use a close transparent viewBox and retain complete marker bounds. No fixed canvas proportions carry across unrelated figures.

## Wireframes retained for selection

| Later figure | Design constraint |
| --- | --- |
| [Human-directed evaluation loop](methodology/methodology-loop.svg) | Preserve the controlled comparison, adversarial testing and reflection loop. |
| [Case Generation](methodology/multi-agent-case-generation.svg) and [compact key](methodology/multi-agent-case-generation-key.svg) | Preserve the icon-led form, blind review, majority vote and independent reference establishment. |
| [Multi-Source proof](methodology/multi-source-proof.svg) | Preserve exact excerpts, complete and incomplete proof states and the metric equation. |
| [Benchmark population](methodology/benchmark-population.svg) | Keep the cohort and separate U8 challenge legible. |
| [Autonomous Benchmark Authoring](methodology/autonomous-benchmark-authoring.svg) | Distinguish qualified cases from objective attainment and make the feedback loop visible. |
| [Recursive Self-Improvement](methodology/autonomous-architecture-research.svg) | Keep candidate execution, protected evaluation and trust boundaries distinct. |
| [Integrated future state](methodology/integrated-future-state.svg) | Preserve the proposed status, protected evaluation and independent human approval. |

The standalone Section I practitioner workflow remains the existing draft. Its adoption of the eventual icon and arrow tokens is deferred to the selection decision.
