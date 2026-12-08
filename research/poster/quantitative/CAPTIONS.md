# Proposed captions and shortlist

Caption text is separate from the SVG and PNG assets. “Arm” means one retained Benchmark v4 arm. Score deltas are treatment minus control, in percentage points (pp).

## Architecture-wide quality and efficiency

| Asset | Proposed caption |
| --- | --- |
| [Grouped quality bars](architecture/quality_grouped.svg) · [Wide alternative](architecture/quality_wide.svg) | The original Hackathon Baseline leads delivered Graph F1 on the qualified cohort. Hybrid Reconciliation and Dense RAG score higher on Evidence-Adjusted F1. Dense leads that score among the common Workbench designs, with an original Q8 fail verdict. Bar fills show the lower semantic endpoint and caps show remaining possible credit. |
| [Graph F1 vs cost](architecture/graph_f1_vs_cost.svg) | Delivered Graph F1 against normalized, cache-aware provider cost for the entire graph architecture, including inherited calls. Costs cover all 35 Conditions per arm; scores cover the 34 qualified Conditions. Arrows identify known subtotals with unverified upper bounds. |
| [Evidence-Adjusted F1 vs cost](architecture/evidence_adjusted_f1_vs_cost.svg) | Evidence-Adjusted F1 alongside whole-architecture cached reference-rate costs. The two axes distinguish Evidence-aware quality from operational provider costs; research judge spend is outside this cost measure. |
| [Graph F1 vs duration](architecture/graph_f1_vs_latency.svg) | Qualified Graph F1 versus reconstructed 35-slot pipeline duration, including inherited Discovery and measured local retrieval. Durations are component reconstructions from the historical timing audit. |
| [Evidence-Adjusted F1 vs duration](architecture/evidence_adjusted_f1_vs_latency.svg) | Measured Evidence-aware quality and reconstructed operational time on the same qualified Benchmark v4 cohort. The displayed duration uses observed parallel-pair spans and excludes semantic evaluation and research replay. Incomplete clocks are marked unavailable. |
| [Compact architecture table](architecture/results.svg) | Fourteen comparable graph designs, including two supplementary Reflector studies, with equal-arm quality and provider-cost estimates. Availability is published qualified graphs across both arms; semantic Recovery scores are exact-only and therefore omitted from the canonical columns. Pipeline time is reconstructed. A dash marks an unavailable measurement; a currency lower bound is shown with ≥. |

## Parallelization and Multi-Agent Collaboration

| Asset | Proposed caption |
| --- | --- |
| [Collaboration and Reconciliation](collaboration/decomposition.svg) | Parallel Discovery distributes relationship and Evidence analysis across concurrent workers. The Reasoned and Hybrid variants use different downstream Reconciliation policies. Full-context Hybrid reaches 70.4% Proof Completion and 84.2% Evidence-Adjusted F1, versus 48.6% and 80.6% for the Hackathon Baseline. Its Graph F1 is 86.3% versus 87.1% for the original single pass. |

## Reflection

| Asset | Proposed caption |
| --- | --- |
| [Paired deltas](reflection/paired_deltas.svg) · [Matched table](reflection/matched_results.svg) | Each intervention is evaluated against its own retained control. Pruning reduced Graph F1 and publication availability. Hybrid Completeness retained Graph F1 and availability, with a proof-improvement lower bound of zero. The exact-only Recovery comparison shows no change in the displayed graph or Evidence measures. Reflector Completeness shows positive bounded Evidence deltas under its separate paired assessment, while its original documentary progression verdict remains failed. |

## Knowledge Retrieval

