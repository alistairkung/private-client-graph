# Exact-Edge Reflector without a relationship echo

The ablation tests whether the Exact-Edge instructions can improve documentary
pruning while software resolves relationship identity from a parent ID alone.
The two arms receive identical published parent graphs, ordered Sources and
worker Evidence. Both make one DeepSeek Flash call per Condition.

## Proposed diff

The current packet already identifies every relationship with an ID, source
entity, type and target entity. Arm A requires `edge` on each `remove` and
checks its three fields against the resolved parent ID. Arm B uses the original
sparse response schema with `relationship_id`, `status`, `rationale` and
`citations`. Its prompt makes only the output-related edits below.

```diff
- For a removal, echo the exact canonical source and target names in their given direction,
- and the exact relationship type, in the edge field.
+ For a removal, identify the relationship in the JSON output by relationship_id only.
  Resolve the relationship_id against the packet before answering.
  State the decisive reason to exclude that exact relationship at the cutoff.
  Omit a supported relationship, including when a nearby edge should be removed.
- For an unresolved flag, omit the edge field.
- Worked example includes the edge object for remove.
+ Worked example uses the sparse remove shape without edge.
```

The no-echo arm gets a distinct experimental request version with its own
prompt commitment. It uses the current transport and original strict response
parser, followed by the shared validator that resolves the ID and verifies
citations. It uses existing graph construction. Unknown or duplicate IDs,
missing rationale, missing or invalid removal citations and graph construction
errors still prevent publication. The Workbench displays the software-resolved
`VerifiedReflectionDecision.relationship`. The Workbench offers one Reflector
entry and uses Exact-Edge v2 for all new Runs. Original Reflector v1 and
No-Echo v3 are available for inspection and offline replay under their original
commitments. Copying a historical Reflector Run carries its parent selection
into a new Exact-Edge draft.

## Replay and pilot design

The provider-free counterfactual checks all 52 sealed Exact-Edge responses in
memory. For responses containing an echo, project each decision onto the
sparse schema by removing just `edge` from the copy. Responses already lacking
an echo enter the sparse parser in their original shape. Preserve all remaining
fields, validate every citation and compare previously published graphs and
their exact Evidence. Evaluate any restored graphs with the frozen reference
after construction. The original v1 and Exact-Edge Runs are verified under
their own commitments.

The original pilot plan paired fresh calls from both arms on five Conditions.
It was frozen and left unused when the full matched comparison proceeded.
Three cases cover the missing-echo failures,
one covers the missing-citation failure, and one covers complementary support
outside the original Exact-Edge development fixtures. The panel was selected
after inspecting Benchmark v4 and is a development diagnostic. Selection notes
and expected answers stay outside the model request.

| Condition | Parent | Reason for inclusion |
| --- | --- | --- |
| N000 | 1 | Missing echo and a records-office title that can be mistaken for trustee office |
| A2 | 2 | Missing echoes and a cutoff separating the incumbent from the contingent replacement |
| C0 | 2 | Missing echo and a designation established across two similar settlement packets |
| T000 | 2 | Missing citation and supported roles established across a deed and schedule |
| L000 | 1 | Complementary civil and marriage records, outside the original development fixtures |

The pilot freezer used a dedicated task ledger with zero reservations and
zero authorization. It verified both archived parents and captured ten
requests through the offline transport. The planned ceiling was five calls
per arm, with zero discovery, evidence judge or retry calls.

```sh
uv run python -m private_client_graph.research.reflector_no_echo_pilot \
  --root RETAINED_ARCHIVE --custody BENCHMARK_CUSTODY --task-root PILOT_TASK_ROOT \
  --pricing PEAK_PRICING_JSON --output RETAINED_ARCHIVE/reports/NEW_FROZEN_PLAN_JSON
```

To verify the unused pilot plan byte for byte, use `--verify PLAN_JSON` from
a clean checkout of `98b63c34` with the original absolute research artifact
root. The counterfactual replay of the earlier Exact-Edge responses restores
three graph publications, including two that would also lose a supported
relationship. Current code can replay the archived Benchmark v4 Runs.

## Full matched comparison

The full comparison used fresh v2 and v3 calls for both retained Parallel
Discovery parents, in alternating arm order. Each Run retained 35 Conditions,
with 34 qualified Conditions for primary scoring. The four Runs used 104
reflection calls and reused 135 sealed evidence judgments.

| Arm | Parent 1 Run | Parent 2 Run | Mean Qualified Graph F1 | Schema-valid | Published | Explicit FP / TP removals |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Exact-Edge v2 | `e484c44ac23f56c3afdf710f746508aa` | `34e041c824aa5e628dd6eab1390fa71f` | 77.63% | 49/52 | 49/52 | 54 / 3 |
| No-Echo v3 | `6cb25d2c8592527394f2ed66e179d1f5` | `880aeb67a8a4584e8c1c74adbdd29457` | 76.11% | 52/52 | 49/52 | 42 / 2 |

No-Echo eliminated missing-echo failures. Three citation failures left its
publication rate unchanged, and its mean Qualified Graph F1 was 1.52
percentage points lower. Exact-Edge remains the runnable contract. The
comparison used the same Benchmark v4 Conditions that informed development.

The original v1 campaign froze at `dc2ee379`. The No-Echo campaign froze at
`7a9b5ab5`. Its approval packet is retained as
`reports/reflector-no-echo-matched-benchmark-v4-frozen-7a9b5ab5.json` under the
research artifact root. The campaign directory
`no-echo-matched-full-campaign-7a9b5ab5` contains the matched report and receipt
index. Offline replay reads each Run using its manifest's design version and
reconstructs its graphs from sealed receipts.
