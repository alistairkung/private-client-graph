# Ground-Truth-Aligned Evidence Evaluation

This document records the historical target-request contract. New Workbench
and standalone CLI assessments use the [Benchmark v4 pair assessment](semantic-evidence-pair-v2.md).

PCG Evaluation uses one frozen Benchmark v4 population to assess whether PCG
found the expected relationships and recovered their approved supporting evidence.
Graph F1 uses the existing scorer and all 34 qualified Conditions. The mixed
35-input score remains available as a diagnostic. Evidence uses 71 formal proof
targets, including 30 Multi-Source targets.

## Matching contract

- Read the 71 formal targets and their approved Sufficient Evidence Alternatives
  from the frozen qualified cohort. Use the existing deterministic matcher for
  exact Source–quotation pairs, including its 30 Multi-Source targets.
- For each unmatched required member, consider the verbatim quotations attached
  to the same relationship from that member's original Source. Check each
  attachment against the frozen Source text. Group eligible pairs into one
  request per target. An unmatched member from an absent Source gets no request
  or credit. Exact members need no judgment.
- The approved quotation defines the material requirements. The attachment must
  make the substantive claim. Preserve material identity, role, direction,
  negation, dates, operative timing, authority and conditions. Apply a stated
  cutoff. The attachment and permitted context are the evidence.
- Locate every verbatim occurrence. Inspect the containing block and at most
  one adjacent block on each side, with blank-line boundaries and at most 400
  characters before and after the attachment. Context can resolve an explicit
  reference or qualify the same statement. It cannot supply a missing claim,
  operative condition or separate proof requirement. Use the same interpretation
  across all occurrences for context-assisted credit. A conflicting or ambiguous
  occurrence prevents that credit.
- An attachment that states a condition and explicitly references a numbered
  or named clause can receive one direct same-Source lookup. The clause heading
  must resolve uniquely. Read up to 400 characters from the heading or the next
  clause boundary, whichever comes first. The clause may define the condition.
  Evidence that the condition was satisfied must come from its approved member.
- Require one structured decision for each pair and a finding for every
  occurrence. Only Equivalent earns semantic member credit. Record material
  differences, exact cited Source spans and what was inspected. Validate the
  occurrence IDs and verbatim citations mechanically.
- An existing judge request may also review exact-match context. Exact
  qualifications are inspection flags and automatic exact credit still applies.
  A target with no judge request has Context unassessed.
- Union the exact and accepted member IDs, then score each approved route
  separately. Credit a member once within a route, even when several actual
  quotations match it. One quotation can match several members only if it
  independently contains the material content of each. Never pool members
  from distinct alternatives to create a new route.

## Metrics and inspection

| Metric | Calculation |
| --- | --- |
| Graph F1 | Existing qualified Graph F1, computed from TP, FP and FN, including delivery failures. |
| Evidence-Adjusted F1 | Custom weighted score using the qualified graph counts and the additional penalty for recovered formal targets without complete proof. |
| Evidence Support | Targets with at least one matched required member divided by 71. |
| Proof Completion | Targets with a fully matched approved alternative divided by 71. |
| Multi-Source Evidence Coverage | For each Multi-Source target, take the highest matched-member fraction of its approved alternatives. Sum those fractions and divide by 30, giving equal weight to each target. |

Evidence-Adjusted F1 is a custom weighted F1-style metric alongside
conventional Graph F1. Its formula is `2TP / (2TP + FP + FN + αU)`. All four
counts use the same 34 qualified Conditions. `U` counts recovered formal proof
targets with no complete approved alternative under the displayed evaluation
state. The 42 expected relationships outside the formal proof targets carry
no additional evidence penalty. Missing formal targets count through graph FN,
and incorrect relationships count through graph FP.

The fixed weight `α = 71/113` reflects formal annotation coverage. It is a
design choice without statistical calibration. A zero denominator yields
zero, following Graph F1. With `U = 0` the scores coincide. Each completed
proof can remove one penalty, with no partial-proof weight. For a fixed
expected graph, recovering a missed relationship changes TP by +1 and FN by
−1. Even when it adds one evidence penalty, the numerator rises by 2 and
the denominator by only `1 + α`.

For the retained Extractor v1 exact-only baseline, TP = 105, FP = 10,
FN = 8 and `U = 56` (67 recovered formal targets less 11 complete routes).
Graph F1 is **92.11%** and Evidence-Adjusted F1 is **79.79%**. Model-assessed
proof completions only enter the headline once the evaluation finishes.