| Asset | Proposed caption |
| --- | --- |
| [Retrieval table](retrieval/comparison.svg) | Dense and RRF retain comparable graph scores under their own measured usage conditions. Full-context Hybrid led Proof Completion and Multi-Source Coverage among the retrieval comparison designs. Dense is the leading deployment candidate. |
| [Whole-provider savings](retrieval/whole_provider_savings.svg) | Whole-architecture provider savings relative to full-context Hybrid at the cache-aware reference rate. The equal-arm estimate weights Arms A and B equally. Negative savings indicate higher provider cost. |
| [Quality deltas](retrieval/quality_deltas.svg) | Paired Benchmark v4 deltas against full-context Hybrid. Dense leads the mean Graph F1 and Evidence-Adjusted F1 among these four designs, with lower Proof Completion and Multi-Source Coverage. Capped marks express unresolved semantic credit. |
| [Reconciliation savings](retrieval/reconciliation_savings.svg) | Dense and RRF reduce matched reconciliation input tokens by about 13%. Stage-level savings depend on observed cache splits and pricing assumptions. BM25’s complete token mean is unavailable. Cache-aware and hypothetical uncached spend estimates retain the original uncertainty. The whole-provider savings table includes inherited stages. |
| [Local and pipeline duration](retrieval/local_and_pipeline_clock.svg) | Measured local retrieval ranges from subsecond BM25 to about a minute per arm for Dense and RRF. Reconstructed pipeline duration includes inherited Discovery and Reconciliation. Full-context Hybrid does not execute a retrieval stage. |

## Live U8 application integration

| Asset | Proposed caption |
| --- | --- |
| [Paired table](live-u8/paired_comparison.svg) · [Citations and elapsed time](live-u8/citation_and_elapsed.svg) | In the successful paid 65-Source packet, Standard and Dense both recovered all six adjudicated relationships with Graph F1 of 1.00. Dense recovered 15 of 87 exact reference citations versus 6 for Standard, adding nine exact matches. It also took longer to return the private result and incurred greater provider cost. Exact match coverage is a separate outcome from formal Proof Completion. Blinded practitioner review, substantive usefulness and review effort remain unmeasured. |
| [Stage breakdown](live-u8/stage_breakdown.svg) | Observed wall-clock time to private result is 2.25 s for Standard and 22.56 s for Dense. The Dense Discovery segment uses the observed receipt span of its two concurrent workers. Other elapsed time groups local and orchestration stages that were not individually timed. |

## Goal-Driven Autonomous Benchmark Authoring

| Asset | Proposed caption |
| --- | --- |
| [Owner objective trials](authoring/objective_trials.svg) | Two retained relationship-coverage attempts illustrate the distinction between scientific admission and goal attainment. The objective-driven attempt ended before independent review. The exploratory attempt met both numerical criteria and passed admission, but independent documentary realism and utility concerns left the goal incomplete. |
| [Cohort outcomes](authoring/cohort_outcomes.svg) · [Qualification counts](authoring/qualification_counts.svg) | Across nine retained Benchmark v5 live cohorts, 16 Cases were commissioned, nine retained frozen Sources and a panel record, and two were admitted. One admission had an empty adjudicated reference. These counts describe development pilots run under different profiles. |

## Recursive Self-Improvement

| Asset | Proposed caption |
| --- | --- |
| [Fixed-roster trajectory](rsi/fixed_roster_trajectory.svg) · [Hypotheses and findings](rsi/hypotheses_and_findings.svg) | On the protected fixed development roster, the Hackathon incumbent scored 86.4% Evidence-Adjusted F1 after semantic recovery. The only completed paired candidate, a recovered R2 intervention, scored 81.3%. Both arms scored graphs in 31 of 34 Conditions. The candidate recovered B1 and X001, and lost C0 and AZ000. The hypothesis was refuted, the incumbent was retained, and R4 has no observed treatment score. |
| [Decision checkpoints](rsi/decision_checkpoints.svg) | Later live decision checkpoints show rejection, recovery and proposal feasibility checks. They opened no scientific round, produced no new candidate measurements and promoted no incumbent. The corrected proposal advances to a separate paired-evaluation gate. |

## Recommended shortlist

1. **Collaboration and Reconciliation** provides the central quality finding. Use the compact architecture table or grouped bars as an accompanying overview.
2. **Reflection paired deltas** demonstrates matched experimental controls and makes null and adverse results visible.
3. **Retrieval comparison and reconciliation savings** support the Dense deployment choice while preserving the original Q8 verdict and cost boundaries.
4. **Live U8 paired table or citations and elapsed time** anchors the integration result on held fixed Sources with direct operational evidence.
5. **Authoring objective trials and RSI trajectory** show whether the two research loops achieved their goals. The cohort and checkpoint tables provide supplemental coverage.
