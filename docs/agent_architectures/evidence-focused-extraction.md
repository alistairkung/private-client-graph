# Evidence-Focused Extraction

[Agent Design catalogue](README.md)

## Overview

Evidence-Focused Extraction (`extractor-v2`, version 2) tests whether more
explicit instructions can recover the documentary proof for operative
relationships while preserving graph accuracy. It changes the prompt inside
the same single-pass extraction pipeline.

## Architecture diagram

```mermaid
flowchart TD
    S["Frozen ordered Sources"] --> W["Evidence-Focused Extraction Worker"]
    W --> C["SourcedExtractionResult with complementary candidate rows"]
    C --> B["Verify quotations and construct canonical graph"]
    B --> G["Canonical graph"]
    G --> E["PCG evaluation with frozen reference"]
    W -.-> F["Unavailable observation"]
    B -.-> F
```

## Components and responsibilities

- **Evidence-Focused Extraction Worker.** Reads the same ordered Sources as
  v1. The substituted candidate instructions ask it to look across all
  Sources for materially necessary passages about identity, direction,
  effective timing, documentary authority and satisfaction of conditions.
  It omits redundant passages and uses consistent names, type and direction
  across rows, including for symmetric relationships.
- **Canonical construction.** Applies the baseline's Source verification
  and exact-name relationship keys. For example, it can attach both an
  appointment passage and an independent record of fulfilment to the same
  trustee edge when the worker supplies them as matching candidates.

## Data contracts

The worker returns the same `SourcedExtractionResult` as the
[baseline](hackathon-baseline.md#data-contracts). Each
`SourcedRelationshipCandidate` holds `source_name`, `relationship_type`,
`target_name`, `source_id` and `supporting_text`. The prompt asks for one row
per materially relevant quotation. A passage may support only part of the
claim when read with the rest. Each quotation must occur verbatim in the
body of its attributed Source. The response has no Documentary Findings list.

## Execution and failure handling

The shared pipeline makes one extraction attempt per fresh Benchmark v4
input, with the v2 sourced prompt, `deepseek-flash`, provider-default
temperature, thinking disabled, a 90-second timeout and zero automatic
retries. The runner processes inputs sequentially with no Resolver call.
Retained verification replays the extraction receipt.

The same parse, Source and graph validation apply as for v1. Invalid rows
can invalidate construction for the input. A valid empty list yields an
empty graph. The Run retains its exact v2 prompt and hash, frozen Source
and model commitments, provider receipts and usage, candidate snapshots,
and graphs or failure outcomes.

## Evaluation

The final canonical graph crosses into
[PCG's unified evaluation](../evaluation-methodology.md). The common metrics
are Graph F1, Evidence-Adjusted F1, Evidence Support, Proof Completion and
Multi-Source Evidence Coverage.

## Trade-offs and limitations

This design asks one model to balance edge discovery and evidence completeness
within the same response. More complementary rows can improve the available
proof. A wrong endpoint, type, direction or operative-state judgment still
affects graph accuracy, and the deterministic builder cannot repair it.

On the exact-only basis, retained v2 Run
`77f4de3de6a151cd8c9b34b346df94e6` had 12.78% Multi-Source Evidence
Coverage, above the two retained v1 Runs (4.33% and 1.67%). Its qualified
Graph F1 was 91.56%, between the v1 observations (92.11% and 82.19%).
Proof Completion was 13 of 71 targets, between the v1 counts of 11 and 14.
These observations show higher multi-Source coverage in this v2 Run and
mixed graph and proof results against historical controls. They do not
isolate an effect of the prompt.
[Retained v2 worked example](../evaluation-methodology.md#worked-examples-from-a-retained-run) ·
[Historical v1 observations](../workflows/extractor-v2.md#evaluation-design)

## Implementation references

- [Agent Design registry](../../private_client_graph/research/agent_designs.py)
- [v1 and v2 prompt rules](../../private_client_graph/extraction/semantic.py)
- [Sourced extraction contract](../../private_client_graph/models/sourced_extraction.py) and [canonical builder](../../private_client_graph/graph.py)
- [Version dispatch and replay tests](../../tests/research/test_benchmark_v4.py)
- [Extractor v2 experiment and frozen Run workflow](../workflows/extractor-v2.md)
