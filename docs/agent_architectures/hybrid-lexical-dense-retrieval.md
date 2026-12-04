# Lexical–dense retrieval for Hybrid Reconciliation

**Design grill in progress.** Q1 is agreed and Q2 is proposed. Q3 and Q4 remain open. Implementation and live execution require separate approval.

## Research question

Can combining the existing BM25 and dense rankings preserve dense retrieval's graph quality and recover some of the published proof lost under the same documentary context budget? Dense led the three sealed architectures on qualified Graph F1, Evidence-Adjusted F1 and Evidence Support. BM25 retained slightly higher published Proof Completion and Multi-Source Coverage. The experiment tests whether their selected excerpts offer complementary proof coverage and whether that coverage carries through to published Evidence. Aggregate score differences alone cannot establish complementarity. [Sealed dense closeout](dense-vector-hybrid-reconciliation.md#benchmark-v4-research-closeout)

Use the original verified Discovery origins and frozen Sources. Compare with same-arm full-context Hybrid, BM25 and dense retrieval using both complete 35-Condition Benchmark v4 arms. Report the 34 qualified Conditions, equal-arm means and separate U8 results using the existing canonical semantic lifecycle. Preserve original Q8 against full-context Hybrid and complete the research comparison subject to integrity and authorized spending. [BM25 design and original Q8](https://github.com/alistairkung/private-client-graph/pull/265) · [Benchmark v4](../workflows/benchmark-v4.md)

## Composition boundary

Reuse the existing ordered Source intervals and both native rankers. BM25's `PassageIndex.rank` accepts a lexical term sequence, and dense ranking accepts a batch of encoded query and passage vectors. Their shared output is an ordered sequence of `RankedPassage` values. Compose at `RankedQuery` immediately before `assemble_context`. The assembler's relationship best-rank step reads origin relationships and ordered passage intervals. One combined ranked list per aligned pair can use that input as it stands, including Source-diverse round-robin and the existing single 50% documentary byte budget. [BM25 index](../../private_client_graph/research/bm25_retrieval.py#L21) · [Dense ranking](../../private_client_graph/research/dense_retrieval.py#L43) · [Shared assembly](../../private_client_graph/research/reconciliation_context.py#L22)

The typed excerpt request keeps the full verified worker packet and registered Evidence. Reuse Hybrid reconciliation, deterministic publication and the shared Workbench authorization and semantic lifecycle. The combined treatment needs its own registered binding and receipt. The historical bindings hash the query, ranking and context code, and the dense binding also hashes the existing verifier dispatch. Preserve historical verification when registering the new treatment. [Retrieved request](../../private_client_graph/research/retrieved_context_strategy.py#L105) · [BM25 binding](../../private_client_graph/research/retrieval_run.py#L27) · [Dense binding](../../private_client_graph/research/dense_run.py#L32) · [Composable architecture](composable-agent-architecture.md#context-and-deterministic-retrieval-interfaces)

## Q1 · Logical query alignment

**Agreed.** Use the existing full `QueryOrigin` as the identity of one admitted search within a Condition. An origin carries the query family, exact relationship key, worker, worker reference, finding kind, registered quotation references and attributed Source IDs. BM25 groups origins by sorted unique lexical terms and hashes those terms. Dense reconstructs the same origins' ordered endpoint names and verbatim quotations, groups them by exact rendered input, and hashes the encoding version and text. Dense uses the same initial admitted origin inventory. Preserve both ID spaces, encodings and historical query and receipt digest framing under the [BM25 design](https://github.com/alistairkung/private-client-graph/pull/265) and [dense design](dense-vector-hybrid-reconciliation.md#q2--query-encoding-and-overlength-handling). [Lexical planner and origin record](../../private_client_graph/research/reconciliation_queries.py#L17) · [Dense query projection](../../private_client_graph/research/dense_retrieval.py#L20)

1. Look up both existing backend query IDs by the full origin. Require each admitted origin to appear exactly once on each side. Reject missing, duplicated or inconsistent mappings.
2. Group by the exact pair of backend query IDs. Preserve every aligned origin, including origins across distinct worker references, query families or relationships. Order pairs by lexical ID then dense ID and preserve canonical lexical origin order within each pair. Keep these rules in a separately versioned alignment contract.
3. Rank each distinct backend query once per Condition and reuse its ranking across pairs. Each aligned pair receives exactly one ranking per backend, regardless of the number of origins. Distinct dense inputs that share a lexical query retain separate pairs. Supply the combined order through `RankedQuery` immediately before `assemble_context`. The existing relationship step takes minimum ordinal rank across lists, so repeated origins add no votes. Source-diverse selection, the documentary budget and reconciliation continue through the existing paths.

| Case | BM25 and dense alignment |
| --- | --- |
| Endpoint for Anne and Elm | BM25 terms are `anne` and `elm`. Dense sends ordered `Anne\nElm` with the approved model instruction. Both carry the same endpoint origin. |
| Documentary Finding about Anne and Elm | The registered text `Appointment subject to delivery of Deed TR‑42.` supplies lexical terms including `tr` and `42`. Dense preserves the full quotation as a new line. Both attach the same finding origin, including its `q1` and `deed` references. The finding's endpoint origin remains separate. |
| Lexical collision | `Anne replaced Rose.` and `Rose replaced Anne.` have the same lexical terms and distinct rendered dense inputs. Reuse one lexical ranking across two pairs, each with its own dense ranking and original provenance. |
| Query shared across relationships | An Anne-to-Elm `trustee_of` candidate and an Anne-to-Elm `beneficiary_of` Finding share one endpoint pair. Keep both origins so the assembler can use that list for both relationships. |

The query-only census of 58 verified packets found exact one-to-one origin coverage across the planners for all 1,685 origins. Arm A had 451 lexical queries, 460 dense queries and nine lexical groups with multiple dense inputs. Arm B had 407 lexical queries, 414 dense queries and seven such groups. Counts sum distinct queries within each Condition. [Reconciliation query fixtures](../../tests/research/test_reconciliation_queries.py#L8) · [Dense collision fixture](../../tests/research/test_dense_retrieval.py#L12)

Joining by relationship alone would collapse endpoint and finding searches before fusion. Grouping all dense inputs under one lexical query would require another dense aggregation rule and could mix unrelated origins. A new shared query planner could make the pre-encoding distinction explicit, but would expand the change into byte-bound historical code. The existing origin join identifies the same search through both approved encodings and keeps the implementation at the ranking boundary.

## Q2 · Reciprocal Rank Fusion

**Proposed.** Use one versioned, equal-weight RRF policy with a fixed rank constant of 60. Fuse the two native ordered lists for each aligned query pair. For each eligible passage, add `1/(60 + rank)` for each backend that returned it, with one-based ranks and zero for a missing match. Use one contribution per backend. Supply one ordered list per pair to the existing relationship best-rank step. Fusing after relationship aggregation would allow agreement between hits from different queries. Fusing native score values would require a separate calibration policy. [Original RRF paper](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf) · [Relationship best-rank implementation](../../private_client_graph/research/reconciliation_context.py#L47)

In any pair with at most 25 passages, even a doubly ranked passage at rank 25 in both lists scores at least `2/85 ≈ 0.02353`. The highest dense-only score is `1/61 ≈ 0.01639`. Thus every BM25 match in that pair precedes every dense-only passage. Later best-rank and budget decisions still apply across the lists. The retained U8 packets each have 72 passages. At that depth a dense rank-one result can outrank a shared result near both tails. A smaller constant such as 10 would give individual top ranks more leverage even at qualified depths. Keep 60 as the conventional baseline for agreement and assess dense-only selections, omissions and proof coverage in the evaluator. The proposal uses a single configuration for both arms. [Frozen chunker](../../private_client_graph/research/source_passages.py) · [Canonical dense scope](dense-vector-hybrid-reconciliation.md#q3--vector-ranking-and-candidate-eligibility)

The provider-free roster probe used frozen Sources and existing BM25 rankings. BM25 returned every passage in 547 of 826 qualified aligned pairs and 22 of 48 U8 pairs. No admitted pair had an empty lexical ranking in these retained inputs. Full candidate overlap establishes shared eligibility. Differences in rank, selected context and proof coverage require separate measurements.

| Input or outcome | Proposed treatment |
| --- | --- |
| Passage in both lists | Add the two reciprocal ranks. |
| Dense-only passage | Use its dense rank. Keep it eligible for the shared budget. |
| Valid empty BM25 list | RRF yields the dense order. Preserve the empty list as part of the verified result. |
| No aligned queries, an empty passage inventory, or no candidate that fits | Retain the existing `no_queries`, `no_matches` or `no_fit` disposition respectively, with the complete mandatory worker packet. |
| Duplicate interval within a list, unexpected interval, or incomplete dense coverage of the frozen passage inventory | Reject as an integrity failure. BM25 hits must be a subset of the exhaustive dense ranking. An interval shared across the lists is scored once with both contributions. Overlap handling remains in context assembly. |
| Missing, invalid or failed backend computation | Fail closed at the applicable freeze or verification boundary. Dispatch requires both verified results. |

Compute the fused score and ordering with exact rational arithmetic. Serialize the fused score as a reduced integer `[numerator, denominator]` with a positive denominator. Sort by descending exact score, then frozen Source order, start offset and end offset. After sorting, the adapter can project the value to the existing `RankedPassage.score` float for compatibility. The assembler consumes the order and Source intervals. The rational value governs the combined commitment and native score traces retain their existing hexadecimal framing. [Ranked passage contract](../../private_client_graph/research/retrieval.py#L73) · [Native ranking commitments](../../private_client_graph/research/retrieval_run.py#L136)

For one aligned pair, suppose BM25 ranks B, A and dense ranks A, B, C, D. A and B each score `123/3782 ≈ 0.03252`, followed by C at `1/63` and D at `1/64`. If A's Source interval precedes B's in frozen order, the fused order is A, B, C, D.

## Remaining grill decisions

- **Q3** will specify the combined receipt, immutable bindings and independent replay. The existing backend scores and selectors stay available for verification.
- **Q4** will specify paired reporting, evaluator-only retrieval and cost diagnostics, and provider-free acceptance. Each frozen Run uses the [existing combined approval](../workflows/benchmark-v4.md#run-and-approve-benchmark-v4) with independent graph and semantic ceilings. Run Arm A first to make compatible sealed judgments available to Arm B.
