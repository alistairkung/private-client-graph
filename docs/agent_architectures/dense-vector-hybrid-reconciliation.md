# Dense vector retrieval for Hybrid Reconciliation

**Design agreed.** Q1 through Q6 are agreed. Implementation and provider-free verification are authorized. Live execution requires separate approval of the frozen Runs.

## Research question

Can dense retrieval recover more useful documentary context than BM25 at the same supplementary context budget while preserving the graph and Evidence quality of Hybrid Reconciliation? Use both retained Benchmark v4 arms, the frozen Sources and the verified Discovery origins. Compare with the same-arm full-context Hybrid control and the completed BM25 treatment. Keep all 35 Conditions in each arm and report U8 separately. The original BM25 Q8 verdict remains failed after Arm B lost a published Condition to a provider connection error.

Carry forward the [approved BM25 design](https://github.com/alistairkung/private-client-graph/pull/265) and its [merged implementation](https://github.com/alistairkung/private-client-graph/pull/267) for chunking, query families and origins, the complete worker packet and registered Evidence, Source spans, rank fusion, context assembly, the 50% documentary supplement, the typed excerpt request and Hybrid publication. The existing [canonical Benchmark v4 lifecycle](../workflows/benchmark-v4.md#run-and-approve-benchmark-v4) supplies one approval with independent graph and semantic attempt and dollar ceilings.

The [query planner](../../private_client_graph/research/reconciliation_queries.py) currently discards the ordered query text after deriving each lexical term set. The [context strategy](../../private_client_graph/research/retrieved_context_strategy.py) supplies those term sets to the ranker and passes the resulting ordered Source intervals to the existing assembler. The dense path requires its own encoding and [trusted runtime binding](../../private_client_graph/research/retrieval_run.py). BM25 query IDs, receipt formats and replay commitments remain authoritative for historical Runs.

## Q1 · Single CPU model and runtime

**Agreed.** Use `BAAI/bge-small-en-v1.5`, MIT licensed, at revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. Use the publisher's FP32 ONNX graph, with 384 output dimensions and a 512-token input limit. This is the only embedding model in the Benchmark v4 treatment. Rank exact cosine similarity over all passage vectors with a local in-memory matrix under Q3. [Pinned snapshot](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a)

| Runtime asset | SHA-256 of acquired bytes |
| --- | --- |
| `onnx/model.onnx` | `828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35` |
| `tokenizer.json` | `d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66` |

Acquire both files from the immutable revision, verify their digests before opening them for inference and use verified local copies at runtime. Use the CPU execution provider with ONNX Runtime `1.23.2`, Tokenizers `0.22.2` and the existing NumPy `2.4.6` pin on Python 3.11. Bind the resolved lock and wheel hashes, CPU platform and runtime settings. Freeze padding, stable batching, thread counts and deterministic compute configuration before execution. The runtime reads the model graph and tokenizer data locally. Pool the last hidden state at the first token (`[CLS]`) and apply L2 normalization as specified in the publisher's reference. [Pooling configuration](https://huggingface.co/BAAI/bge-small-en-v1.5/blob/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/1_Pooling/config.json) · [Reference encoding](https://huggingface.co/BAAI/bge-small-en-v1.5#using-huggingface-transformers)

Before dispatch, verify the model and tokenizer digests, reference tokenization, pooling and normalization parity, exact ranking rederivation under the bound runtime and provider-free offline replay. Exact replay must verify the ranking, selected intervals, assembled context and rendered request against their commitments. Cross-platform numerical checks and historical artifact inspection exercise different guarantees from execution admission.

### Provider-free design checks

- The acquired ONNX graph and tokenizer matched both SHA-256 commitments. The three proposed direct dependency pins resolved with the same package versions on macOS ARM64 and Linux ARM64. The probe used sequential CPU execution, deterministic compute, right padding and one intra-op and inter-op thread.
- On three synthetic queries and six passages, the pinned publisher weights in the CPU PyTorch reference gave identical token inputs and fixture ranks. After first-token pooling and L2 normalization, the maximum absolute embedding difference was `4.47e-7`. The maximum cosine difference was `3.07e-7`.
- Two fresh processes reproduced the exact vector and score bytes and ranks within each tested environment. The Linux ARM64 container ran with networking disabled. macOS and Linux agreed on the fixture ranks and differed in the numeric bytes. The maximum cross-platform cosine difference was `1.44e-7`. Workbench receipt and request replay remain implementation acceptance checks.

## Q2 · Query encoding and overlength handling

**Agreed.** Version the encoding as `bge-documentary-encoding-v1`. Derive dense text from the same admitted origins and ordered parts that currently enter lexical normalization. An endpoint query contains the two name strings in Hybrid relationship-key order. The finding query contains those names plus the verbatim text of each distinct registered quotation in the existing sorted quotation-reference order. Join the parts with one line feed and prepend `Represent this sentence for searching relevant passages: `. A passage uses the original Source slice with an empty prefix. Reference strings present in those bodies remain in the text. Source IDs, titles, relationship types, finding kinds and worker identifiers add no encoded text.

Group dense queries by exact rendered input and retain every origin, including origins shared across relationship keys. Use the existing canonical research digest over the ordered pair of encoding version and exact rendered input for the dense query ID. Keep the legacy `DocumentaryQuery` projection and digest framing. The BM25 query ID remains the digest of its sorted lexical term set.

Preflight the complete set of passages and queries before authorization. Count tokens with truncation disabled, including the query instruction and special tokens. A count over 512 blocks the treatment freeze with a complete inventory of affected Condition and input identifiers and token counts. Only inputs that fit are eligible for the agreed full-text encoding. Truncation, query splitting and embedding-only passage windowing would require a new treatment.

A tokenizer-only check over verified retained inputs found a maximum of 388 tokens across 351 frozen passages. Arm A had 460 unique dense queries from 30 packets and a maximum of 265 tokens. Arm B had 414 unique queries from 28 packets and a maximum of 268 tokens. All 1,685 origins were retained. Across the two arms, 16 lexical query groups contained multiple distinct rendered dense inputs. Every input fit the proposed limit. Synthetic boundary probes produced counts of exactly 512 and 513 on both the query and passage sides. The check used frozen Sources and the verified worker packet only.

### Required regression coverage

- Accept exactly 512 tokens and reject 513 for both passages and queries. Count the query instruction and special tokens and verify that preflight reports every overlength input before authorization.
- Keep distinct dense texts separate when their normalized BM25 term set and historical BM25 query ID coincide.
- On exact dense deduplication, retain every endpoint and finding origin, including different relationship keys, workers, registered quotations and Source references.
- Verify deterministic dense query IDs and orders across repeated derivation. Bind the encoding version and exact rendered input and preserve the historical BM25 projection and digest framing.

## Q3 · Vector ranking and candidate eligibility

**Agreed.** Build one local matrix per frozen Condition, with one vector for every existing Source interval in frozen Source and offset order. Encode each distinct dense query once. Promote the 384 pooled FP32 values to binary64 for L2 normalization and exhaustive NumPy dot-product scoring of the unit vectors. Verify shape, finite values, nonzero norm and unique interval membership. An invalid embedding or score is a retrieval integrity error.

Emit every valid passage for each valid query in descending finite cosine score order. Break exact ties by frozen Source order, then ascending start and end offsets. Bind the full ordered ranking and each native binary64 score using the existing hexadecimal score framing. The dense ranking has no top-K or score cutoff. Historical BM25 ranking and replay keep their original contracts. The existing relationship best-rank fusion, Source-diverse round-robin assembly and 50% wire-byte allowance decide which candidates enter the request.

| Candidate policy | Trade-off |
| --- | --- |
| Full ranking | Gives the assembler smaller or different-Source fallbacks after budget, coverage or Source-diversity rejections. Weak matches can consume a turn and fill available bytes. |
| Fixed top K | Limits the weak tail and creates a second cap whose effective depth varies with Condition size. A fitting passage can fall just below the cap while all higher-ranked passages are oversized, already covered or deferred. |
| Cosine threshold | Can abstain on a weak query with a calibrated cutoff. BGE recommends application-specific calibration, and an uncalibrated cutoff can hide useful passages or create empty results. |

The frozen arms support full ranking as the baseline. Offline rederivation matched the query, ranking, assembly and context digests for all 58 BM25 Conditions with verified worker packets. In the qualified subset BM25 admitted 5,832 of 6,661 query–passage pairs (87.6%), and 538 of 810 queries ranked every passage in their Condition. None of the 858 qualified or U8 queries returned zero matches. Across both scopes, 17 of 245 BM25 span admissions came from beyond the selecting relationship's best per-query rank of five. The deepest such qualified admission was at rank 11. The largest corpus contained 25 qualified passages per Condition and 72 for U8. These observations describe eligibility and assembly, independent of judged relevance. [BM25 ranker](../../private_client_graph/research/bm25_retrieval.py) · [Fusion and assembly](../../private_client_graph/research/reconciliation_context.py) · [BGE score calibration](https://huggingface.co/BAAI/bge-small-en-v1.5/blob/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/README.md#frequently-asked-questions)

Preserve the existing empty outcomes. A valid query with an empty corpus yields `no_matches`. A valid nonempty ranking can yield `no_fit` when assembly selects no excerpt. A plan with no queries yields `no_queries`. Report candidate volume, selection depth, budget occupancy, empty dispositions and relationship coverage from actual assembly admissions. With full rankings, a selected chunk appears in every query's candidate list, so candidate overlap with selected excerpts measures inventory membership. Use evaluator-only proof coverage and rank diagnostics to assess relevance. [Receipt dispositions](../../private_client_graph/research/retrieval_run.py) · [Existing diagnostics](../../private_client_graph/research/retrieval_diagnostics.py)

## Q4 · Embedding custody and replay

**Agreed.** Keep compact, versioned dense receipts and require exact rederivation in the bound CPU runtime. Retain verified model and tokenizer assets and the reproducible runtime once per commitment. Rebuild vectors and rankings from the verified Source and worker artifacts. Keep vector matrices and detailed rankings ephemeral.

| Commitment | Contents |
| --- | --- |
| Run binding | Trusted Agent Design and retrieval operation, executable code, model repository and revision, model and tokenizer file hashes, dependency lock and wheel hashes, Python and native runtime build, platform and effective CPU profile. Bind inference provider, graph optimization, thread controls, ordered input partition, padding, pooling, precision, normalization, scoring, candidate eligibility, tie-break, assembly and request versions. Resolve executable authority through trusted registration. |
| Condition receipt | Existing Run and Condition identifiers, ordered Source and worker-packet digests, the query-plan digest covering every origin, the preflight disposition, selected half-open Source intervals and budget counts. Add one framed digest of ordered query and passage input identities and their pooled `384`-dimensional FP32 rows in little-endian row-major order. Retain independent digests of the complete ordered binary64 rankings, assembly, typed context and exact reconciliation request with its rendered messages. |
| Plan and attempt ledger | Bind the receipt to the frozen plan and the receipt and request digests to each reservation. Verify task ledger reservation, local start and sealed completion independently. A runtime or derivation mismatch stops admission before another reservation. |

Start with deterministic sequential ONNX CPU execution, one intra-op and inter-op thread, `ORT_ENABLE_ALL` and single-threaded numeric kernels. Process passages in frozen Source and offset order and queries in dense ID order. Use separate batches of eight, right-padded to each batch's longest input, with the final partial batch in place. Independent exact verification rederives from the frozen inputs using the Condition-local matrix lifetime in Q5.

Before live authorization, bit-for-bit rederivation of the complete frozen roster must succeed in a fresh provider-free process on the intended Workbench runtime. Verify again through the existing pre-reservation and replay paths. An exact check includes every vector row, score, rank, span and request commitment, even when two derivations happen to render the same excerpt request. Report cross-platform numeric differences and rank compatibility as diagnostics. The bitwise requirement applies to the bound runtime. Historical inspection can verify and display sealed receipts, intervals and recorded outcomes without claiming exact rederivation or granting execution authority. [Receipt verification](../../private_client_graph/research/retrieval_run.py#L125) · [Workbench pre-reservation checks](../../private_client_graph/research/reasoned_reconciliation.py#L153) · [Research artifact authority](../adr/0010-keep-research-artifacts-authoritative.md)

Historical BM25 receipts retain their original model serialization, query and ranking digests and exact verifier. The current v1 binding hashes `uv.lock` and the verifier's source files, so shipping dense dependencies or changing shared code can make the current runtime incompatible with old Runs. Retain the original bound BM25 replay environment. Route historical exact inspection through the matching verifier. Continue to read sealed projections through their verified historical reader and identify when exact replay is unavailable. Exercise history list, detail and comparison surfaces as part of compatibility checks. [BM25 binding](../../private_client_graph/research/retrieval_run.py#L27) · [Exact historical evaluation](../../private_client_graph/research/benchmark_v4_run.py#L92) · [Sealed leaderboard reader](../../private_client_graph/workbench/architecture_baseline_api.py#L305)

If exact rederivation proves infeasible, hold the treatment before approval. Authoritative vector tables require a separately approved fallback contract. A fallback could retain one condition-scoped pooled vector table derived and sealed by the trusted encoder before approval. Bind each row to its role, exact input identity, order, dtype, dimensions, model, encoding and producing runtime. Require independently verified provenance and exact score, rank, assembly and request rederivation from those bytes. That contract would verify replay from retained vectors and disclose that embedding generation could not be rederived. Its adoption requires a separate decision.

### Provider-free replay probe

The largest Condition, U8, supplied 72 passages and 24 queries from each retained arm. Two fresh batch-eight processes reproduced the same pooled vector bytes, all 3,456 binary64 cosine scores and every query ranking on each ARM64 environment. Linux ran in the Workbench base image with networking disabled. Switching to single-item batches changed 3,168 score values on each platform, while macOS and Linux batch-eight runs differed on all 3,456 score values. The observed rankings agreed throughout. The probe checked numerical rederivation only. Complete Workbench replay and artifact substitution tests remain acceptance checks.

Before live approval, exercise changed model or tokenizer bytes under the same claimed version, a changed runtime or batch layout, swapped and missing rows, and score or rank tampering that leaves the excerpt identical. Confirm historical BM25 receipt, request and ledger verification, including the sealed leaderboard reader and separate uncertainty status for a reservation without a completion.

## Q5 · Local overhead, index reuse and provider cost

**Agreed.** Use one verified encoder session per Workbench process that performs dense retrieval and one fresh passage matrix per Condition derivation. All queries in that derivation share the matrix. The matrix lifetime ends with the derivation and each independent verification boundary rebuilds it. Each arm runs with its own measured lifecycle. Measure a resident-matrix scenario that uses the identical runtime, ordered inputs and batch layout as a separate provider-free diagnostic for possible future reuse.

| Measurement | Report |
| --- | --- |
| Fresh process and warm session | Time local asset hashing, tokenizer and ONNX session load, and first inference separately. Report warm repeated derivations under the same settings. Record process peak RSS where practical, hardware and runtime identity, sample counts and the tested batch layout. Fresh-process timing does not control the OS file cache. |
| Per-Condition local retrieval | Report passage and query preparation and encoding separately, then exact scoring and sorting, context assembly and request construction. Report wall time and actual matrix builds or reuse. Break out each arm's qualified cohort and U8. |
| Workbench phases | Count and time the actual derivations in preview, freeze, the independent pre-authorization replay, execution verification and any replay that prepares semantic evaluation. Separate research integrity, authorization and replay overhead from the single operational retrieval and request-building path. Report standalone inspection separately. Keep timing observations outside authoritative receipts and provider accounting. |
| Provider and whole pipeline | Reuse canonical receipt accounting. Show documentary bytes and rendered request bytes, then actual reconciliation input, cached and output tokens, cache-aware provider cost and a matched uncached estimate at the same frozen reference rates. Preserve failed or uncertain reservations and unknown usage bounds. Show inherited Discovery, incremental reconciliation, new judge spend and whole-pipeline totals separately. Keep local elapsed time and memory separate from provider dollars, and report the extra retrieval and verification time alongside the existing pipeline time estimate. |

Workbench currently groups chunking and index creation, query planning and ranking, and assembly with fit checks. It saves the first per-Condition sample before an admitted attempt. Preview and freeze derive the roster, and verification and replay can derive it again. The saved sample measures a pre-reservation derivation. The canonical `full_pipeline_seconds` composition covers provider and graph stages separately from retrieval sidecars. Timing only a warm in-memory rank call would miss most of the dense work. A cross-phase matrix cache could save encoder work and would add lifetime, invalidation and exact-replay constraints. Start with session reuse and Condition-local matrices so the measured report includes every required independent derivation. [Strategy clocks](../../private_client_graph/research/retrieved_context_strategy.py#L51) · [Planning](../../private_client_graph/workbench/run_planning.py#L32) · [Live timing sidecar](../../private_client_graph/research/reasoned_reconciliation.py#L153) · [Canonical accounting](../../private_client_graph/research/benchmark_v4_operations.py#L51)

### Provider-free U8 timing probe

One network-disabled Linux ARM64 Workbench base-image process used the agreed single-threaded runtime and eight-input batching. Artifact hashing took 0.14 s and ONNX session creation took 0.16 s. Across three complete encode-and-rank passes, the 72 passages took 7.63–8.09 s to encode, and each arm's 24 queries took 1.49–2.06 s. Exhaustive cosine scoring and sorting took 0.2–1.2 ms. Peak process RSS was about 450 MiB. The same-process resident-passage-matrix diagnostic took 1.70 s for Arm A query preparation, encoding and ranking. The probe excluded Workbench context assembly, ledger operations and complete roster overhead. These measurements describe the largest retained Condition on one runtime.

## Q6 · Paired evaluation and combined authorization

**Agreed.** Complete two matched Benchmark v4 dense Runs using the existing canonical semantic lifecycle. Use one combined Workbench approval against each frozen Run, with separately enforced graph and semantic attempt and USD ceilings under the shared task ledger. Run Arm A before Arm B so compatible sealed judgments from A can be discovered when B's assessment is frozen. Report reuse and charge attribution by arm.

| Arm | Verified Discovery origin | Full-context Hybrid control | BM25 Hybrid comparator | Maximum new graph slots |
| --- | --- | --- | --- | ---: |
| A | `ac9955fac27b5e5ca243d4daffe37579` | `e30d7cfcddec51fd8e70fcbc65b187c1` | `9becc9f805c55108b1fd64d213c59d63` | 30 |
| B | `0b0fbbcfd36d597e9979df9a9dd21f79` | `b350f8f8012a5ff887e3aa55f7a484c2` | `6e4905f708635aa485a2c210469fd63e` | 28 |

Preserve all 35 Conditions per arm, the Source order and digests, verified Discovery lineage and Hybrid model settings. Freeze the eligible reconciliation slot inventory and exact requests, with a single attempt per eligible Condition and zero new Discovery calls. Keep unavailable Conditions in their original denominators and record publication and availability transitions. Capture the returned reconciliation model and provider fingerprint where supplied. A confirmed serving-model change makes the context-only interpretation inconclusive and calls for a separate control decision.

Use the canonical qualified cohort of 34 Conditions, 71 formal Evidence targets and 30 Multi-Source targets. Report Qualified Graph F1, Evidence-Adjusted F1, Evidence Support, Proof Completion and Multi-Source Coverage with canonical unresolved bounds. Report U8 graph, publication and exact reference-citation overlap separately. Show same-arm differences against both sealed comparators and the equal-weight mean of the two arms. Add the context and cost measurements from Q5. Evaluator-only diagnostics compare selected excerpt, worker Evidence and union coverage of proof members and complete alternative routes. Inspect aliases, contradictions, cross-Source proof members and complementary context when supported by evaluator annotations. Retrieval sees the verified worker packet and Sources only.

The sealed semantic follow-up still reports the same equal-arm scores and Multi-Source Coverage bounds. It adds one Arm B BM25 judge reservation without changing a score bound.

| Qualified metric | Full-context Hybrid | BM25 Hybrid |
| --- | ---: | ---: |
| Graph F1 | 86.26% | 85.64% |
| Evidence-Adjusted F1 | 84.18% | 83.45% |
| Evidence Support | 81.69% | 81.69% |
| Proof Completion | 70.42% | 69.72% |
| Multi-Source Coverage | 62.89–63.22% | 60.11–60.78% |

Apply [original BM25 Q8](https://github.com/alistairkung/private-client-graph/pull/265) unchanged against full-context Hybrid. The direct BM25 comparison characterizes the retrieval difference. Its original failed Q8 verdict remains in the report with the provider connection failure as the cause of the availability breach.

| Q8 gate | Existing requirement |
| --- | --- |
| Integrity, availability and U8 | Zero integrity breaches, retrieval-only Evidence publications or newly unavailable Conditions where the same-arm full-context control published. Both U8 graphs match their exact controls. |
| Per-arm quality floors | Drops of at most 2 percentage points each for Qualified Graph F1, Evidence-Adjusted F1 and Evidence Support. Drops of at most 3 points each for Proof Completion and Multi-Source Coverage. |
| Incremental provider savings | At least 10% lower matched reconciliation input tokens and at least 10% lower normalized cache-aware reconciliation cost, using the equal-weight mean of each arm's relative reduction. Normalized cache-aware reconciliation cost is no higher in either arm. |

Use unrounded values and conservative bounds for progression. A hard breach or an optimistic endpoint below a floor fails. A range spanning a gate, missing matched usage or unconfirmed model compatibility keeps that gate inconclusive. Report whole-pipeline effects separately. Complete both arms for characterization regardless of the quality or savings verdict, subject to integrity, spending authority and the existing operational stop rules. [Progression implementation](../../private_client_graph/research/retrieval_progression.py)

### One combined approval per Run

- Use `pcg-semantic-evidence-pair-v2`, `semantic-evidence-reliability-v1` and the sealed leaderboard comparison prompt SHA-256 `cc36c5937a6a77dfe17d7b28e4f05771998e25f69bd4733e407e72959c1a5f1b`. Use the registered judge settings and freeze compatible owner-only donor roots. The two retained comparator arms use the same registered judge contract. [Benchmark lifecycle](../workflows/benchmark-v4.md#run-and-approve-benchmark-v4)
- After provider-free freeze and exact roster verification, present the immutable Run digest, graph slots and peak USD bound, explicitly selected judge attempt allowance and peak USD bound, and shared task headroom. Before live approval, review those exact figures and a realistic expenditure estimate informed by the retained reconciliation usage and compatible sealed judgment reuse. The stage bounds come from the existing provider-context and output limits and frozen peak rates. The approved graph and judge limits remain independent under one grant. At the checked-in peak rates, selecting the Workbench default of 192 judge slots per arm together with all 58 graph slots would bound 442 attempts at about USD 554.23. Review the intended judge allowances and resulting bounds explicitly for both frozen Runs. [Approval](../../private_client_graph/workbench/approval.py#L15) · [Stage ceilings](../../private_client_graph/research/live_accounting.py#L140)
- After terminal graph publication, use the canonical exact Evidence pass and automatically reuse compatible sealed positive and negative pair judgments. Carry compatible sealed failures as unresolved under the existing policy. Derive, validate and freeze the entire novel inventory before dispatch. Surface individually over-envelope requests as unresolved. An insufficient allowance holds the whole payable inventory and reports the required attempts and USD. Keep graphs, bounds and assessment status inspectable. A separately authorized overflow may assess the same held inventory using the existing path. [Pair reuse and inventory](../../private_client_graph/research/semantic_evidence/assessment.py#L118) · [Assessment verification](../../private_client_graph/research/semantic_evidence/assessment.py#L519)
- Preserve explicit graph and evaluation completion status, including holds and unresolved bounds. Treat a held or interrupted assessment as incomplete. Publish paired canonical deltas when the existing compatibility and completion checks permit them. Keep the sealed comparator identities and score bounds. [Comparison contract](../../private_client_graph/research/semantic_evidence/comparison.py#L12)

### Expected implementation and verification scope

Register one dense Agent Design, its versioned encoder and ranked-passage operation, exact freeze and replay binding, and timing observations. Reuse the existing excerpt assembly, reconciliation, publication, task ledger and canonical evaluator. Extend the existing Workbench pairing to recognize the two dense-to-control comparisons on the same verified origin. Only evaluator-side diagnostics can read benchmark answers or approved proof routes.

Before any live review, exercise both full rosters with substituted providers. Verify exact dense rederivation and BM25 historical replay, request and Evidence authority, independent graph and judge limits, positive and negative donor reuse, all-or-nothing over-budget holds, interruption handling, canonical bounds and completion display. Verify the paired reports against the original Q8 gates and sealed comparators. Provider-free implementation and verification precede a separate live authorization review.

## Benchmark v4 research closeout

Dense Hybrid Reconciliation remains selectable for research. Full-context Hybrid Reconciliation remains the recommended quality incumbent. The implementation was accepted after independent review. The experimental treatment **failed Q8** under the original criteria.

Arm B lost B0, which both controls published. The provider returned a response and validation rejected an endpoint correction that the retained workers had never raised. Arm B Multi-Source Coverage fell from 66.00–66.67% under full-context Hybrid to 62.00%, a 4.00–4.67 percentage-point decline against the 3-point tolerance. Dense recovered X001 relative to full context and A2 relative to BM25. The prior BM25 Q8 failure remains attributed to the provider connection failure at A2.

The table retains all 34 qualified Conditions per arm. Equal-arm rows use arithmetic means, with lower and upper bounds averaged separately. U8 uses its separate reference and stays outside these metrics.

| Arm | Architecture | Graph F1 | Evidence-Adjusted F1 | Evidence Support | Proof Completion | Multi-Source Coverage |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A | Dense | 91.51% | 88.88% | 81.69% | 67.61% | 58.11% |
| A | Full-context Hybrid | 91.08% | 88.72% | 81.69% | 69.01% | 59.78% |
| A | BM25 | 91.08% | 88.98% | 81.69% | 70.42% | 60.89% |
| B | Dense | 82.29% | 79.94% | 83.10% | 70.42% | 62.00% |
| B | Full-context Hybrid | 81.44% | 79.64% | 81.69% | 71.83% | 66.00–66.67% |
| B | BM25 | 80.21% | 77.91% | 81.69% | 69.01% | 59.33–60.67% |
| Equal-arm mean | **Dense** | **86.90%** | **84.41%** | **82.39%** | 69.01% | 60.06% |
| Equal-arm mean | Full-context Hybrid | 86.26% | 84.18% | 81.69% | **70.42%** | **62.89–63.22%** |
| Equal-arm mean | BM25 | 85.64% | 83.45% | 81.69% | 69.72% | 60.11–60.78% |

Dense led the three architectures in mean Graph F1, Evidence-Adjusted F1 and Evidence Support. Both dense U8 graphs were exact. Citation overlap was 17/87 in Arm A and 15/87 in Arm B, equal to full-context Hybrid. BM25 matched 18/87 and 16/87 respectively.

Matched reconciliation input tokens fell 12.61% in Arm A and 13.30% in Arm B relative to full context, for an equal-arm saving of 12.96%. Normalized cache-aware reconciliation costs were 66.19–81.88% lower. At uncached rates, the reduction was 10.20–47.18%. The cost ranges retain the unknown historical Arm B control usage. The cache-aware result reflects observed prompt caching. These savings apply to reconciliation-stage provider usage. Local embedding and exact replay have their own time costs. Full-pipeline accounting includes inherited Discovery separately. The study incurred 68 new paid attempts and USD 0.05187 at receipt-derived rates.

Evaluator-only coverage distinguishes the documentary material in retrieved excerpts, the exact quotations registered by the Discovery workers, and the Evidence reconciliation ultimately published. In Arm A, dense excerpts covered a complete route for 36 of 60 measured proof targets, compared with 31 for BM25. Adding registered worker quotations raised those counts to 42 and 38. In Arm B, the combined material covered 38 of 60 in both designs. Mean published Proof Completion nevertheless fell to 69.01% for dense, compared with 70.42% for full context and 69.72% for BM25. The difference between available proof and published proof is a research finding in this cohort.

The qualified cohort averaged 7.59 Sources per Condition. Larger-corpus benefits remain a hypothesis. The shared ranking-to-assembly boundary gives a later lexical–dense experiment a place to combine ranks. Such a treatment would need its own operation and receipt, explicit alignment of query origins across the two encodings, and a committed fusion and tie-break rule. Exact historical replay remains tied to the original bound verifier and runtime.

Provider-free replay reproduced the canonical results and Q8 verdict from the two retained Workbench Runs. The paired report SHA-256 is `91b7235f8de9122b56c7f8f016bd17f13a3e26141d1d07afc25f5996ca176bea`. The owner-only Workbench custody holds the exact Runs, receipts, semantic plans and checksum manifests.
