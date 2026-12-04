# Benchmark v4 retrieval closeout

The manual retrieval study completed both 35-Condition arms through canonical
semantic evaluation. Equal-weight means use the 34 qualified Conditions in
each arm. The separate U8 consensus evaluation uses exact graph and citation
references. The study preserves the original matched Discovery origins,
publication rules, and Q8 criteria. Full-context Hybrid Reconciliation remains
the recommended quality incumbent. BM25, dense and lexical–dense retrieval
remain selectable research treatments.

| Qualified metric | Full context | BM25 | Dense | Lexical–dense |
| --- | ---: | ---: | ---: | ---: |
| Graph F1 | 86.26% | 85.64% | 86.90% | 86.43% |
| Evidence-Adjusted F1 | 84.18% | 83.45% | 84.41% | 84.08–84.20% |
| Evidence Support | 81.69% | 81.69% | 82.39% | 81.69% |
| Proof Completion | 70.42% | 69.72% | 69.01% | 69.01–69.72% |
| Multi-Source Coverage | 62.89–63.22% | 60.11–60.78% | 60.06% | 61.83–62.17% |

| Arm | Qualified metric | Full context | BM25 | Dense | Lexical–dense |
| --- | --- | ---: | ---: | ---: | ---: |
| A | Graph F1 | 91.08% | 91.08% | 91.51% | 91.00% |
| A | Evidence-Adjusted F1 | 88.72% | 88.98% | 88.88% | 88.36% |
| A | Evidence Support | 81.69% | 81.69% | 81.69% | 80.28% |
| A | Proof Completion | 69.01% | 70.42% | 67.61% | 66.20% |
| A | Multi-Source Coverage | 59.78% | 60.89% | 58.11% | 59.33% |
| B | Graph F1 | 81.44% | 80.21% | 82.29% | 81.87% |
| B | Evidence-Adjusted F1 | 79.64% | 77.91% | 79.94% | 79.79–80.04% |
| B | Evidence Support | 81.69% | 81.69% | 83.10% | 83.10% |
| B | Proof Completion | 71.83% | 69.01% | 70.42% | 71.83–73.24% |
| B | Multi-Source Coverage | 66.00–66.67% | 59.33–60.67% | 62.00% | 64.33–65.00% |

## Progression and settlement

- BM25 failed Q8 after a provider connection failure made A2 newly unavailable in Arm B.
- Dense failed Q8 after reconciliation rejected B0 in Arm B and Multi-Source Coverage exceeded the allowed degradation.
- Lexical–dense failed Q8 after reconciliation rejected AG001 in Arm A for a conflict with an unresolved claim and B0 in Arm B for an endpoint correction the workers had never raised. Arm B recovered X001 relative to full context and A2 relative to BM25. All four architectures preserved the exact U8 graph in both arms. Fused citation matches were 19/87 and 15/87 respectively.

Arm A has determinate headline scores. Arm B's D0 proof member M3 accounts for the
fused intervals in Evidence-Adjusted F1, Proof Completion and Multi-Source
Coverage. The only unresolved candidate for that member is a carried invalid
judgment. Historical D1 affects Full-context and BM25 Multi-Source Coverage,
and D0 also affects BM25. A separately approved historical follow-up attempted
both exact requests and both responses again failed the equivalent-occurrence
check. The current carried-failure policy leaves these pairs outside the
payable inventory. The canonical bounds stay in place and this closeout has
zero eligible semantic attempts. Other retained warnings have no headline
score effect under the existing contract.

## What the retrieved evidence covered

| Qualified targets with a complete approved route in excerpts and worker quotations | BM25 | Dense | Lexical–dense |
| --- | ---: | ---: | ---: |
| Arm A | 38/60 | 42/60 | 43/60 |
| Arm B | 38/60 | 38/60 | 37/60 |

These are evaluator-only diagnostics. The selected excerpts supply documentary
context. The mandatory worker packet supplies candidate relationships, findings
and registered quotations. Only worker quotation references are admissible for
publication, and reconciliation selects the references that support its
published graph. Evaluation then checks whether those references establish a
complete approved route. A different registered quotation can earn semantic
credit under the canonical evaluator.

