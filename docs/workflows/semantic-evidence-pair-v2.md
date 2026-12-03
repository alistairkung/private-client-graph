# Benchmark v4 Semantic Evidence pair assessment

Benchmark v4 Workbench Runs and standalone CLI assessments use the same pair
evaluator. It checks each eligible same-Source member–quotation pair in
isolation using every permitted occurrence and context span. Exact matching
and verification of citations remain deterministic. Exact-context reviews use
separate requests when a target has eligible semantic comparisons. Existing
judge prompts and matching criteria carry forward.

New plans also commit `semantic-evidence-reliability-v1`. This policy versions
validation recovery, reporting and execution separately from the pair contract.
Pair identities and judge requests still use `pcg-semantic-evidence-pair-v2`.

A request is reusable when its pair key, exact wire commitment and validated,
sealed receipt match. The key covers the original frozen Source, approved
member, formal target, exact represented relationship, reference scope, full
permitted context and judge contract. Adding or reordering unrelated Evidence
can change display labels. The canonical packet still identifies the same pair.
A changed Source, quotation occurrence, judge configuration or reference
commitment requires a fresh judgment.

Each bounded request has one pair and a 12,000-input, 4,000-output envelope.
Input admission uses UTF-8 byte length plus a framing allowance. All permitted
context travels with a pair. An oversized pair is explicitly unassessed. The
Workbench previews up to 192 judge calls under its whole-Run approval and
allocates that allowance after reuse, prioritizing semantic pairs. Each pair
outside the call allowance has a retained unassessed record. A malformed answer
affects the corresponding comparison. All attempts retain their receipts and
accounting, including failures and interruptions. Reservations are single use.

## Reliability policy

The lower endpoint counts exact matches and validated Equivalent decisions. The
upper endpoint grants potential member credit to all eligible unresolved
semantic comparisons together. The scorer evaluates each approved Sufficient
Evidence Alternative independently at both endpoints. Reports include
determinacy for Evidence Support, Proof Completion, Multi-Source Coverage and
Evidence-Adjusted F1. Pending reports retain their bounds and warnings.
A matched comparison between compatible, settled Runs can report bounded
deltas when judgments remain unresolved. If target credit could change,
individual proof transitions are withheld. Hard-stopped assessments cannot
produce an eligible paired result.

Strict validation and raw receipt seals are preserved. Two recoveries produce
derived, provenance-bound records from sealed responses:

- A valid exact-context-only review can retain its requested review when the
  response supplies one surplus semantic decision for the same pair. The derived
  validation copy removes that decision. The review contributes zero semantic
  credit, and a missing or duplicate review, incorrect IDs and invalid
  citations remain validation failures.
- A material-difference explanation over 300 characters can be accepted when
  every other check passes. The full text, original verdict, strict error and
  receipt commitments remain available. Verdict consistency, citation validity
  and the token envelope are enforced.

Each approval authorizes the frozen pending slots. An isolated transport error,
request-specific rejection, invalid judgment or score interval leaves a warning
while independent slots proceed. Compatible sealed failures from selected
predecessors in the same task are carried without another paid attempt. The ledger
prevents another reservation for the same comparison in that task. Three
consecutive transport failures across distinct task slots stop dispatch, even
across phases. A verified response or request-specific rejection resets the
streak. Authorization, billing, budget, integrity or confirmed shared endpoint
failures stop dispatch. A reserved slot is spent even when provider usage is
unknown. The policy sends one comparison per call with zero automatic retries.

Exact-context flags and newly discovered contradictions warrant documentary
review. The score operates on approved members and permitted attachment
context. A validated receipt can still contain an incorrect equivalence
decision, and the bounds cover unresolved comparisons under that contract.

## Workbench and CLI custody

