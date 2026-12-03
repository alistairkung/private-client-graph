# BM25-backed Hybrid Reconciliation

**Design grill in progress.** The decisions below marked open require agreement. Implementation and paid execution require separate approval.

## Research question and hypotheses

Can BM25-backed documentary context reduce the incremental cost of Hybrid Reconciliation while preserving relationship selection and documentary Evidence quality?

The working hypothesis is that selected Source passages can supply enough documentary context for the existing adjudication objective with fewer reconciliation input tokens. The practical cost hypothesis depends on the volume of unchanged worker output, output tokens and the provider's cache behaviour. A loss of operative conditions, exceptions, cross-Source references or contradictory passages can reduce graph and Evidence quality. Benchmark v4 can test these hypotheses on the two retained development arms.

## Agreed comparison

```mermaid
flowchart LR
    S[Frozen ordered Sources] --> W[Retained Graph and Evidence Worker outputs]
    W --> V[Verified worker packet]
    S --> C[Full documentary context]
    S --> B[BM25 index]
    V --> Q[Query construction]
    Q --> B
    B --> P[Retrieved documentary context]
    V --> H[Hybrid Reconciliation]
    C -->|Control| H
    P -->|Treatment| H
    H --> G[Canonical graph publication]
    S --> G
    G --> E[Benchmark v4]
```

- Retrieval enters at Hybrid Reconciliation. Each arm uses the same frozen ordered Sources and verified outputs from both full-context Discovery workers. Both retained origins verify against the respective Hybrid control's frozen lineage. The treatment makes zero upstream calls.
- Keep the retained model and settings, relationship and documentary reasoning objective, response schema, publication authority and canonical evaluator. Version the treatment request and make the documentary context's incomplete scope explicit. The existing Hybrid controls and their historical commitments remain valid.
- Keep exact worker candidate, Documentary Finding and `q` quotation references available. Retrieved spans are documentary context. Publication uses the existing worker anchors and quotes and verifies the result against the complete Authoritative Sources. Benchmark references and diagnostic outcomes stay evaluator-side.
- Retain all 35 Conditions in each arm. Report the 34 qualified Conditions and U8 distinctly. Arm A has 30 verified reconciliation packets and 5 upstream-unavailable Conditions. Arm B has 28 verified packets and 7 upstream-unavailable Conditions. The retained controls published 30 and 27 graphs respectively, including U8 in both. Publication outcomes and slot eligibility are distinct.

## Merged interfaces and required extensions

