# PCG Agent Design architectures

Each Agent Design delivers one canonical graph per successful Benchmark v4
Condition. The [Workbench workflow](../workflows/agent-designs.md) lists the
selectable designs and the shared approval sequence. The
[Composable Agent Architecture](composable-agent-architecture.md) describes the
shared execution contracts, supported capability compositions and context and
retrieval interfaces.

| Agent Design | Architecture |
| --- | --- |
| Hackathon Baseline | [Single-pass extraction and deterministic graph construction](hackathon-baseline.md) |
| Evidence-Focused Extraction | [Evidence-focused extraction and provider-free replay](evidence-focused-extraction.md) |
| Extraction + Name Resolution | [Retained extraction and bounded endpoint resolution](extraction-name-resolution.md) |
| Parallel Discovery | [Independent workers and deterministic merge](parallel-discovery.md) |
| Reasoned Reconciliation | [Retained workers and one-pass adjudication](reasoned-reconciliation.md) |
| Hybrid Reconciliation | [Retained workers and final supported relationships](hybrid-reconciliation.md) |
| BM25 Hybrid Reconciliation | [Lexical passage retrieval and Q8](https://github.com/alistairkung/private-client-graph/pull/265) |
| Dense Hybrid Reconciliation | [Dense passage retrieval and replay](dense-vector-hybrid-reconciliation.md) |
| Lexical–Dense Hybrid Reconciliation | [Aligned native ranks and reciprocal rank fusion](hybrid-lexical-dense-retrieval.md) |
| Parallel Discovery + Reflector | [One-pass documentary pruning and the Exact-Edge iteration](parallel-discovery-reflector.md) |
| Parallel Discovery + Reflector + Evidence Completeness | [Additive Evidence with shared Source search](evidence-reflector-completeness.md) |
| Parallel Discovery + Reflector + Evidence Recovery | [Targeted investigation of unresolved flags](reflector-led-evidence-recovery.md) |

The Reflector’s [no-echo ablation](reflector-no-echo-ablation.md) is a separate
paired pilot within the same Agent Design.

The [Benchmark v4 retrieval closeout](retrieval-benchmark-v4-closeout.md) records
the canonical comparison and progression verdicts. Full-context Hybrid
Reconciliation remains the recommended quality incumbent. The three retrieval
designs remain selectable in Workbench for research.

```mermaid
flowchart TD
    S[Frozen ordered Sources] --> W[Independent Graph and Evidence Workers]
    W --> P[Parallel Discovery: deterministic merge]
    W --> R[Reasoned Reconciliation: LLM disposition ledger]
    W --> H[Hybrid Reconciliation: LLM selects supported relationships]
    H --> D[Deterministic candidate accounting]
    P --> G[Canonical graph validation and construction]
    R --> G
    D --> G
    G --> E[Unified PCG Evaluation]
    G --> F[Exact-Edge Reflector]
    F --> O[Published reflected graph]
    O --> E
    O --> I[Plan, scan frozen Sources, reassess flagged relationships]
    I --> E
    O --> C[Completeness planning, shared search and Evidence selection]
    C --> A[Atomic additive Evidence publication]
    A --> E
```

Both reconciliation designs can use the same sealed worker outputs from a
completed Parallel Discovery Run. Each child commits its own reconciliation
contract and accounts for its own provider calls.