Missing relationships and unavailable graphs contribute zero. Exact credit
survives all review outcomes. Historical Runs without an assessment display
an exact-only baseline. New Runs hold the five scores until the assessment
settles. Interrupted or unsealed attempts keep the assessment pending. Once all
eligible targets have retained outcomes, the report combines exact and Equivalent
matches. Invalid responses, provider failures and comparisons that exceed the
judge input limit add no credit. Each appears in the target diagnostics.

Each frozen judge prompt determines its request encoding and length limits.
Current Plans share overlapping context text within each Source and preserve
every confirmed quotation occurrence and permitted span. Earlier Plans use
their expanded encoding and keep their original 400- or 1,000-character
verdict explanation limit when rereading receipts.

Evidence change comparisons require two completed evaluations without failures. Comparisons also require the
same frozen populations, approved routes, scoring scope, model settings and
prompt. Exact-only and pending evidence values remain visible with their
state and evidence changes are withheld. Qualified Graph F1 changes remain
available across compatible Runs. A committed plan with no eligible pairs
completes without provider access.

The Workbench shows both F1 scores above the three supporting evidence metrics.
Each score has a collapsible matrix for the qualified Conditions. The
Evidence-Adjusted F1 matrix separates complete proofs, incomplete formal proofs
and correct relationships without a formal target within the true-positive cell.
It shows the penalty beneath the matrix, with the formula and counting rules
available on demand. The exact-only Extractor v1 split is 11 complete,
56 incomplete and 38 without a formal target. Four unrecovered formal targets
account for the rest of the 71 and already count as false negatives.
Expand Quotation context to inspect semantic decisions, occurrence findings,
Source spans and exact-match context flags. The configured judge is
DeepSeek V4 Pro (`deepseek-v4-pro`). Reports retain its settings and prompt
commitment and record the returned model and token usage. Model-assessed
equivalence has no independent verification.

## Run approval and retained reports

New [Benchmark v4 Workbench Runs](benchmark-v4.md) freeze the evidence
scorer, prompt, benchmark and model commitments alongside the Agent Design.
The Run approval includes the judge's share of the call and token budget.
Once the final graphs are retained, the worker builds the eligible comparison
packets and automatically reuses validated judgments with identical request,
Source attribution and benchmark commitments. Exact matching runs first.
Judge receipts and reservations use the Run's approved ledger. Continuation
uses the original approval and skips every already reserved item.

The CLI `report` and `compare` commands read retained Workbench evaluations
without provider access. The separate CLI `plan` and `run` commands apply only
to older retained Runs with no integrated evidence stage.

Use the existing private Workbench artifact root and set
`PCG_BENCHMARK_V4_CUSTODY` to the verified frozen workload. This stage reads
completed Runs and runs no extraction or resolution. It freezes the expected
proof routes, original Source attribution, bounded context, exact packets,
model, prompt, and request digests. Prepare a fresh plan for this matching contract. A plan from an
earlier contract can be retained outside the active assessment path.
Exact-only baselines are computed from the original Run.

```sh
uv run python -m private_client_graph.research.semantic_evidence initialize-task ARTIFACT_ROOT
uv run python -m private_client_graph.research.semantic_evidence plan \
  ARTIFACT_ROOT RUN_ID --peak-rates INPUT OUTPUT \
  --usd-ceiling APPROVAL_CEILING --task-call-ceiling APPROVAL_ATTEMPTS
uv run python -m private_client_graph.research.semantic_evidence report ARTIFACT_ROOT --run-id RUN_ID
uv run python -m private_client_graph.research.semantic_evidence compare ARTIFACT_ROOT LEFT_RUN_ID RIGHT_RUN_ID
```

The plan prints its digest, maximum attempts and conservative peak estimate.
Verify the [DeepSeek peak rates](https://api-docs.deepseek.com/quick_start/pricing/)
before approving the exact plan. The shared ledger starts with zero authority.
Execute only with explicit approval and the verified rates.

```sh
uv run python -m private_client_graph.research.semantic_evidence run ASSESSMENT_DIRECTORY \
  --approve-plan-sha256 APPROVED_DIGEST --approval-reference OWNER_APPROVAL \
  --verified-peak-rates INPUT OUTPUT
```

The shared task ceiling, per-plan USD ceiling, no-retry policy, sealed
receipts and provider token accounting apply. Explicit `--reuse-from RUN_ID`
can reuse valid decisions with the same target, request digest and original
Source attribution under the same frozen benchmark and judge contract.
Reporting and comparison use retained data without calling the provider.

## Provider-free verification

Exercise the frozen plan, mocked DeepSeek transport, report and comparison
output, and Workbench display. Cover exact-only, paraphrase, missing facts,
wrong Source, relationship direction, date and authority changes, multiple
routes, malformed results, fixed denominators, and retained execution controls.
