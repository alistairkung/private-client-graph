# Parallel Discovery

[Agent Design catalogue](README.md)

## Overview

Parallel Discovery (`parallel-discovery`, version 1) asks whether independent
graph and evidence discovery can improve documentary evidence completeness
without sacrificing graph accuracy. The design has an implementation on its
feature branch. Availability on `main` and approval to execute the paid
comparison are separate milestones.

## Architecture diagram

```mermaid
flowchart TD
    S["Identical frozen ordered Sources"] --> G["Graph Worker"]
    S --> E["Evidence Worker"]
    G --> GC["Graph candidates and Documentary Findings"]
    E --> EC["Evidence candidates and Documentary Findings"]
    GC --> M["Deterministic Merge requires both outputs"]
    EC --> M
    M --> R["Merged sourced candidates"]
    M -.-> D["Retained findings and conflicts"]
    R --> B["Verify candidates and construct canonical graph"]
    B --> CG["Canonical graph"]
    CG --> V["PCG evaluation with frozen reference"]
    G -.-> F["Unavailable observation"]
    E -.-> F
    B -.-> F
```

## Components and responsibilities

- **Graph Worker.** Starts from the baseline prompt and prioritises complete
  operative relationship discovery, entity identity, relationship type and
  direction, current status and direct documentary support. It records
  material qualifications as findings.
- **Evidence Worker.** Starts from the evidence-focused prompt. It prioritises
  complementary passages, documentary authority, timing, conditions and
  fulfilment, contradictions and supersession. It follows explicit
  references and unambiguous documentary chains, and can propose operative
  relationships missed by the Graph Worker.
- **Deterministic Merge.** Combines candidate rows by exact endpoint names
  and relationship type, with canonical ordering of spouse and sibling
  endpoints. It retains valid one-worker proposals and pools verified
  Source–quotation pairs on matching edges. Identical pairs on an edge
  deduplicate. Identical text from distinct Sources keeps both attributions.
  Reversed directed claims can both survive mechanical validation and are
  surfaced for inspection. Findings stay inspectable without promoting or
  vetoing any proposal.
- **Canonical construction.** Receives merged candidates and the original
  Sources. The shared builder validates the candidate rows and constructs
  a single graph. Its checks cover attribution, verbatim occurrence,
  endpoint types and self-relationships.

## Data contracts

Each worker receives the same complete ordered Sources and its own prompt.
Neither sees the other's output or the benchmark reference. Both return
`WorkerOutput` with `relationships` and `findings` lists. A list can be empty.

- `relationships` contains `SourcedRelationshipCandidate` rows with
  `source_name`, `relationship_type`, `target_name`, `source_id` and
  `supporting_text`. Use a separate row per supporting passage.
- Each Documentary Finding contains `source_name`, `relationship_type`,
  `target_name`, `kind`, `quotations` and `explanation`. The allowed kinds
  are `complementary_support`, `condition`, `contradiction`,
  `supersession`, `identity` and `direction`. Each finding has at least one
  `source_id` and `supporting_text` pair. It can name a relationship absent
  from the candidate lists. For an unconfirmed condition, it quotes the
  passage imposing it and describes what remains unconfirmed.
- The merged candidate snapshot uses `SourcedExtractionResult`. All finding
  and candidate quotations must occur verbatim in their attributed Source
  bodies. Findings remain in worker artifacts, outside the merged snapshot.

## Execution and failure handling

The executor reserves both worker attempts before dispatch. A fresh input uses
two concurrent DeepSeek Flash (`deepseek-flash`) attempts at provider-default
temperature, with thinking disabled, a 90-second timeout and zero automatic
retries. It runs one Condition pair at a time, for at most 70 discovery
attempts across a 35-input Run.

Both workers must return usable structured outputs. Provider errors, timeouts,
malformed responses, invalid finding citations and construction failures make
the observation unavailable. A usable empty candidate list is a valid worker
output. Failed observations have no partial graph. Execution can continue to
the next Condition when still authorised.

Frozen Run commitments cover both prompts and hashes, worker roles, model
settings, ordered Sources and attempt identities. Separate sealed receipts
preserve worker output and errors, returned model and fingerprint where
available, token usage, provider latency and cost estimates. The Run records
pair elapsed time separately from provider durations and accounts for discovery
separately from evidence assessment. Resume reuses verified receipts and
reconstructs the merge. Uncertain reservations remain counted and receive no
automatic retry.

### Workbench inspection

In **Retained stage outputs**, open a Condition to view **Graph Worker**,
**Evidence Worker** and **Deterministic Merge**. The worker sections expose
their candidates, findings and attempt status. The merge shows retained rows,
duplicate counts, unresolved challenges, directed conflicts and validation
failures where applicable. Compare each worker's rows with the merged rows,
then open the final relationship's Evidence view to inspect its attached
Source–quotation pairs.

## Evaluation

The final canonical graph crosses into
[PCG's unified evaluation](../evaluation-methodology.md). An unavailable
observation follows the common missing-graph handling. The five metrics are
Graph F1, Evidence-Adjusted F1, Evidence Support, Proof Completion and
Multi-Source Evidence Coverage.

### Planned matched comparison

The specification plans four fresh Runs over the same 35 inputs, ordered
Sources, Flash settings and unified evaluation contract. Block one runs
Hackathon Baseline then Parallel Discovery. Block two reverses that order.
Retained Evidence-Focused Extraction Runs provide historical exact-only
context. The proposed priorities are Proof Completion and Multi-Source
Evidence Coverage, with a provisional guardrail of at most a two-percentage-point
drop in mean qualified Graph F1.

| Campaign planning limit | Ceiling |
| --- | ---: |
| Discovery attempts | 210 |
| Semantic evidence assessment attempts | 284 |
| Total attempts | 494 |
| Estimated spend | US$78 |

These are planning ceilings. Paid execution requires separate approval of
the four frozen Run plans and pricing. There are no results from this
matched campaign in the records cited here.

## Trade-offs and limitations

Independent discovery can recover complementary evidence and proposals from
either worker. The union also admits mechanically valid false positives,
and requiring both outputs increases exposure to provider or parse failure.
Parallel dispatch avoids sequential worker waits but adds a second call and
its cost. The merge performs no alias inference, direction correction,
supersession judgment, LLM reconciliation or iterative reflection. The
matched comparison tests the two-worker design as a whole, including the
extra call and the specialised instructions.

## Implementation references

- [Parallel Discovery specification](../design/parallel-discovery.md)
- [Agent Design registry](../../private_client_graph/research/agent_designs.py)
- [Canonical builder](../../private_client_graph/graph.py) and [Benchmark retained verifier](../../private_client_graph/research/benchmark_v4_run.py)
- [Agent Design workflow](../workflows/agent-designs.md)

The feature branch `codex/parallel-discovery` was inspected at `830643d`. In
that revision, the worker prompts and schema are in
`private_client_graph/extraction/parallel_discovery.py`, pair execution and
merge are in `private_client_graph/research/parallel_discovery.py`, and
Condition inspection is in `private_client_graph/workbench/parallel_discovery_inspection.py`.
Provider-free tests are in `tests/research/test_parallel_discovery.py`.
