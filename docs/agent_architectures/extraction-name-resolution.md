# Extraction + Name Resolution

[Agent Design catalogue](README.md)

## Overview

Extraction + Name Resolution (`extractor-v1-generative-resolver`, version 1)
tests whether a model can reduce alias-induced graph fragmentation by
normalising relationship endpoint names after baseline extraction. Benchmark v4
reuses the baseline extraction so the paired comparison holds candidate
discovery fixed.

## Architecture diagram

```mermaid
flowchart TD
    S["Frozen ordered Sources"] --> X["Baseline Extractor in origin Run"]
    X --> C["Verified sourced extraction snapshot"]
    C --> R["Generative Name Resolver"]
    S --> R
    R --> P["Endpoint edits"]
    C --> A["Validate and apply edits to sourced candidates"]
    P --> A
    A --> B["Verify quotations and construct canonical graph"]
    B --> G["Canonical graph"]
    G --> E["PCG evaluation with frozen reference"]
    C -. "Unavailable origin" .-> F["Unavailable observation"]
    R -.-> F
    A -.-> F
    B -.-> F
```

## Components and responsibilities

- **Baseline Extractor.** Produces a `SourcedExtractionResult` in the origin Run.
  Workbench reuse verifies the producing design and extractor version, prompt,
  model settings, ordered Sources, receipts and retained extraction snapshot.
- **Generative Resolver.** Receives the ordered Sources serialized as JSON
  text and the ordered candidates projected to `ExtractionResult`. The
  projection omits each row's `source_id`, while the Source bundle itself
  retains IDs. The prompt asks it to prefer the explicit full name when
  identity is established and to leave uncertain references unchanged.
- **Edit application and canonical construction.** Applies the permitted
  substitutions to a copy of the sourced candidates, preserving attribution.
  The shared canonical builder reuses exact endpoint identity and relationship
  deduplication, so valid name changes can collapse duplicate nodes or edges
  and pool evidence already present in the candidate rows.

## Data contracts

The origin and the edited output both use `SourcedExtractionResult` with
`SourcedRelationshipCandidate` rows. The Resolver's `EndpointEdits` response
contains an `edits` list. Each item contains a zero-based `candidate_index`,
an `endpoint` of `source_name` or `target_name`, and a replacement `name`.
An empty list preserves all names. The edit validator rejects unknown or
duplicate targets, blank replacements and names that occur neither in raw
Source text nor among original endpoint names.

Only endpoint names can change. Row count and order, relationship types,
endpoint roles, Source IDs and verbatim quotations are preserved. The
Resolver cannot add or delete relationship candidates, attach evidence or
emit Documentary Findings.

## Execution and failure handling

The architecture has two sequential model stages across the origin and
Resolver Runs. A fresh end-to-end path costs one extraction and one resolution
call. A selectable Benchmark v4 Resolver Run uses one **new** call per usable
saved extraction from a compatible completed v1 Run in the same Experiment
and task. Unusable upstream slots receive no Resolver call. The historical
`extractor-v2-generative-resolver` registry entry retains v2 origin lineage
and is hidden from the current selector.

Resolution uses `deepseek-flash`, provider-default temperature, thinking
disabled, a 90-second timeout and zero automatic retries. A provider or parse
failure, inadmissible edit or graph construction failure leaves the input
unavailable. Failed resolution has no fallback graph. Receipts, applied
edits, graph or failure outcome, and the immutable origin lineage support
inspection and replay. Reusing the snapshot avoids double-charging its
extraction in paired comparisons.

## Evaluation

The final canonical graph crosses into
[PCG's unified evaluation](../evaluation-methodology.md). The common metrics
are Graph F1, Evidence-Adjusted F1, Evidence Support, Proof Completion and
Multi-Source Evidence Coverage.

## Trade-offs and limitations

Paired replay isolates endpoint changes from variation in fresh extraction.
It adds a model call and its latency for each usable input. Exact-text
eligibility permits mechanically valid but semantically wrong substitutions.
A bad merge can change graph scores or create a self-relationship that fails
construction. This stage addresses aliases in existing candidates. Missing
relationships, missing quotations and documentary conflicts remain outside
its edit contract.

## Implementation references

- [Resolver prompt and edit validation](../../private_client_graph/resolution.py)
- [Verified extraction origins](../../private_client_graph/research/benchmark_v4_origin.py) and [retained replay](../../private_client_graph/research/benchmark_v4_run.py)
- [Resolver unit tests](../../tests/test_resolution.py) and [paired Run tests](../../tests/research/test_benchmark_v4.py)
- [Agent Design workflow](../workflows/agent-designs.md) and [historical experiment design](../design/entity-resolution-research-experiment.md)
