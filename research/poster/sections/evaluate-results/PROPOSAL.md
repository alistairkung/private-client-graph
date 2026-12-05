# Section II.B · Architecture Evolution and Experimental Results

## Proposed narrative

The single-pass baseline recovered many relationships but completed fewer than half of the formal proof targets. Separating relationship and Evidence discovery improved proof coverage while losing graph quality and delivery. We then tested two responses to those results. One branch reviewed published relationships and attempted targeted repairs. The other reconciled the two workers’ findings against the Sources, then tested whether retrieved context could carry the same work at lower provider cost. Full-context Hybrid led the retrieval study on Proof Completion and Multi-Source Coverage. Dense RAG offered a deployment trade-off and failed the original progression gate.

### The five interventions

| Intervention and pattern | What evaluation exposed and what changed | Measured outcome and lesson |
| --- | --- | --- |
| **Parallel Discovery** · Parallelization and Multi-Agent Collaboration | The baseline often left formal proof incomplete. A relationship worker and an Evidence worker read the same Sources in parallel. The graph was constructed from their combined outputs. | Against the single-pass baseline, Proof Completion gained **5.63 pp**, while Graph F1 fell **15.36 pp** and delivery fell from **63/68 to 50/68**. The two designs ran afresh on the matched roster. Their comparison measures the full architecture change. The result motivated explicit review and joint reconciliation. |
| **Exact-Edge Reflector** · Reflection | Parallel Discovery’s merge could retain unsupported claims. The Reflector assessed each exact relationship and could flag or remove it using documentary support. | On the retained Discovery outputs, Graph F1 rose **5.85 pp** and Evidence-Adjusted F1 rose **6.13 pp**. Proof Completion fell **2.11 pp** and delivery fell from **50/68 to 48/68**. Better relationship filtering could coexist with weaker documentary proof. Open flags motivated targeted recovery. |
| **Evidence Recovery** · Planning and Knowledge Retrieval | Some reflected relationships remained uncertain. A bounded Source search and reassessment targeted those flags on the retained Reflector graphs. | **Two of seven flags cleared**, with **zero new Evidence attachments**. Graph and exact-only proof metrics tied the retained control. Flag resolution and new proof required separate measurements. The comparison tested a repair on the Reflector branch. |
| **Full-context Hybrid Reconciliation** · Multi-Agent Collaboration | Parallel Discovery produced separate claims and Evidence. Hybrid read the full Sources, jointly resolved eligible claims and attached verified worker quotations. | Compared with the same-arm Discovery parents, Graph F1 rose **14.48 pp**, Evidence-Adjusted F1 rose **14.89 pp** and Proof Completion rose **16.20 pp**. Delivery improved from **50/68 to 55/68**. The result established full-context Hybrid as the control for the retrieval experiments. |
| **RAG-based retrieval** · Knowledge Retrieval and Resource Aware Optimization | Full-context reconciliation can consume substantial context and provider spend. BM25, Dense RAG and lexical–dense RRF supplied retrieved passages to Hybrid while retaining its Discovery origins and publication rules. | Dense gained **0.23 pp** Evidence-Adjusted F1 and lost **1.41 pp** Proof Completion versus full context. The whole-provider estimate fell from **$0.199–$0.361 to $0.161 per arm**, while reconstructed time rose from **314 to 361 s per arm**. All three retrieval variants failed Q8. Dense remains the deployment candidate and full-context Hybrid remains the quality incumbent. |

