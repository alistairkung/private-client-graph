# Paid U8 comparison results

On 4 December 2026 at 22:48 Hong Kong time, the approved packet
`eaec5021cddea8f278d3a4a219532405523a96e9a678f447907f3d50f4a0ee0c`
ran on the frozen 65-Source U8 snapshot. **Standard completed. Dense failed
the Discovery Evidence check before retrieval and Reconciliation.** The
run used three of four authorized attempts. Model charges calculated from
the provider’s token usage and published off-peak rates were **US$0.003510**
against the **US$1.30** ceiling. [Authorization and criteria](u8-paid-comparison-authorization.md) · [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)

| Arm | Outcome | Graph result | Exact reference citations | Elapsed |
| --- | --- | --- | --- | ---: |
| Standard single-pass | Complete private result | F1 **1.00**, six true positives, zero false positives, zero misses | **6/87**, spanning five of the six adjudicated relationships | 2.82 s to result |
| Dense RAG | Failed during Discovery with `invalid_worker_evidence` | Unavailable | Unavailable | 10.52 s to failure |

Standard's canonical state preserved all 65 Sources in order and contained
nine Evidence items. Every quotation was present verbatim in its attributed
Source. Three Evidence items had no exact match in the frozen reference.
Exact reference overlap alone does not assess the substantive support those
items provide.

## Dense failure

Both worker calls returned structured responses with matching model identity
and system fingerprints. The deterministic verifier accepted the quotations
attached to all 23 relationship candidates and rejected two of the 32
documentary-finding quotations.

- The Graph worker’s `g-f2` quotation joined two exact spans from Source
  `ep8zr`, skipping 196 characters containing two intervening sentences. The
  combined string did not occur in any frozen Source. The finding’s second
  quotation, attributed to `ri3ga`, passed verification.
- The Evidence worker’s `e-f9` quotation used `vg8sd`, an ID absent from the
  snapshot. The quotation occurred verbatim in precisely one Source,
  `rq7hm`. The previously reported ID `wg8sd` belongs to a different Source
  and does not contain the quotation.

The existing Evidence gate closed the Dense job. Its durable record contains
no canonical result and no practitioner proposal was created. The
Reconciliation slot remained unused. [Frozen behavior’s Evidence gate](../../private_client_graph/application/dense_intake.py#L113) · [Verbatim quotation check](../../private_client_graph/extraction/reasoned_reconciliation.py#L214)

An offline replay matched both paid worker request digests and all 65 original
and extracted Source text digests. Both defects were present in the saved tool
arguments before parsing. Each defective quotation independently failed the
shared verifier. A separate offline fixture with the two `ep8zr` spans entered
individually and the exact `rq7hm` pair entered together passed verification.
This exercised Evidence registration only.

### Proposed Discovery prompt revision

Select a versioned prompt for live Dense Discovery and add one instruction
to the shared worker output guidance. Have both workers copy each quotation as
one contiguous span from a single Source `text` value, copy the `id` from that
same Source object, and check the pair before returning it. Give separated
passages separate quotation entries. Omit a quotation the worker cannot verify
and omit a finding that has no verified quotation. Keep the response schema,
strict Discovery gate and canonical publication path as they are. [Worker output guidance](../../private_client_graph/extraction/parallel_discovery.py#L58) · [Canonical projection](../../private_client_graph/extraction/final_supported_relationships.py#L154)

Use substituted-worker tests for the two rejections and the valid contiguous
pairs. Assert that invalid findings stop the durable job in Discovery with no
Reconciliation attempt or proposal. Keep the revision separate from frozen
research prompts. The offline replay establishes that correctly formed pairs
pass verification. Model adherence to the proposed wording remains unmeasured.

## Usage and spending

| Attempt | Input tokens | Cache hits | Output tokens | Usage-priced off-peak charge |
| --- | ---: | ---: | ---: | ---: |
| Standard extraction | 12,646 | 12,416 | 622 | $0.000445 |
| Dense Graph worker | 13,081 | 12,928 | 2,304 | $0.001444 |
| Dense Evidence worker | 13,333 | 13,184 | 2,598 | $0.001621 |
| **Total** | **39,060** | **38,528** | **5,524** | **$0.003510** |

Peak-rate uncached normalization for the three attempted calls is
**US$0.018347**. Dense’s attempted prefix alone normalizes to **US$0.013807**.
These figures describe the attempts made. Completed Dense cost is unavailable.
The isolated runner was capped at 2 vCPU and 2 GiB. A live cgroup sample
recorded 658 MiB. The final live memory high-water mark was not retained.

## Decision against the approved criteria

The valid-pair requirement failed because Dense produced no reviewable
result. The paired quality, review burden, review-ready latency and
incremental cost criteria are therefore inconclusive. Use the Standard result
as the baseline for this run and retain the Dense Evidence-verification
failure as an operational finding. Benchmark v4 results and Q8 remain
unchanged. No retries, fallback calls or deployment changes were made.
