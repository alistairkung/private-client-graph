# Independent Hybrid Pruning and Evidence Completeness experiments

**Frozen offline proposal. Paid execution requires approval and a live Workbench binding.**

Each treatment uses the original published graph from its own retained Hybrid
Reconciliation arm. The retained graph is the control. Both treatments see the
same ordered Sources and exact Evidence. Pruning additionally sees the two
sealed ancestral Discovery worker outputs. Completeness starts without Reflector
flags and uses `literal-source-search-v1`. Each child runs separately.

| Arm | Verified Hybrid parent Run | Published / unavailable | Pruning model slots | Completeness model slots |
| --- | --- | ---: | ---: | ---: |
| 1 | `e30d7cfcddec51fd8e70fcbc65b187c1` | 30 / 5 | 30 | 30 planning + up to 30 selection |
| 2 | `b350f8f8012a5ff887e3aa55f7a484c2` | 27 / 8 | 27 | 27 planning + up to 27 selection |

Each child retains all 35 Conditions. Published graphs in these two arms are
nonempty. An unavailable parent consumes no attempt and retains its outcome.
Completeness selection depends on the sealed planning receipt and the verified
literal search output. An admissible empty search leaves its selection slot
unused. Each generation slot has one attempt, including a reservation that
ends uncertain. The original Extraction, Discovery, Reconciliation, and
reference artifacts are reused.

The local private artifact directory is `runs/hybrid-child-proposal-2026-12-03/`.
Its `execution-matrix.json` freezes the reviewed source revision, the verified
parent and Source commitments, the ordered Conditions, per-capability
projection digests, rendered initial request commitments, model settings,
conditional derivation rules and ceilings. The matrix SHA-256 is
`fe402334968d488f32bb8696bf4ed3cb600f4b26bd019ed1aff9fbf27ec515f3`.
`failure-populations.json` contains
evaluator-only diagnostics. The matrix contains no approved quotations or
benchmark answers. `prepare.py` reconstructs both files offline at `5fe6fab1`
and verifies initial request formation through both the capability and the
existing request builder. The `SHA256SUMS` file seals the local artifacts.

## Addressable populations

The counts use canonical Benchmark v4 on the 34 qualified Conditions per arm.
U8 is reported separately. The arm totals describe paired development Runs.

| Population | Arm 1 | Arm 2 |
| --- | ---: | ---: |
| Qualified false-positive relationships on published graphs | 3 across 3 Conditions | 2 across 2 Conditions |
| Qualified false negatives on published / unavailable graphs | 2 / 14 | 1 / 33 |
| Qualified graph F1 and ceiling if every false positive is removed | 91.08% → 92.38% | 81.44% → 82.29% |
| Formal proof targets with an existing graph relationship | 58 of 71 | 58 of 71 |
| Incomplete formal proofs on existing relationships, even at the upper bound | 9 | 7 |
| Of those gaps, at least one route has bounded exact missing witnesses in the frozen Sources | 9 | 7 |
| Formal targets out of reach because the relationship or its graph is absent | 13 of 71 | 13 of 71 |

Pruning has five mechanically removable false positives across the two arms.
The F1 ceilings assume every true positive is preserved. A benchmark false
positive still needs documentary support for an admissible removal. Neither
capability can supply a missing relationship or reconstruct an unavailable
parent.

The 16 existing-relationship proof gaps all require joint evidence on every
approved route. For each gap at least one route could complete if the missing
exact quotations were attached. The offline check established that these
quotations occur in the attributed frozen Sources, are absent from the
parent’s existing attachments, and individually fit the scanner’s 960-character
passage limit. Results still depend on the model nominating appropriate search
hints, scanner coverage, and the selector retaining materially complete
passages. Approved route information remains evaluator-only. The U8 graphs
already match all six adjudicated relationships. Their retained citation
matches are 17/87 and 15/87. The remaining 70 and 72 reference citations have
exact witnesses within the passage limit on existing relationships and are
reported separately from the qualified formal proof targets.

## Progression criteria

