# Dense vector retrieval for Hybrid Reconciliation

**Draft.** Q1 through Q4 are agreed. Q5 is open. Implementation and paid execution each require approval.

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

Start with deterministic sequential ONNX CPU execution, one intra-op and inter-op thread, `ORT_ENABLE_ALL` and single-threaded numeric kernels. Process passages in frozen Source and offset order and queries in dense ID order. Use separate batches of eight, right-padded to each batch's longest input, with the final partial batch in place. A warm cache may reuse a matrix for the same bound runtime, exact ordered inputs and batch layout. Independent exact verification rederives from the frozen inputs.

Before live authorization, bit-for-bit rederivation of the complete frozen roster must succeed in a fresh provider-free process on the intended Workbench runtime. Verify again through the existing pre-reservation and replay paths. An exact check includes every vector row, score, rank, span and request commitment, even when two derivations happen to render the same excerpt request. Report cross-platform numeric differences and rank compatibility as diagnostics. The bitwise requirement applies to the bound runtime. Historical inspection can verify and display sealed receipts, intervals and recorded outcomes without claiming exact rederivation or granting execution authority. [Receipt verification](../../private_client_graph/research/retrieval_run.py#L125) · [Workbench pre-reservation checks](../../private_client_graph/research/reasoned_reconciliation.py#L153) · [Research artifact authority](../adr/0010-keep-research-artifacts-authoritative.md)

Historical BM25 receipts retain their original model serialization, query and ranking digests and exact verifier. The current v1 binding hashes `uv.lock` and the verifier's source files, so shipping dense dependencies or changing shared code can make the current runtime incompatible with old Runs. Retain the original bound BM25 replay environment. Route historical exact inspection through the matching verifier. Continue to read sealed projections through their verified historical reader and identify when exact replay is unavailable. Exercise history list, detail and comparison surfaces as part of compatibility checks. [BM25 binding](../../private_client_graph/research/retrieval_run.py#L27) · [Exact historical evaluation](../../private_client_graph/research/benchmark_v4_run.py#L92) · [Sealed leaderboard reader](../../private_client_graph/workbench/architecture_baseline_api.py#L305)

If exact rederivation proves infeasible, hold the treatment before approval. Authoritative vector tables require a separately approved fallback contract. A fallback could retain one condition-scoped pooled vector table derived and sealed by the trusted encoder before approval. Bind each row to its role, exact input identity, order, dtype, dimensions, model, encoding and producing runtime. Require independently verified provenance and exact score, rank, assembly and request rederivation from those bytes. That contract would verify replay from retained vectors and disclose that embedding generation could not be rederived. Its adoption requires a separate decision.

### Provider-free replay probe

The largest Condition, U8, supplied 72 passages and 24 queries from each retained arm. Two fresh batch-eight processes reproduced the same pooled vector bytes, all 3,456 binary64 cosine scores and every query ranking on each ARM64 environment. Linux ran in the Workbench base image with networking disabled. Switching to single-item batches changed 3,168 score values on each platform, while macOS and Linux batch-eight runs differed on all 3,456 score values. The observed rankings agreed throughout. The probe checked numerical rederivation only. Complete Workbench replay and artifact substitution tests remain acceptance checks.

Before live approval, exercise changed model or tokenizer bytes under the same claimed version, a changed runtime or batch layout, swapped and missing rows, and score or rank tampering that leaves the excerpt identical. Confirm historical BM25 receipt, request and ledger verification, including the sealed leaderboard reader and separate uncertainty status for a reservation without a completion.