The primary assessment appears by default in the Workbench and in
`report ARTIFACT_ROOT --run-id RUN_ID`. The private read API accepts
`supplementary=true` for a Run, its summary, or a comparison. New CLI-created
assessments live in `pair-v2-reliability-v1` beside the original `pair-v2`
namespace. Select the preferred supplementary assessment with
`report … --supplementary` or `compare … --supplementary`. Add
`--legacy-pair-v2` on the CLI or `legacy_pair_v2=true` in the API to
select the original supplementary assessment explicitly. V1 and original
pair-v2 artifacts retain their reporting and validation policy. Pair-v2
receipts can supply compatible inputs to a new assessment. V1 target-level
receipts are ineligible as pair judgments. Paired results require the same
frozen scope, evaluator and reliability policy.

Initialize the Semantic Evidence ledger with `initialize-task ARTIFACT_ROOT`
if needed. `plan` is offline and publishes an immutable plan. Its task call
ceiling is cumulative. To import inputs from a historical v1 Run, use
`--historical-plan-sha256 DIGEST` with the independently verified assessment
commitment in custody. The import binds the original Run manifest, validates
approved members, quotations and context against frozen Sources, and uses the
historical prompt. Upstream graph replay for an archived schema belongs to
the revision that originally verified it. The CLI pair assessment uses the
existing external authorization and receipt ledger.

## Four-Run supplementary evaluation

The campaign completed all 257 original slots. The [supplementary results and
offline replay](../../research/results/benchmark-v4-semantic-reliability/supplementary-results.md)
record the final paired bounds, warnings and unchanged original progression.

The [frozen packet](../../research/results/benchmark-v4-semantic-reliability/supplementary-plan.json)
commits the four original Runs, both matched arms, the reference, historical
assessments, prompt, requests, predecessor judgments and maximum payable
slots. The [audit and replay record](../../research/results/benchmark-v4-semantic-reliability/audit.md)
records the documentary findings and their relation to the old verdicts.

| Phase | Run role | New calls | Reused from prior phases | Peak ceiling (USD) |
| --- | --- | ---: | ---: | ---: |
| 1 | Arm 1 Reflector | 131 | 0 | 4.15008 |
| 2 | Arm 2 Reflector | 85 | 51 | 2.69280 |
| 3 | Arm 1 Completeness | 18 | 133 | 0.57024 |
| 4 | Arm 2 Completeness | 23 | 134 | 0.72864 |
| **Total** | | **257** | **318** | **8.14176** |

The ceiling prices every slot at 12,000 uncached input tokens and 4,000 output
tokens using US$1.32 and US$3.96 per million, respectively. Peak rates were
verified on 3 December 2026. The largest frozen request input envelope is
7,352 and all comparisons fit. The shared ledger begins at 25 historical
attempts, so its proposed cumulative cap is 282. The approval packet allows
zero retries and zero upstream calls. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)

Rebuild the packet from custody before seeking authorization.

```sh
uv run python research/results/benchmark-v4-semantic-reliability/verify_supplementary.py ARTIFACT_ROOT
```

The historical dispatch proceeded in the approved phase order.
For each phase, freeze the executable plan using that phase's v1 digest and
USD ceiling. Supply each completed prior phase via `--reuse-from RUN_ID` in
packet order. This fixes the first validated judgment for every shared pair.
The offline phase check prints the exact sealed plan digest to use for the
separately authorized CLI dispatch.

```sh
uv run python -m private_client_graph.research.semantic_evidence plan ARTIFACT_ROOT RUN_ID \
  --historical-plan-sha256 V1_PLAN_SHA256 --peak-rates 1.32 3.96 \
  --task-call-ceiling 282 --usd-ceiling PHASE_USD
uv run python research/results/benchmark-v4-semantic-reliability/verify_supplementary.py \
  ARTIFACT_ROOT --phase RUN_ID
```

The original stop records remain in custody. For a new campaign, use the
policy above and its frozen approvals. The fixed inventory depends on
verified predecessors. Keep valid results and receipts, and report scores
within the declared evaluator and reliability policy.
