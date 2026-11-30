# Parallel Discovery + Reflector

[Architecture catalogue](README.md) · [Implementation PR #250](https://github.com/alistairkung/private-client-graph/pull/250)

**Status:** The implementation and standalone Workbench Agent Design exist in PR #250, which is not merged into `main` at the time of this reconciliation. The separate retained pilot and full Benchmark v4 experiment have completed.

## Architecture

```mermaid
flowchart TD
  S[Frozen Sources] --> G[Graph Worker]
  S --> E[Evidence Worker]
  G --> M[Deterministic union and canonical construction]
  E --> M
  M --> P[Successfully published parent graph]
  P --> R[One LLM Reflector critique]
  S --> R
  G --> R
  E --> R
  R --> V[Exact citation and sparse decision validation]
  V --> C[Deterministic pruning; preserved Evidence]
  C --> F[Final canonical graph]
```

The Reflector is **not built on Hybrid Reconciliation**. It reviews the canonical graph published by Parallel Discovery using the frozen Sources, worker candidates and Documentary Findings. Only successfully published parent Conditions are eligible. Its required `decisions` list may be empty; challenged parent relationship IDs take a `remove` or `unresolved` status and rationale. `remove` requires a verbatim quotation verified in its Source, whether or not discovered by the workers. `unresolved` keeps the edge and its Evidence with an inspection flag. An omitted ID means no change requested, not independent confirmation. No new relationships or edited Evidence are permitted.

Invalid responses, citations, provider failures or construction failures leave the child graph unavailable without fallback or retries. Exact quotation existence does not establish whether the removal is substantively warranted.

## Retained experimental results

The five-Condition diagnostic published **5/5** graphs, removed **3/7** false positives and preserved all **29** true positives. It was a deliberately selected development panel.

In the full Benchmark v4 comparison, mean qualified Graph F1 rose from **71.79%** in the two Parallel Discovery parents to **74.07%** with reflection. Across successfully published graphs, the Reflector removed **37 false positives and six true positives**. Three additional reflection publication failures lost nine true positives. The qualified Graph F1 scores were **80.38%** and **67.76%**, versus parent scores of **78.41%** and **65.16%**. All **364** surviving Source–quotation attachments were preserved. Eleven unresolved flags retained five correct and six incorrect edges.

All three publication failures used `documentary_rationale` instead of the required `rationale`. For four of the six erroneous removals, the model's own reasoning supported keeping the relationship. These are distinct output-schema and documentary-decision failure modes.

The revised Hybrid comparison achieved **91.08%** and **81.44%** graph F1 but has a different intervention and admission boundary. Reflection-led evidence recovery for flagged uncertainty is **future work**, not part of this one-pass design. Evaluator semantic-equivalence judgments have not been independently human-validated.
