# Evidence Completeness publication refinement

Evidence Completeness version 3 uses the existing version 2 selector and validates each Evidence proposal after the entire response passes the existing schema. The [original specification](evidence-reflector-completeness.md) describes the frozen version 1 and 2 experiments. Both historical publication contracts remain available for replay under their original version commitments.

## Publication and replay

Retain the complete proposal list and rejection details by original response index. Reject an unknown relationship, an unknown Source, a non-verbatim quotation, or a quotation outside the returned passages for that exact relationship and Source in Shared Source search mode. Full frozen Sources mode verifies against the full attributed Source. Suppress exact duplicates among the proposals that pass these checks. If every proposal is rejected, retain the parent and record a fallback. An empty valid response or a response containing only verified duplicates can complete without additions.

Build and verify one canonical graph from the surviving proposals. If canonical construction or preservation fails, retain the parent atomically, with the proposal list and rejection details. Malformed provider responses and provider failures keep their existing fallback behavior. The Workbench distinguishes rejected proposals from unpublished proposals withheld by graph fallback. Mechanical admission verifies source binding and exact quotation. Documentary relevance is reviewed separately.

The provider-free replay verified the five original selector receipts, the five revised selector receipts, and their Exact-Edge parent lineage against the sealed results. Applying the new publication rules to both sets of responses gave the following counterfactual outcomes.

| Selector | Proposals | Published before | Published in replay | Duplicate proposals in replay | Rejected in replay |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 40 | 30 | 30 | 10 | 0 |
| Revised | 12 | 3 | 7 | 4 | 1 |

Only C2 changed. Its revised response contained one quotation that occurred in the frozen Source outside the returned passages for the nominated relationship. The other six proposals included two exact duplicates and four additions. One exact relationship–Source–quotation pair was already reviewed as materially complementary in the baseline. The three other newly admitted quotations have no blinded verdict. The patched publisher could therefore recover one of the eight reviewed baseline pairs from the sealed revised responses. The selector omitted the other seven. All 23 original relationship occurrences, 48 original attachments and four uncertainty flags were preserved. The historical reports and progression decision remain the records of the completed experiments.

## Selector hypothesis

The revised instruction recognizes distinct support from another Source. It also asks the explanation to name a missing fact or qualification, and the shared text says repeated facts add no value. The sealed responses make it plausible that this wording encouraged the selector to discard quotations that establish why an already-stated fact deserves reliance. The omission of first-hand inspection in R000 and speaker attribution in A2 fit this mechanism. The retained inputs establish the omissions. A matched test is needed to attribute them to the novelty wording.

Use a single change in selection policy. Ask for the specific material fact **or gap in documentary justification** that the quotation supplies, given the existing Evidence taken together. Align the inherited language on repeated facts in the selector with the novelty paragraph. A quotation can make a distinct contribution by supplying governing authority, authenticating a cited record, identifying its speaker or subject, establishing an operative condition, providing independent firsthand corroboration, or stating an applicable limitation. A second copy from the same documentary chain that simply repeats an existing assertion merits abstention.

The candidate changes only the selector system prompt. Keep the existing contextual-integrity rule for dates, conditions, negation and scope that must accompany the quotation for it to be accurate on its own. Keep the existing relevance rule, abstention example and output schema. The provider-free fixtures cover the six kinds of contribution and show that mechanically valid supporting passages can publish when supplied by a substituted model. The fixtures cannot establish how DeepSeek will select passages.

## Proposed confirmation panel

The five retained selector inputs have already driven a prompt revision and two rounds of diagnosis. Reuse them for offline debugging and historical comparison. Repeated live tuning on them would bias the estimate of a gain. Use four different Matter families for confirmation, selected using only retained availability, Source counts and existing graph and Evidence counts. These Conditions were unused by the completeness planner and selector pilots. They come from the existing development roster and have had upstream Reflector Runs, so the comparison measures transfer within this development setting.

