# Dense vector retrieval for Hybrid Reconciliation

**Draft.** Q1 is agreed. Q2 is open. Implementation and paid execution each require approval.

## Research question

Can dense retrieval recover more useful documentary context than BM25 at the same supplementary context budget while preserving the graph and Evidence quality of Hybrid Reconciliation? Use both retained Benchmark v4 arms, the frozen Sources and the verified Discovery origins. Compare with the same-arm full-context Hybrid control and the completed BM25 treatment. Keep all 35 Conditions in each arm and report U8 separately. The original BM25 Q8 verdict remains failed after Arm B lost a published Condition to a provider connection error.

Carry forward the [approved BM25 design](https://github.com/alistairkung/private-client-graph/pull/265) and its [merged implementation](https://github.com/alistairkung/private-client-graph/pull/267) for chunking, query families and origins, the complete worker packet and registered Evidence, Source spans, rank fusion, context assembly, the 50% documentary supplement, the typed excerpt request and Hybrid publication. The existing [canonical Benchmark v4 lifecycle](../workflows/benchmark-v4.md#run-and-approve-benchmark-v4) supplies one approval with independent graph and semantic attempt and dollar ceilings.

The [query planner](../../private_client_graph/research/reconciliation_queries.py) currently discards the ordered query text after deriving each lexical term set. The [context strategy](../../private_client_graph/research/retrieved_context_strategy.py) supplies those term sets to the ranker and passes the resulting ordered Source intervals to the existing assembler. The dense path requires its own encoding and [trusted runtime binding](../../private_client_graph/research/retrieval_run.py). BM25 query IDs, receipt formats and replay commitments remain authoritative for historical Runs.

## Q1 · Single CPU model and runtime

**Agreed.** Use `BAAI/bge-small-en-v1.5`, MIT licensed, at revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. Use the publisher's FP32 ONNX graph, with 384 output dimensions and a 512-token input limit. This is the only embedding model in the Benchmark v4 treatment. Rank exact cosine similarity over all passage vectors with a local in-memory matrix. Candidate eligibility and the score and tie-break commitments are later grill decisions. [Pinned snapshot](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a)

| Runtime asset | SHA-256 of acquired bytes |
| --- | --- |
| `onnx/model.onnx` | `828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35` |
| `tokenizer.json` | `d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66` |

Acquire both files from the immutable revision, verify their digests before opening them for inference and use verified local copies at runtime. Use the CPU execution provider with ONNX Runtime `1.23.2`, Tokenizers `0.22.2` and the existing NumPy `2.4.6` pin on Python 3.11. Bind the resolved lock and wheel hashes, CPU platform and runtime settings. Freeze padding, stable batching, thread counts and deterministic compute configuration before execution. The runtime reads the model graph and tokenizer data locally. Pool the last hidden state at the first token (`[CLS]`) and apply L2 normalization as specified in the publisher's reference. [Pooling configuration](https://huggingface.co/BAAI/bge-small-en-v1.5/blob/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/1_Pooling/config.json) · [Reference encoding](https://huggingface.co/BAAI/bge-small-en-v1.5#using-huggingface-transformers)

Before dispatch, verify the model and tokenizer digests, reference tokenization, pooling and normalization parity, exact ranking rederivation under the bound runtime and provider-free offline replay. Exact replay must verify the ranking, selected intervals, assembled context and rendered request against their commitments. Cross-platform numerical checks and historical artifact inspection exercise different guarantees from execution admission.

## Q2 · Query encoding and overlength handling

**Proposed.** Derive dense text from the same ordered parts that currently enter lexical normalization. An endpoint query contains the two name strings in Hybrid relationship-key order. The finding query contains those names plus the verbatim text of each distinct registered quotation in the existing sorted quotation-reference order. Join the parts with one line feed and prepend `Represent this sentence for searching relevant passages: `. A passage uses the original Source slice with an empty prefix. Reference strings present in those bodies remain in the text. Source IDs, titles, relationship types, finding kinds and worker identifiers add no encoded text.

Group dense queries by exact rendered input and retain every origin, including origins shared across relationship keys. Hash the encoding version and exact input for the dense query ID. The BM25 query ID remains the digest of its sorted lexical term set.

Preflight the complete set of passages and queries before authorization. Count tokens with truncation disabled, including the query instruction and special tokens. A count over 512 blocks the proposed treatment freeze with an inventory of affected Condition and input identifiers and token counts. This preserves the complete roster and chunk boundaries and makes any future windowing rule an explicit treatment change.

A tokenizer-only check of the retained arms found a maximum of 388 tokens across 351 frozen passages and 268 tokens across 874 provisionally rendered queries from 58 verified worker packets. Every input fit the proposed limit. No benchmark reference or approved proof route entered the encoding check.