Arm A R000 and DA000 illustrate the gap. The excerpts and worker packet covered
the required material for an approved route. Each published relationship still
lacked credit for one required member, whose exact Source-attributed quotation
appeared in the excerpts without a matching registered worker quotation. These
included the R000 route gained over both native contexts and DA000 alternatives
gained through fusion. The broader coverage gains in Arm A coincided with lower
published Proof Completion across the cohort.

Dense led the mean Graph F1, Evidence-Adjusted F1 and Evidence Support metrics.
Full context led published Proof Completion and Multi-Source Coverage. Fusion
recovered some Multi-Source Coverage relative to dense. The results support the
hypothesis that documentary discovery, matching and reconciliation are distinct
sources of error. They describe this development cohort. It averages only 7.59
Sources per qualified Condition and emphasizes documentary reasoning complexity.
Larger corpora may increase the opportunity for compression and make the relevant
passages harder to find.

## Efficiency and custody

Lexical–dense used 72 paid attempts and recorded usage for every attempt. The
receipt-derived expenditure was USD 0.06505, comprising USD 0.03424 for
reconciliation and USD 0.03081 for semantic assessment. Inherited Discovery is
recorded separately in the whole-pipeline accounting. Those original worker
calls were reused across the matched arms.

The equal-arm mean matched reconciliation input reduction was 12.94%. At common
tariffs with observed caches, reconciliation provider cost fell 69.68–84.04%
against full context, 71.18–83.89% against BM25, and 10.47% against dense. The
historical full-context and BM25 ranges preserve unknown usage from Arm B.
The fully uncached reconciliation scenario cost 0.73% more than dense. Observed
prompt caching depends on the execution history as well as the request.

Local timing includes tokenization and embedding, ranking, assembly and
reconstruction. Arm B pre-dispatch verification took 63.5 seconds with a peak
process size of 841 MiB. The separate execution roster replay took 63.4 seconds.
These benchmark verification passes account for research overhead in addition to
the operational requirement to embed and assemble each admitted Condition.

The approved executable revision is `325028c2fa3a620943e4d5833af3e196c65f06f8`.
Arm A Run `40d82ebd67565badb4cb4e0cff035512` uses plan digest
`05dde5831fcabc218aae7a15938c50cb58bd74d12ee761fb9cb5f6406b2c2a50`. Arm B Run
`47bfe6c1cbe1552f9576aae68dc375e6` uses
`6cd14e97ae940d2ff5f7db3547a364b8a10af8b8b3b3b03a5bc408035d1b5ce4`.
The paired report SHA-256 is
`60740cbad7c8ee10e0a741d409cb8e547470cbb841c709a4bb7a9713a5b0efc4`.
The Workbench projection SHA-256 is
`669fe037e08930a678d14f6c7519f118a7297585f1bdd61ee899acb93f233c87`.

## Workbench inspection

The Architecture baseline keeps the Hackathon Baseline, Evidence-Focused
Extraction, Name Resolution, Parallel Discovery, Reasoned Reconciliation,
full-context Hybrid and the canonical standalone Reflector pair. The three
retrieval pairs extend this same leaderboard. Hybrid + Pruning and Hybrid +
Evidence Completeness appear in the separate Hybrid Reflection study on the
same page. Other standalone Reflector-family pilots and ablations keep their
own contracts and coverage in the Run inspector. Canary results do not supply
full-cohort leaderboard rows. [Hybrid Reflection study](hybrid-child-experiments.md)

Set `PCG_BENCHMARK_V4_LEXICAL_DENSE_CHARACTERIZATION` to the owner-only lexical–dense
projection directory alongside the existing baseline, BM25 and dense settings.
The reader verifies the projection and its parent seals. The Run inspector uses
the existing exact replay and graph views. Configure
`PCG_HISTORICAL_LEXICAL_DENSE_CHECKOUT` and `PCG_HISTORICAL_LEXICAL_DENSE_PYTHON`
with the approved original checkout and interpreter for historical lexical–dense
replay. The historical process verifies the frozen binding and uses read-only
custody access. The sealed comparison remains available when that runtime is missing.

The native full-context assessment lacks the reliability policy and the native
BM25 assessment remains pending. Workbench keeps those original assessment
contracts and uses the verified sealed canonical projections for their
lexical–dense score comparisons. The dense comparison uses the compatible
native canonical reports. The sealed view supplies explicit metric intervals
and the original Q8 verdicts alongside links to the underlying Runs.
