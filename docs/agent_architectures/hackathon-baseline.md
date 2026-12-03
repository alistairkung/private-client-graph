# Hackathon Baseline

[Agent Design catalogue](README.md)

## Overview

Hackathon Baseline (`extractor-v1`, version 1) is the original single-pass
relationship-discovery design. Its Benchmark v4 implementation asks whether
one model reading the complete Source bundle can recover the latest explicitly
effective family and trust relationships with direct documentary support.

## Architecture diagram

```mermaid
flowchart TD
    S["Frozen ordered Sources"] --> W["Single Extraction Worker"]
    W --> C["SourcedExtractionResult"]
    C --> B["Verify quotations and construct canonical graph"]
    B --> G["Canonical graph"]
    G --> E["PCG evaluation with frozen reference"]
    W -.-> F["Unavailable observation"]
    B -.-> F
```

## Components and responsibilities

- **Extraction Worker.** Reads all Sources in one ordered JSON array and
  proposes supported operative relationships. The prompt uses document dates
  and explicitly effective updates, preserves unchanged earlier relationships,
  and omits superseded or proposed changes. It permits unambiguous local
  pronouns and explicit identity links. One row per edge is sufficient.
  Additional supporting quotations are optional.
- **Canonical construction.** Receives the candidates and original Sources.
  It verifies attribution against Source bodies, infers endpoint types,
  assigns deterministic graph identifiers, and pools distinct evidence on
  each relationship. Exact, case-sensitive endpoint names determine identity.
  Edge keys use both endpoint names and the relationship type. Construction
  sorts endpoints for spouse and sibling edges and preserves other directions.

## Data contracts

Each input Source has an `id`, `title` and finalized `text`. The Benchmark v4
worker returns a `SourcedExtractionResult` containing a `relationships` list
of `SourcedRelationshipCandidate` rows. An empty list is valid. Each row has:

| Field | Meaning |
| --- | --- |
| `source_name` | Name of the relationship's originating endpoint |
| `relationship_type` | `parent_of`, `sibling_of`, `spouse_of`, `settlor_of`, `trustee_of` or `beneficiary_of` |
| `target_name` | Name of the other endpoint, such as the child or trust |
| `source_id` | Exact ID of the documentary Source containing the quotation |
| `supporting_text` | One verbatim passage from that Source's body |

Repeated edges can pool several Source–quotation pairs. Identical pairs on
the same edge deduplicate, while identical text from distinct Sources retains
each attribution. Documentary Findings belong to the Parallel Discovery
contract. The older single-document extraction entry point uses
`ExtractionResult` without explicit per-row Source IDs.

## Execution and failure handling

The registry dispatches the shared analysis pipeline with the v1 sourced
prompt and no model-based resolution. Each fresh Benchmark v4 input has one
extraction attempt using DeepSeek Flash (`deepseek-flash`), provider-default
temperature, thinking disabled, a 90-second timeout and zero automatic
retries. The runner processes inputs sequentially. Recorded execution uses
substituted responses, and retained verification replays sealed receipts.

Provider, parse and construction failures leave the observation unavailable.
Source IDs must be unique and nonblank. Construction rejects unknown Source
references, non-verbatim quotations, blank candidate fields, self-relationships
and conflicting endpoint types without publishing a partial graph. Verbatim
verification establishes where the passage occurs. The model interprets what
the passage supports.

Frozen Runs retain Source commitments, prompt text and hash, model settings,
provider receipts and available usage, parsed candidate snapshots and the
final graph or failure outcome. Retained verification checks the committed
inputs and receipts and reconstructs the graph for scoring.

## Evaluation

The final canonical graph crosses into
[PCG's unified evaluation](../evaluation-methodology.md). Frozen references
stay on the evaluation side. The common metrics are Graph F1,
Evidence-Adjusted F1, Evidence Support, Proof Completion and Multi-Source
Evidence Coverage.

## Trade-offs and limitations

One call and deterministic construction make this a useful control for both
prompt and pipeline experiments. The prompt allows additional quotations, but
a worker can satisfy it with one passage even when approved proof depends on
several Sources. Retained baseline Runs show this gap for A0 and C0.
[Historical extractor diagnosis](../workflows/extractor-v2.md#diagnosis)

## Implementation references

- [Agent Design registry](../../private_client_graph/research/agent_designs.py)
- [v1 prompt and structured extraction](../../private_client_graph/extraction/semantic.py)
- [Sourced candidate contract](../../private_client_graph/models/sourced_extraction.py)
- [Benchmark runner](../../private_client_graph/research/runner.py), [shared pipeline](../../private_client_graph/pipeline/executor.py) and [canonical builder](../../private_client_graph/graph.py)
- [Benchmark retained verifier](../../private_client_graph/research/benchmark_v4_run.py) and [graph tests](../../tests/test_graph.py)
