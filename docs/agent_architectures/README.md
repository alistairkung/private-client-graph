# PCG Agent Designs

An Agent Design defines how PCG turns frozen synthetic Sources into a canonical
relationship graph. A Run executes one design. An Experiment groups Runs for
comparison. The [Benchmark v4 workflow](../workflows/agent-designs.md) explains
how to select a design, freeze a Run and inspect its retained outputs.

| Agent Design | Stable ID | Status | Model workers or stages | Execution pattern |
| --- | --- | --- | --- | --- |
| [Hackathon Baseline](hackathon-baseline.md) | `extractor-v1` | Implemented, selectable | 1 | Single-pass relationship discovery with attributed quotations |
| [Evidence-Focused Extraction](evidence-focused-extraction.md) | `extractor-v2` | Implemented, selectable | 1 | Same pipeline with a prompt that asks for comprehensive documentary evidence |
| [Extraction + Name Resolution](extraction-name-resolution.md) | `extractor-v1-generative-resolver` | Implemented, selectable | 2 sequential stages | Reuse verified baseline extraction, then make one new call to resolve endpoint names |
| [Parallel Discovery](parallel-discovery.md) | `parallel-discovery` | Implemented on a separate feature branch | 2 concurrent workers | Discover relationships and evidence independently, then merge deterministically |

The baseline asks which operative relationships the Sources establish.
Evidence-Focused Extraction asks the same worker to recover the complementary
passages needed to substantiate each relationship. Name Resolution tests an
endpoint-only intervention on fixed extraction output. Parallel Discovery tests
whether two specialised workers can improve completeness while preserving graph
accuracy.

The first three designs appear in the current Workbench as **Extractor v1**,
**Extractor v2**, and **Extractor v1 + Generative Resolver**. The Parallel
Discovery feature branch introduces the catalogue names as display labels
while preserving all existing IDs.

Model-stage counts cover the Agent Design. The common
[evaluation methodology](../evaluation-methodology.md) assesses the final
canonical graph and its attached evidence after construction.
