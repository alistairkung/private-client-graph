# Benchmark v4 supplementary evaluation results

The four retained Runs completed their supplementary assessment on 3 December
2026 Hong Kong time. Proof Completion, Multi-Source Coverage and
Evidence-Adjusted F1 improved in both matched arms across the conservative
bounds. Evidence Support increased in Arm 2 and could tie or improve in
Arm 1. These conclusions concern the two retained pairs and the approved
matching contract. Documentary judgment quality remains a separate finding.

## Matched treatment effects

These are percentage-point deltas from each Reflector control to its
Reflector + Completeness treatment. Both controls were determinate for all
four metrics. The bounds pair the same 71 formal targets and preserve the
approved Sufficient Evidence Alternatives.

| Metric | Arm 1 | Arm 2 |
| --- | ---: | ---: |
| Evidence Support | 0.00 to +1.41 | +2.82 |
| Proof Completion | +1.41 to +2.82 | +1.41 to +2.82 |
| Multi-Source Coverage | +1.11 | +5.11 to +6.78 |
| Evidence-Adjusted F1 | +0.25 to +0.51 | +0.23 to +0.47 |

The lower endpoint uses exact and validated semantic credit. The upper
endpoint admits all remaining possible member credit. Neither matched arm
can decline on any of the four metrics.

## Warnings and unresolved judgments

| Condition | Retained outcome | Score uncertainty |
| --- | --- | --- |
| CM000 | Arm 1's treatment cited two distinct excerpts in the same permitted span. Exact deduplication removed zero entries. | Evidence Support, Proof Completion and Evidence-Adjusted F1 |
| AG000 | Arm 1's treatment retained the connection failure with unknown delivery and usage. Compatible credit already covers the member. | None |
| O000 | Arm 1's control and treatment retained an inconsistent verdict and occurrence finding. Other valid credit covers the member. | None |
| E000 | Arm 2's treatment failed to cite an unambiguous verbatim span in permitted context. | Proof Completion, Multi-Source Coverage and Evidence-Adjusted F1 |

There were 25 distinct exact-context recoveries. Their reviews carry no
semantic credit. A0's overlength explanation was retained in full with
its original Partially Equivalent verdict and zero member credit. Warning
counts were 13, 12, 20 and 21 in phase order, including inherited warnings.
Original sealed receipts, strict validation outcomes and historical stops
remain in private custody.

## Accounting and progression

Phases 1–4 attempted 131, 85, 18 and 23 calls respectively, all within the
257-slot and US$8.14176 original ceiling. The final fault-isolation
authorization covered 28 of those slots, at a ceiling of US$0.88704.
Recorded supplementary usage at frozen peak rates was US$0.289184896 with
cache adjustments and US$0.52405056 pricing all recorded input as uncached.
Reserving US$0.03168 for the single unknown-usage attempt gives a
conservative total of US$0.55573056. No upstream Runs or retries occurred.

The original progression decision is still failed. Exact scoring found
zero newly completed formal proofs. The blinded review classified 81 of 112
published additions as materially complementary, against a 90% threshold,
and two as materially misleading. The historical semantic paired result
remains withheld. The supplementary pair-v2 results use the explicitly
approved fault-isolation continuation policy and preserve the original
verdict and stops. [Root-cause and documentary audit](audit.md)

## Provider-free replay

From the repository root with the original private Run custody and
`PCG_BENCHMARK_V4_CUSTODY` configured, run:

```sh
PYTHONPATH="$PWD" uv run python research/results/benchmark-v4-semantic-reliability/replay_supplementary.py
```

Replay verifies the frozen plan, prior stop and progression commitments,
all 257 receipt and accounting bindings, and the two matched intervals.
It runs the canonical recovery, scorer, comparator and fault classification
over the retained receipts and checks the original decisions and warning
identities. The private artifacts remain read-only during replay.