[Architecture records](../../quantitative/architecture/results.md) · [Reflector evaluation](../../../../docs/agent_architectures/parallel-discovery-reflector.md) · [Recovery experiment](../../../../docs/agent_architectures/reflector-led-evidence-recovery.md#experimental-comparison) · [Hybrid comparison](../../../../docs/agent_architectures/hybrid-reconciliation.md#matched-benchmark-v4-comparison) · [Retrieval closeout](../../../../docs/agent_architectures/retrieval-benchmark-v4-closeout.md#progression-and-settlement)

## Proposed print layout

Keep the standalone module at **793 × 260 mm** with the existing Forest & Chalk palette, family colours and typography hierarchy.

| Region | Allocation | Content |
| --- | ---: | --- |
| Heading | 793 × 23 mm | Architecture Evolution and Experimental Results |
| Architecture lineage | 793 × 36 mm | A compact two-branch diagram with pattern labels and comparator boundaries |
| Research journey | 367 × 145 mm | Five brief paragraphs ordered by intervention, with one measured finding and one lesson per paragraph |
| Consolidated comparison | 410 × 145 mm | Six focal designs, Evidence-Adjusted F1 first, and a small separate U8 application note beneath the table |
| Documentary gains | 793 × 44 mm | Existing Benchmark v4 headline strip |
| Spacing | 3 × 4 mm vertically, 16 mm between body columns | |

The diagrams use the existing agent glyphs and shallow process nodes. The single-pass baseline and Parallel Discovery share a roster. The two branches then show which outputs the intervention retained. This makes the control distinction visible without repeating individual prompts, tool calls or intermediate validators.

```mermaid
flowchart LR
    B["Single-pass baseline"] -.->|Same frozen roster| P["Parallel Discovery"]
    P -->|"Published graph and worker Evidence"| R["Exact-Edge Reflector"]
    R -->|"Flagged relationships"| E["Evidence Recovery"]
    P -->|"Same retained worker outputs"| H["Full-context Hybrid Reconciliation"]
    H -->|"Matched context variants"| D["BM25 · Dense · Lexical–dense"]
```

### Consolidated comparison

These are the proposed rows for the print table. Graph delivery counts published graphs over the two qualified arms. Cost is the estimated whole-architecture provider cost in reference USD per arm. Evidence bounds retain unresolved semantic credit.

| Design | Evidence-Adjusted F1 | Graph F1 | Proof Completion | Multi-Source Coverage | Graphs | Cost per arm |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Hackathon Baseline | 80.56% | 87.15% | 48.59% | 32.69% | 63/68 | $0.016 |
| Parallel Discovery | 69.30% | 71.79% | 54.23% | 47.22% | 50/68 | $0.142 |
| Exact-Edge Reflector | 75.43% | 77.63% | 52.11% | 39.56% | 48/68 | $0.153 |
| Reflector + Recovery | — | 77.63% | — | — | 48/68 | $0.157 |
| Hybrid Reconciliation | 84.18% | 86.26% | 70.42% | 62.89–63.22% | 55/68 | $0.199–$0.361 |
| Dense RAG | 84.41% | 86.90% | 69.01% | 60.06% | 55/68 | $0.161 |

The Recovery row uses dashes for Evidence metrics because the comparable retained result in this export is exact-only. Its zero paired change belongs in the Recovery paragraph. The matched v4 scores use 34 qualified Conditions per arm and equal arm weighting. The baseline-to-Hybrid headline strip uses a descriptive same-roster comparison. The Reflector, Recovery, Hybrid and retrieval comparisons use the retained controls indicated in the lineage. Dense and full-context Hybrid each published 55 graphs, while Dense lost B0 in arm B and missed that arm’s Multi-Source floor. U8 remains a separate synthetic application comparison with the initial failure and unmeasured practitioner utility noted.

The archived quality and trade-off figures retain all 14 designs. The proposed print module selects six focal rows, treats BM25 and lexical–dense RRF as sibling interventions, and leaves the full charts and stage-cost comparisons in the supporting material. [Canonical numerical projection](../../quantitative/data/quantitative.json) · [Full architecture table](../../quantitative/architecture/results.md) · [Paired Reflection table](../../quantitative/reflection/matched_results.md) · [Availability, semantic bounds and cost coverage](../../quantitative/COVERAGE.md)
