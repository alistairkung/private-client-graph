# Parallel Discovery + Reflector

The Reflector reviews a successfully published Parallel Discovery graph
against the frozen ordered Sources, verified Evidence and both workers’ retained
candidates and Documentary Findings. It makes one DeepSeek Flash call per
eligible Condition. The deterministic stage constructs the child graph and the
existing Benchmark v4 evaluator scores the published result.

```mermaid
flowchart LR
    P[Published Parallel Discovery graph] --> R[One Reflector call]
    S[Frozen Sources and sealed worker outputs] --> R
    R --> V[Validate decisions and citations]
    V --> G[Construct and publish child graph]
    G --> E[Existing Benchmark v4 evaluation]
```

The response is a sparse list. `remove` excludes the referenced relationship.
`unresolved` flags uncertainty and leaves the relationship in the graph.
Omission requests no change. Every surviving relationship keeps its exact
Source–quotation Evidence. New passages cited in a review are retained with
the decision. The graph contains no newly proposed triples. A malformed
response, failed verification or construction failure leaves the child graph
unavailable. An unavailable parent remains unavailable without a call.

## How the contract evolved

| Version or diagnostic arm | Change | Where it ran |
| --- | --- | --- |
| Original v1 | Sparse decisions with a parent relationship ID, status, `rationale` and exact Source citations for removals | Original five-Condition diagnostic and two matched Benchmark v4 Runs |
| JSON example | Added a populated example with the original field names and schema | One arm of the five-Condition matched diagnostic |
| Exact-Edge | Added instructions to ground the reason for exclusion in the exact relationship, plus the corresponding example and required `edge` echo for removals | The second arm of the matched diagnostic, now Reflector v2 |

V1 raised mean Qualified Graph F1 from 71.79% to 74.07% across the two
matched parents. It explicitly removed 37 false positives and six true
positives. Three graphs became unavailable when responses used
`documentary_rationale` in place of `rationale`. Review of the six erroneous
removals found four rationales that supported keeping the targeted edge. Two
other decisions discussed a different settlement or misread whom a written
confirmation covered. A verified quotation proves it occurs in its Source.
Its bearing on the operative relationship remains a documentary judgment.

The provider-free replays reproduced those failures. Correcting the three
field names in memory would have removed four false positives and preserved
nine true positives. An authored echo of the wrong settlement failed exact-edge
validation. All six erroneous removals still passed with matching echoes, so
the structural check alone could not resolve the documentary failures.

The next five-Condition panel used identical parent packets for two new arms
and retained v1 replies as a historical comparison. The panel was held apart
from the regression fixtures and had prior Benchmark v4 results.

| Arm | Qualified Graph F1 | FP removed | TP incorrectly removed | Graphs published |
| --- | ---: | ---: | ---: | ---: |
| Original v1 | 88.89% | 6 | 0 | 5/5 |
| JSON example | 81.48% | 5 | 1 | 5/5 |
| Exact-Edge | 92.31% | 7 | 0 | 5/5 |

Compared with the JSON-example arm, Exact-Edge changed three raw decisions
across two Conditions. It removed two
document-title parentage claims in B0 and preserved supported parentage in
DA000 by flagging uncertainty. Its validator rejected zero removals. All ten
new responses met their schemas, leaving the effect of the example on schema
reliability unmeasured on this panel.

## Current Run contract

The separately runnable [Evidence Recovery design](reflector-led-evidence-recovery.md)
can reuse a verified Exact-Edge v2 Run as its immutable origin.

New Runs use the Exact-Edge arm’s frozen prompt and response schema from the
diagnostic at `3c4f47fb`. A removal must echo the canonical source and target
names, relationship type and direction for its parent relationship ID, give a
documentary reason for excluding that exact relationship at the cutoff, and
quote one or more frozen Sources verbatim. Software checks the echo and each
citation before constructing the child graph. Flags still use the sparse v1
decision shape. Historical v1 Runs retain their original design version, prompt,
schema, request shape and scores when replayed.

The next comparison uses both original Parallel Discovery parents and all 35
Conditions in each Run. Qualified Graph F1 uses all 34 qualified Conditions
per Run, including unavailable graphs. Documentary corrections and graph
availability are measured separately. The comparison reuses inspected
development data and measures performance on the frozen benchmark.