Verified against local and remote `main` at [`d9db7582`](https://github.com/alistairkung/private-client-graph/commit/d9db7582548809c815ccd538afc7f55af07e0386). The architecture supports reuse of the existing separation between capability and execution authority. Passage context needs a focused extension at the request, retrieval and replay boundaries.

| Boundary | Current behaviour and treatment need |
| --- | --- |
| Verified Discovery origin | `load_discovery_origin` binds each Condition to ordered Source, packet and worker-receipt digests. `WorkerOutput` contains candidate rows and Documentary Findings. `build_reconciliation_packet` assigns stable worker and Evidence references, admitting exact Source-attributed quotations. [Origin](../../private_client_graph/research/benchmark_v4_discovery_origin.py#L47) · [Worker contract](../../private_client_graph/extraction/parallel_discovery.py#L15) · [Packet](../../private_client_graph/extraction/reasoned_reconciliation.py#L121) |
| Context construction | `ReconciliationContextStrategy` selects exact `Source` values. `ReconciliationBehaviour.prepare` rejects a Source with the same ID and an excerpt for its body. Add a typed model-facing passage projection with original Source attribution and explicit span boundaries, distinct from the full authoritative packet used for verification and publication. [Context seam](../../private_client_graph/research/reasoned_reconciliation.py#L23) |
| Retrieval | `RetrievalTool` and `RecordedRetrieval` currently use `RecoverySearchPlan` and `RecoverySearchRecord`. The literal record carries relationship flags, hits and fixed size and count limits. Reuse the injected dependency and trusted binding pattern with a typed ranked-passage contract. Keep literal records and their deterministic verifier on the existing path. [Retrieval binding](../../private_client_graph/research/retrieval.py#L13) · [Literal span and replay checks](../../private_client_graph/extraction/recovery_search.py#L100) |
| Request admission and replay | Execution accepts the singleton `FULL_SOURCE_CONTEXT`, derives the expected request independently and compares both the structured request and rendered messages before observing an attempt. Replay reconstructs the full-context request before parsing the receipt. Bind the new context and request version through frozen authority and give replay the same trusted derivation. The historical serializer and prompt commitments remain available to their existing readers. [Execution](../../private_client_graph/research/reasoned_reconciliation.py#L78) · [Wire format](../../private_client_graph/research/provider.py#L160) · [Receipt replay](../../private_client_graph/research/reconciliation_replay.py#L37) |
| Publication | `FinalSupportedResponse` references worker claims, exact worker Evidence and any unresolved issues. The projector reconstructs the verified worker packet, checks references, and enforces correction scope. Replay builds canonical state using the full packet's Sources. Reuse both stages. [Response and projection](../../private_client_graph/extraction/final_supported_relationships.py#L102) · [Canonical publication](../../private_client_graph/research/reconciliation_replay.py#L93) · [Authoritative extracted text ADR](../adr/0005-treat-extracted-pdf-text-as-the-authoritative-source.md) |
| Workbench execution | Use the normal Workbench worker, immutable plan and task approval, shared reservation and receipt handling, and incremental usage reporting. The integration must support explicit graph-stage approval before any novel judge requests. [Worker](../../private_client_graph/workbench/worker.py#L19) · [Approval](../../private_client_graph/workbench/approval.py#L11) · [Shared execution](../../private_client_graph/research/execution.py#L37) · [Research artifact authority ADR](../adr/0010-keep-research-artifacts-authoritative.md) |

## Frozen Source profile

The provider-free analysis loaded the verified roster and Sources through `load_workload` from local custody. It inspected only Source fields for these measurements. The length unit is a non-whitespace run (`str.split()`), independent of the ranker's eventual lexical tokenizer and provider billing. Source bodies are distinct by exact text. Condition volumes count every Source in its original ordered bundle. [Benchmark v4](../workflows/benchmark-v4.md) · [Workload loader](../../private_client_graph/research/benchmark_v4.py#L135)

| Measure | Qualified | U8 |
| --- | ---: | ---: |
| Conditions | 34 | 1 |
| Sources per Condition, min / median / max | 3 / 7 / 25 | 65 |
| Body units per Condition, min / median / max | 344 / 929.5 / 2,436 | 6,643 |
| Largest Source body | 406 | 1,301 |

Across all Conditions there are 323 Source instances and 235 distinct bodies. The median distinct body is 89 units. The 90th and 95th percentiles are approximately 220 and 258. Every distinct body contains a blank-line separator. The largest body contains a 694-unit paragraph by that separator rule. A 256-unit cap would split 13 distinct bodies across 16 qualified Conditions and U8. A 512-unit cap in the same units would split one distinct body in U8.

The unaffected prompt content limits possible total savings. In the two verified arms, the `sources` array accounts for about 27% and 28% of median qualified packet JSON bytes and 58% and 59% for U8. These figures exclude the system prompt and describe serialized bytes. Measure actual provider input tokens and cache usage separately. The retained controls' known cache-adjusted incremental estimates were USD 0.065523 for A and USD 0.048906 for B at the frozen baseline rates. B has one attempt with unknown usage. Pricing and experiment ceilings must be frozen for the treatment before an approval.

## Grill decision 1 · Retrieval unit and chunking

**Open.** Proposed starting point: preserve Sources up to 256 whitespace-delimited units whole. Split larger Sources into exact contiguous spans at paragraph boundaries where practical, then line and whitespace boundaries as needed to enforce the 256-unit cap. Use a 32-unit overlap between consecutive chunks of the same oversized Source. Keep original Source IDs and zero-based half-open Unicode code-point offsets. Never join across Source boundaries. Apply the same rule to every Source. Chunk size controls retrieval granularity. The model input budget is a separate decision.

| Option | Trade-off |
| --- | --- |
| Whole Source | Strong local context and straightforward attribution. Selecting a long legal instrument costs its full body even when only one part bears on the claim. |
| One paragraph or section per unit | Targets clauses independently. Headings, introductory definitions and exceptions may be isolated. A single paragraph can still be large. |
| Fixed windows with overlap | Predictable size and simple replay. Boundaries routinely cut sentences or clauses, and short Sources can be fragmented with small windows. |
| Structure-aware splitting of oversized Sources | Keeps short correspondence and notes intact and narrows retrieval within long Sources. Structural boundaries and overlap soften local cuts. Cross-Source references and distant qualifications still depend on query coverage and context assembly. |

Use a single predeclared baseline. The size proposal uses the observed distribution as a feasibility check. Its retrieval quality and cost effects remain to be measured. Source spans may surround an exact Evidence quotation. Span selection does not establish the admissibility of a new quote or relationship. [BM25 and document length normalization](https://doi.org/10.1561/1500000019)

## Decisions for subsequent rounds

| Decision | Question to settle |
| --- | --- |
| BM25 indexing and ranking | Per-Matter corpus scope, implementation and version, lexical tokenizer, parameters, stable ties and rebuild policy. |
| Query construction | How verified candidates, findings, worker quotes and Source references drive deterministic queries and surface competing or qualifying documentary material. |
| Evidence anchors | Whether nearby Source context is mandatory and how to handle repeated occurrences and anchor budget pressure. |
| Context assembly and budget | Query result merging, deduplication, ordering, coverage, global budget, empty matches and explicit fallback policy. |
| Request and replay | Minimal excerpt-specific prompt changes, rendering and version commitments, span verification, minimal authoritative retrieval receipt and historical compatibility. |
| Evaluation and progression | Evaluation diagnostics, practical quality and cost tolerances, integrity and availability gates, and approval boundaries for any novel semantic judgments. |

## Evaluation and delivery to specify

Use the canonical Benchmark v4 scorer and compatible sealed semantic judgments. Compare each arm to its matched retained Hybrid control and report equal-weight means. Track Qualified Graph F1, Evidence-Adjusted F1, Evidence Support, Proof Completion, Multi-Source Coverage, publication and availability. Identify unresolved semantic bounds as such. Report incremental attempts, input, cached and output tokens, indexing and retrieval latency, stage latency, observed cache-aware cost, uncached cost and full-pipeline implications. Any proof-route or approved-quotation coverage analysis is evaluator-only. [Evaluation methodology](../evaluation-methodology.md) · [Usage accounting](../../private_client_graph/research/benchmark_v4_operations.py#L51)

Proposed delivery order after specification approval is a provider-free contract and request comparison, a provider-free Workbench authorization and replay exercise, then an explicitly approved live stage with a frozen paired inventory. Fixtures should cover exact Unicode spans, missing or tampered bindings, rank determinism, full-context and literal replay, unchanged worker packets, refusal to publish a retrieval-only quotation, and interruptions around receipt and attempt boundaries. Freeze the exact attempt and dollar ceilings before a live graph stage. Novel semantic judgments require a separately approved request inventory and ceiling.

The initial investigation verified the 35-Condition workload and both Discovery lineages, reproduced rejection of a same-ID excerpt in the current context strategy, and passed 19 existing reconciliation comparison and response-contract tests. Zero paid provider calls were attempted.
