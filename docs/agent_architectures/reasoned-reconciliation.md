# Reasoned Reconciliation

[Agent Design architectures](README.md)

## Overview

Reasoned Reconciliation (`reasoned-reconciliation`, version 1) tests whether one
LLM adjudication pass can recover graph accuracy while preserving the evidence
gains of Parallel Discovery. A Workbench Run requires one compatible completed
Parallel Discovery parent. The comparison holds the complete ordered Sources
and original worker outputs fixed.

## Architecture diagram

```mermaid
flowchart TD
    P["Frozen Parallel Discovery parent"] --> V["Verify Source commitments and sealed worker receipts"]
    V --> A{"Both workers passed admission?"}
    A -- No --> X["Carry forward unavailable observation"]
    A -- Yes --> Q["Freeze worker items and verified quotation references"]
    Q --> R["One DeepSeek Flash reconciliation call"]
    R --> D["Validate one decision list and project sourced candidates"]
    D --> B["Existing canonical graph builder"]
    B --> G["Final canonical graph"]
    G --> E["Unified Benchmark v4 evaluation"]
    X --> E
    R -. Failure .-> X2["Unavailable observation with retained stage failure"]
    D -. Failure .-> X2
    B -. Failure .-> X2
    X2 --> E
    D -. Audit .-> I["Condition inspection with decisions and receipt origins"]
```

## Components and responsibilities

| Component | Responsibility |
| --- | --- |
| Retained-input admission | Replay the parent receipts and confirm the parent result, Sources, roster, worker roles and prompt commitments. Freeze eligibility and the packet digest for each Condition. |
| Reconciler | Read both original worker outputs and the full Sources. Adjudicate only worker-raised claims. Return one structured JSON decision list with concise documentary reasons. |
| Projection | Verify references, account for every original worker candidate once, reject conflicting dispositions and expand the accepted attachments into existing sourced candidate rows. |
| Canonical construction and evaluation | Validate and build one final graph. Score it through the existing Benchmark v4 evaluation. Unavailable observations contribute their existing false negatives. |

## Data contracts

The packet supplies the complete frozen Source set in order, both workers’
original candidate rows and Documentary Findings, and exact verified quotations.
Each exact `(source_id, supporting_text)` pair has one packet-local reference.
All original occurrences remain traceable by worker, candidate or finding,
quotation position where applicable, and sealed receipt. Identical text from
different Sources retains distinct attribution.

Each `retain`, `add` or `correct` decision names one final relationship and
one or more verified quotation references. Every decision identifies the
worker items it addresses and includes a documentary rationale. Corrections
share an endpoint with an addressed candidate or finding.
`remove` and `unresolved` preserve their reasons for inspection and emit no
graph candidates.

Operative claims require recovered support for the relationship and any
decisive event. Full Sources can explain documentary links or challenge
proposals. Missing substantive facts must be supplied by recovered passages.
Withhold each claim that depends on a material unresolved issue and preserve
independently supported claims.

## Execution and failure handling

Reserve one attempt before dispatch to DeepSeek Flash. The frozen request uses
provider-default temperature, thinking disabled, a 90-second timeout and zero
retries. The provider returns JSON in one call. The response, usage, latency and
available estimated cost are retained with the attempt.

Publish a graph only when decision validation, projection and canonical
construction succeed. Preserve provider failures, malformed responses,
invalid evidence references and construction failures as distinct stage
outcomes. Verified sealed attempts can reconstruct missing derived artifacts
on continuation. Unsealed reservations remain uncertain and counted.
Verification of the frozen plan or retained lineage must succeed before
dispatch.

## Workbench inspection

Select **Reasoned Reconciliation** and a **Verified Parallel Discovery origin**
when preparing the Run. The preview identifies the parent, eligible Conditions
and reconciliation and evidence-assessment bounds. The **Retained stage
outputs** section shows the original worker panels and a Reconciler panel for
each Condition. From a final relationship, follow the decision to the exact
quotation and the original worker occurrences. The existing performance plot
displays the design name, description and selected metric.

## Worked examples and evaluation

- **DB000** has a retained worker pair whose deterministic graph failed. Orla’s
  recovered statement identifies Tobin as her parent. A correction can account
  for both bad proposals, attach the exact recovered quotation, and preserve
  the separate Orla–Leona relationship.
- **D1** contains the unverified candidate quotation `PLACEHOLDER`. Removing
  that candidate can allow otherwise supported relationships to publish.
  Selecting the invalid quotation fails decision validation.
- **C2** leaves Rhea’s settlement unresolved because the deed reference could
  identify either settlement. Withhold the disputed claim while evaluating the
  other relationships on their documentary support.

The controlled comparison uses two derived Runs against the two frozen
Parallel Discovery parents. It keeps 70 observations, including the 12
inherited worker-admission failures. The 58 eligible Conditions include six
original construction failures. Qualified Graph F1 is primary. Evidence-Adjusted
F1, Evidence Support, Proof Completion and Multi-Source Evidence Coverage are
supporting measures. Distinguish recovered graphs, corrections or removals in
previously valid graphs, and correct edges and attachments preserved or lost.
The first parent’s two invalid judgments make that pair’s published evidence
comparison descriptive.

The planning ceilings are 58 reconciliation attempts plus 142 existing
semantic assessment attempts, with a combined ceiling of US$24. Paid execution
requires separate approval of the frozen plans.

## Implementation references

- [Packet, prompt and projection](../../private_client_graph/extraction/reasoned_reconciliation.py)
- [Frozen parent verification](../../private_client_graph/research/benchmark_v4_discovery_origin.py)
- [Executor](../../private_client_graph/research/reasoned_reconciliation.py)
- [Condition inspection](../../private_client_graph/workbench/reconciliation_inspection.py)