1. **Workbench admission.** Before any live run, add and independently review
   a Workbench binding that can freeze these Hybrid parent and Condition
   commitments and run the same Pruning or Completeness rules. Demonstrate
   provider-free freeze, authorization, exact request checks before dispatch,
   shared reservations, task and dollar ceilings, and replay. Validate that
   the worker can admit only the frozen canary Conditions, pause before
   the remainder, and avoid auto-running evidence judgment. The recorded
   child entry point continues to be fixture-only.
2. **Matched canary.** The first four jointly eligible qualified Conditions
   from distinct Matters in roster order are `A0`, `B0`, `C0`, and `D0`. Use
   those same Conditions in each arm and treatment. Review request commitments,
   reservation counts, exact publication and fallback, retained receipts, and
   documentary safety after the canary. Proceed through the rest of the frozen
   roster if there are zero integrity or provenance breaches, zero newly
   unavailable graphs, zero confirmed incorrect removals and zero materially
   misleading additions. An uncertain attempt stays counted and leaves the
   experiment paused for inspection. Process each phase in frozen roster order
   and keep its outcomes in the original matrix. The canary evaluates
   operational safety.
3. **Paired evaluation.** Compare each treatment to its matching sealed Hybrid
   parent with canonical Benchmark v4 on the full roster. Reuse only compatible
   sealed pair judgments. Report any novel comparisons and their conservative
   bounds. Fresh judgment requires a separate approval against the exact
   post-publication request inventory. Report U8 separately.
4. **Pruning outcome gate.** To advance, remove at least one qualified false
   positive per arm, remove zero qualified true positives, preserve all
   surviving relationships’ attachments and all published graph outcomes, and
   avoid changes to U8’s exact parent graph. Require positive qualified Graph F1
   change in both arms. Retain unresolved flags as diagnostic outcomes.
5. **Completeness outcome gate.** Preserve relationship identities, all parent
   Evidence and publication outcomes. Require the qualified Proof Completion
   lower bound to exceed the parent’s upper bound in both arms. Review admitted
   additions blind to the treatment outcome for material documentary value.
   Require at least 90% materially complementary additions and zero materially
   misleading additions. Report Evidence Support, Multi-Source Coverage and
   Evidence-Adjusted F1 with their bounds. Use an inconclusive result when the
   bounds preclude a decision. These gates do not change the earlier
   Reflector-based Completeness documentary verdict.

Freeze a separate Workbench Run for each parent and treatment. Bind each
invocation approval to the matrix digest, exact parent, treatment task and
phase ceilings, and executable revision.
The planned entry point is the normal authorized
[Workbench worker](../../private_client_graph/workbench/worker.py), with
[durable approval](../../private_client_graph/workbench/approval.py) and
[task accounting](../../private_client_graph/research/live_accounting.py).
The current Workbench catalogue does not admit either live Hybrid child.

## Proposed maximum incremental model cost

Estimates use the repository’s frozen DeepSeek Flash peak rates of USD 0.30
per million uncached input tokens and USD 1.20 per million output tokens.
Pruning uses the committed 1,048,576 input and 8,192 output token ceilings per
call. Completeness uses 65,536 input and 6,144 output tokens per call. Workbench
must enforce these ceilings and recheck its authoritative pricing at approval.

| Scope | Maximum new model attempts | Conservative USD ceiling |
| --- | ---: | ---: |
| Arm 1 Pruning | 30 | 9.7320960 |
| Arm 1 Completeness | 60 | 1.6220160 |
| Arm 2 Pruning | 27 | 8.7588864 |
| Arm 2 Completeness | 54 | 1.4598144 |
| Pruning across both arms | 57 | 18.4909824 |
| Completeness across both arms | 114 | 3.0818304 |
| **Graph-stage total** | **171** | **21.5728128** |
| Matched canary, included in total | 24 | 3.0277632 |

The graph-stage proposal has zero new upstream attempts, retries or judge
attempts. If new judgments are necessary, a separate canonical pair-v2 proposal
can cap its exact request inventory at the existing limit of 192 attempts
and USD 6.08256 per child. The private matrix grants no execution authority.
