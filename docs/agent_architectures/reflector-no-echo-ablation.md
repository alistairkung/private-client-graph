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
`VerifiedReflectionDecision.relationship`. This experiment adds no selectable
Agent Design. The Workbench defaults to version 2, and v1/v2 replay keeps the
original commitments. A full No-Echo research Run explicitly freezes version 3
on the existing Reflector Agent Design.

## Replay and pilot design

The provider-free counterfactual checks all 52 sealed Exact-Edge responses in
memory. For responses containing an echo, project each decision onto the
sparse schema by removing just `edge` from the copy. Responses already lacking
an echo enter the sparse parser in their original shape. Preserve all remaining
fields, validate every citation and compare previously published graphs and
their exact Evidence. Evaluate any restored graphs with the frozen reference
after construction. The original v1 and Exact-Edge Runs are verified under
their own commitments.

The planned pilot runs both arms fresh on five Conditions. The order of the two
arms alternates by Condition. Three cases cover the missing-echo failures,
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

The freezer requires a dedicated task ledger with zero reservations and zero
authorization. It verifies both archived parents and captures the ten fresh
requests through the offline transport. The planned ceiling is five calls per
arm, with no discovery, evidence judge or retry calls. Dispatch of the frozen
requests requires separate approval through the existing task ledger.

```sh
uv run python -m private_client_graph.research.reflector_no_echo_pilot \
  --root RETAINED_ARCHIVE --custody BENCHMARK_CUSTODY --task-root PILOT_TASK_ROOT \
  --pricing PEAK_PRICING_JSON --output RETAINED_ARCHIVE/reports/NEW_FROZEN_PLAN_JSON
```

Use `--verify PLAN_JSON` in place of `--output` to check commitments before
authorization. Replay restores three graph publications on the retained
responses, including two that would also lose a supported relationship. This
is a reason to measure documentary decisions and delivery separately in the
fresh pilot.

## Full matched comparison

The full comparison uses fresh v2 and v3 calls for both retained Parallel
Discovery parents. Each of the four Runs includes all 35 planned Conditions.
The 34 qualified Conditions per Run remain the primary scoring denominator.
Arm order alternates across the two parents. The separate pilot can remain
frozen and unused. Freeze a new, separately approved spending ceiling for the
four unified Runs, including their existing evidence assessment stage.