| Exact-Edge arm | Condition | Sample | Sources | Relationships | Original attachments | Planner envelope |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 1 | B0 | `v4_b0` | 7 | 3 | 8 | 4,259 tokens |
| 1 | O000 | `v4_o000` | 8 | 4 | 18 | 7,963 tokens |
| 2 | D0 | `v4_d0` | 3 | 5 | 5 | 3,714 tokens |
| 2 | CM000 | `v4_cm000` | 10 | 5 | 14 | 6,309 tokens |

Use verified parents `e484c44ac23f56c3afdf710f746508aa` and `34e041c824aa5e628dd6eab1390fa71f` for arms 1 and 2 respectively. All four selected graphs are published and nonempty. D0 has one attachment per relationship. O000 is more densely evidenced. B0, O000 and CM000 have relationships supported by multiple Sources. These metadata support useful variation without inspecting expected documentary gaps.

Provider-free preflight verified these unchanged planner request digests.

```text
v4_b0     4e797538081074dea641077fc16320d38dcec8fb7f2eb651ae5cd67922481b6e
v4_o000   542fd8054b1eb06c5fe2a1c03f5d04ca1e9b2d91b222896869c1559a3c9d88e4
v4_d0     e60b8fa0c306f1b05139bf6ed26e42a1f0becad364581b15f18e8e6c70f0d2f1
v4_cm000  1c010cb7a1f0352946975f85d809ebba9bac78a23255ff995ecbc4cc823c2859
```

## Matched execution and budget proposal

1. Freeze the four verified origins, ordered Sources, four planning requests, candidate selector prompt hash, unchanged search and schema commitments, and both conditional request derivations. Bind the attempt ceiling, spending ceiling and review protocol to the approval digest.
2. Run each unchanged planner once in panel order. On a valid plan, run the committed deterministic scanner once. Retain planner failures, empty plans, zero hits and envelope failures. Use the fixed panel with no replacements. When either selector request exceeds its envelope, withhold the pair and retain the reason.
3. For each eligible input, make one version 2 control selection and one candidate selection, alternating which variant goes first on odd and even panel positions. Send the same selector user message bytes to both variants. Both use the same refined publisher. The only difference between selector requests is the system prompt. Freeze request hashes after deterministic derivation and before dispatch. Send no review decisions, expected quotations or benchmark proofs to either model stage.
4. Use the prior four-category documentary rubric. Give an independent reviewer the relationship, original attachments, each distinct published quotation with its Source and offsets, and the full frozen Sources. Hide variant, selector explanations and benchmark scores until verdicts are fixed. Report useful, redundant, irrelevant and misleading additions, the kinds of documentary justification that improved, and per-Condition technical failures. Count useful contributions by exact relationship and distinct documentary contribution, allowing equivalent excerpts to match. Inspect mechanical rejection details separately.

Proposed progression requires at least three matched selector pairs, schema-valid responses and successful publication outcomes for all attempted selections, complete parent preservation, and zero misleading treatment attachments. Require at least one new materially useful contribution, at least as many distinct useful contributions as the control, retention of at least 75% of control useful contributions with no more than one lost, and at least 50% useful treatment attachments. When the control yields no useful contribution, the retention requirement is vacuous and the new useful contribution is still required. Report a smaller matched sample as inconclusive. The full Benchmark v4 comparison remains on hold and requires a separate decision.

Use DeepSeek Flash at the retained settings, with JSON-object mode, thinking disabled, no temperature override, a 90-second timeout and zero retries. Bound each attempt by 65,536 input and 6,144 output tokens. With every input token charged at the US$0.30 per million peak cache-miss rate and output at US$1.20 per million, each attempt is bounded at US$0.0270336. The maximum is **12 attempts and US$0.3244032** across four planners and eight selectors. Deterministic search consumes no provider attempts. Discovery, Reflector, Evidence Recovery and semantic judge calls are outside this plan. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)
