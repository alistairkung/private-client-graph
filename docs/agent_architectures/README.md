# PCG Agent Design architectures

An Agent Design defines how frozen synthetic Sources become a canonical relationship graph. A Run executes one design and an Experiment groups Runs. See the [Run workflow](../workflows/agent-designs.md) and [five-metric evaluation methodology](../evaluation-methodology.md).

| Design | Stable ID | Intervention | Status |
| --- | --- | --- | --- |
| [Hackathon Baseline](hackathon-baseline.md) | `extractor-v1` | Single-pass extraction | On `main` |
| [Evidence-Focused Extraction](evidence-focused-extraction.md) | `extractor-v2` | Single-pass evidence-focused extraction | On `main` |
| [Extraction + Name Resolution](extraction-name-resolution.md) | `extractor-v1-generative-resolver` | Baseline plus generative endpoint resolution | On `main` |
| [Parallel Discovery](parallel-discovery.md) | `parallel-discovery` | Independent workers, deterministic merge | On `main` |
| [Reasoned Reconciliation](reasoned-reconciliation.md) | `reasoned-reconciliation` | LLM-generated disposition ledger | On `main` |
| [Hybrid Reconciliation](hybrid-reconciliation.md) | `hybrid-reconciliation` | LLM selects final relationships; deterministic bookkeeping | On `main` |
| [Parallel Discovery + Reflector](parallel-discovery-reflector.md) | `parallel-discovery-reflector` | Single pruning review of published deterministic graph | Implemented in open [PR #250](https://github.com/alistairkung/private-client-graph/pull/250), **not yet on `main`** |

```mermaid
flowchart TD
    S[Frozen ordered Sources] --> B[Single-pass Baseline or Evidence-Focused Extraction]
    B --> N[Optional name resolution]
    S --> W[Independent Graph and Evidence Workers]
    W --> P[Deterministic Parallel Discovery merge]
    W --> R[Reasoned LLM disposition ledger]
    W --> H[Hybrid LLM final relationship selection]
    H --> D[Deterministic candidate accounting]
    P --> F[Post-merge Reflector in PR 250]
    N --> C[Canonical graph]
    P --> C
    R --> C
    D --> C
    F --> C
    C --> E[Existing Benchmark v4 evaluation]
```

**Experimental boundaries:** Reasoned and Hybrid may admit verified worker packets even if the deterministic merge failed. The Reflector operates only on successfully published Parallel Discovery graphs. Historical pilots, full Benchmark v4 Runs and their frozen prompts, Sources, receipts and judge commitments remain distinct. Semantic evidence deltas are withheld when assessments are incomplete, have warnings or use different judge commitments.
