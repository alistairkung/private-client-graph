# FTEC5660 poster section review

The editorial Flow-led A0 composition is the selected working baseline. Each section below is queued for individual review. Record an approval and its revision here before treating wording, figure selection or a claim as final. The [final A0 assembly proof and verification notes](assembly/final/README.md) are ready for pre-print review. Review work continues on [draft PR #304](https://github.com/alistairkung/private-client-graph/pull/304).

| # | Section | Assets and source of record | Decision for review |
| --- | --- | --- | --- |
| 1 | Overall composition and proportions | [Working A0 proof](design-exploration/previews/flow-led.pdf), [physical dimensions](design-exploration/README.md), [layout grid](design-exploration/layouts.json) | Retain the Flow-led three-act reading order and review print legibility, final content density and space allocated to supporting insets. |
| 2 | Title and research framing | [Provisional copy](design-exploration/flow-content.json), [design brief](design-exploration/DIRECTION.md) | Approve the title, subtitle, author names, affiliation and framing of Evidence-aware agentic research. |
| 3 | Motivation and FinTech application | [Curated UI captures](SCREENSHOTS.md), [landing direction](../../docs/design/landing-document-story.md) | Decide whether to show a Source and graph capture in print. Keep the application scope synthetic. |
| 4 | Agentic architecture | [Baseline-to-Dense SVG](diagrams/architecture/pcg-architecture.svg), [pattern mapping](PATTERN_MAPPING.md), [Agent Design catalogue](../../docs/agent_architectures/README.md) | Check the Baseline and Dense handoffs. Choose which taught patterns to label at reading distance. |
| 5 | Evaluation-driven development methodology | [Manual loop](diagrams/methodology/methodology-loop.svg), [evaluation protocol](../../benchmark_v3/EVALUATION-PROTOCOL-v1.md), [methodology captions](diagrams/methodology/README.md) | Confirm the human-led sequence, frozen comparisons and Reflection or adversarial-testing caption. |
| 6 | Benchmark construction and Evidence-aware evaluation | [Population](diagrams/methodology/benchmark-population.svg), [Case generation](diagrams/methodology/multi-agent-case-generation.svg) and [agent key](diagrams/methodology/multi-agent-case-generation-key.svg), [B1 proof](diagrams/methodology/multi-source-proof.svg), [verified figure inputs](diagrams/methodology/reference.json), [evaluation methodology](../../docs/evaluation-methodology.md) | Preserve the v4 cohort and proof counts, label the v5 qualification procedure separately, and simplify the B1 and reviewer labels for print. |
| 7 | Experimental architecture results | [Chart input](quantitative/data/quantitative.json), [architecture charts and table](quantitative/README.md#asset-index), [Reflection results](quantitative/reflection/matched_results.md), [retrieval comparison](quantitative/retrieval/comparison.md), [measurement coverage](quantitative/COVERAGE.md) | Verify selected comparisons, semantic bounds, estimated provider cost, reconstructed duration and the original Q8 failures. Choose which legends to simplify. |
| 8 | Live U8 application validation | [Successful paired results](quantitative/live-u8/paired_comparison.md), [arm outcomes](data/u8_arms.csv), [stage timings](quantitative/live-u8/stage_breakdown.svg) | Keep the revised 65-Source packet separate from the failed original Dense attempt. Label exact citation overlap and observed time to private result. |
| 9 | Goal-Driven Autonomous Benchmark Authoring | [Authoring loop](diagrams/methodology/autonomous-benchmark-authoring.svg), [cohort outcomes](quantitative/authoring/cohort_outcomes.md), [objective trials](quantitative/authoring/objective_trials.md) | Separate scientific admission from goal completion. Retain the scope of nine development cohorts and the absence of a demonstrated completed live Coordinator objective. |
| 10 | Recursive Self-Improvement | [RSI architecture](diagrams/methodology/autonomous-architecture-research.svg), [fixed-roster trajectory](quantitative/rsi/fixed_roster_trajectory.svg), [hypotheses and findings](quantitative/rsi/hypotheses_and_findings.md) | Retain the R2 refutation, the R4 inconclusive follow-on and zero promotions. Distinguish blocked attempts and pending final Evaluation from scored interventions. [Section III verification](sections/automate/README.md#recursive-self-improvement) |
| 11 | Conclusion and integrated future vision | [Future-state diagram](diagrams/methodology/integrated-future-state.svg), [proposed caption](diagrams/methodology/integrated-future-state-caption.md) | Keep integrated operation framed as proposed. Confirm protected scoring, frozen snapshots and independent human approval. |
| 12 | Headline findings | [Provisional headline copy](design-exploration/flow-content.json), [Hybrid decomposition](quantitative/collaboration/decomposition.svg), [reconciliation savings](quantitative/retrieval/reconciliation_savings.svg), [live U8 paired table](quantitative/live-u8/paired_comparison.md) | Approve the headline selection and independently check precision, denominators, comparator identities and measurement scope. |
| 13 | Final scientific verification and print preparation | [A0 proof](assembly/final/print/pcg-a0.pdf), [reproduction and typography](assembly/final/README.md), [claim-to-source manifest](assembly/final/scientific-verification.json), [model audit](assembly/final/MODEL-MAPPING.md), [preflight](assembly/final/PRINT-PREFLIGHT.md) | Digital proof verified. Review the smallest annotations on a 100% print sample and approve the final print file. |

## Standalone act review

| Act | Status | Draft and decision |
| --- | --- | --- |
| I · Build | **Provisionally approved** | [Standalone proof and source](sections/build/README.md) at 793 × 305 mm. [Editorial lanes](diagrams/architecture/pilots/README.md) is the approved diagram style. |
| II.A · Evaluation methodology | **Composition-approved · frozen** | [Standalone proof, source and space budget](sections/evaluate-methodology/README.md) at 793 × 239 mm. Approved composition at `fa3ecb34`. |
| II.B · Architecture Evolution and Experimental Results | **Narrative and layout proposed** | [Review the lineage, five interventions and consolidated comparison](sections/evaluate-results/PROPOSAL.md). The [current standalone proof and space budget](sections/evaluate-results/README.md) remains the 793 × 260 mm reference. |
| III · Automate | **Drafted · awaiting approval** | [Standalone proof, architecture figures and outcomes](sections/automate/README.md) at 793 × 173 mm. Includes the proposed protected future state. |

### Section II.A final assembly notes

- Use the compact agent key for role names and remove the duplicated labels beside the Case Generation icons. Restore a small **Parallelization · Multi-Agent Collaboration** annotation beneath the figure.
- Define **α** as the proportion of expected relationship instances with formal proof targets. Preserve the verified v4 weight of 71/113.
- Keep the population counts visually consistent with the benchmark-wide improvement statistics. Check both at actual A0 print size.
- The final loop labels **Adversarial Testing** as the feedback path to later benchmark versions and connects it to Autonomous Benchmark Authoring in II.C. The proof records the overfitting risk and frozen comparison inputs. Keep the benchmark-wide documentary gains in Section II.B or the poster headline strip.

## Open scientific measurements

- Benchmark v4 retains unresolved semantic Evidence bounds, incomplete provider usage in some comparisons and missing reconstructed clocks. The original Dense Q8 failure remains recorded.
- Live U8 is an observation on one synthetic Matter. Blinded practitioner utility, review effort and formal Proof Completion were not measured.
- Benchmark v5 development cohorts vary by protocol. Admitted Cases do not establish autonomous goal completion or held-out generalization.
- The fixed-roster RSI series has two completed paired comparisons. Round 2 was disconfirmed, and the recovered Round 4 was inconclusive and failed guardrails. The incumbent was retained. Independent final Evaluation is pending.
- The proposed integration remains untested as a combined loop. Outstanding measurements are documented for scope, with no experiments planned as part of this working baseline.
