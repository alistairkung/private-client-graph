# Benchmark v4 Semantic Evidence pair assessment

Benchmark v4 Workbench Runs and standalone CLI assessments use the same pair
evaluator. It checks each eligible same-Source member–quotation pair in
isolation using every permitted occurrence and context span. Exact matching
and verification of citations remain deterministic. Exact-context reviews use
separate requests when a target has eligible semantic comparisons. Existing
judge prompts and matching criteria carry forward.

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

The report combines exact credit with validated Equivalent decisions and scores
each Sufficient Evidence Alternative independently. A pending or failed
assessment can display its valid credit and individual failures. Paired
transitions require complete, compatible assessments. Exact-context flags and
newly discovered contradictions warrant documentary review. The score operates
on the approved members and the permitted context of each attachment. It cannot
account for contradictions that would require cross-attachment or wider-Source
interpretation. The judge can make incorrect equivalence decisions even when its
receipt validates.

## Workbench and CLI custody

The original assessment appears by default in the Workbench and in
`report ARTIFACT_ROOT --run-id RUN_ID`. The private read API accepts
`supplementary=true` for a Run, its summary, or a comparison. CLI-created pair
assessments live in the supplementary namespace beside originals. Select them
with `report … --supplementary` or `compare … --supplementary`. Each report
carries its evaluator version and judge prompt commitment. V1 assessments
remain readable under their original rules and their target-level receipts
are ineligible as pair judgments.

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

After explicit approval, work through the phases in the specified order.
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

Pause on a failed or interrupted phase, a change of rates, unexpected ledger
usage or a commitment mismatch. Keep any valid results and their receipts.
The fixed inventory depends on verified predecessors so it disallows
substituting fresh calls when their judgments are unavailable. Report paired
outcomes within v2 and retain the original exact and v1 progression findings.
