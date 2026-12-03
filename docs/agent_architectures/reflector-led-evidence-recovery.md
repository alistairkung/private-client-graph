# Parallel Discovery + Reflector + Evidence Recovery

Evidence Recovery is an experimental Agent Design. The completed seven-flag experiment cleared two supported uncertainty flags and preserved all 49 published parent graphs and 342 original Evidence attachments. It added no Evidence, and the full matched Benchmark v4 comparison tied the Exact-Edge parents on all five headline metrics. The canonical semantic replay also tied those parents. Live evaluations require separate approval. See [ADR 0012](../adr/0012-bind-evidence-recovery-to-verified-reflection.md).

## Settled decisions

Derive a new Agent Design from a completed, verified Exact-Edge Reflector Run. The reflected graph and decisions are the matched control for each Observation. Use the identical ordered Sources, their original IDs and text, and the existing Parallel Discovery lineage. Recovery starts from a published reflected graph and an explicit, verified `unresolved` flag. Inherited unavailable graphs stay unavailable. Published graphs with zero flags pass through without provider calls.

Each verified flag gets one bounded planning attempt. A valid plan can trigger one deterministic scan and one bounded reassessment attempt. Apply a validated decision only to the exact flagged relationship. Publish the combined result atomically, with explicit fallback to the verified reflected graph if construction or preservation fails. Preserve the standalone Exact-Edge contract and the replay and inspection contracts for original Reflector v1 and No-Echo v3. Hybrid Reconciliation remains an independent comparator.

```mermaid
flowchart TD
    G[Graph Worker] --> M[Deterministic merge and graph construction]
    W[Evidence Worker] --> M
    M --> R[Exact-Edge Reflector and deterministic publication]
    R --> O{Verified published reflected graph?}
    O -->|No| U[Record inherited unavailability]
    O -->|Yes| F{Verified unresolved flags?}
    F -->|None| P[Publish reflected graph unchanged]
    F -->|For each flag| L[Bounded planning call]
    L -->|Specific missing fact| S[Deterministic scan of frozen Sources]
    L -->|Skip or failure| K[Retain original flag and diagnostic]
    S -->|Scan completed| Q[Verify returned Source spans]
    S -->|Execution failure| K
    Q -->|Valid| A[One bounded reassessment call]
    Q -->|Integrity failure| K
    A --> V[Validate outcome, citations and attachments]
    V -->|Unresolved or failure| K
    V -->|Valid confirm or remove| D[Stage change for the exact relationship]
    K --> C[Combine per-flag outcomes and construct canonical graph]
    D --> C
    C -->|Valid| N[Publish recovery result atomically]
    C -->|Construction or preservation failure| B[Publish reflected graph with fallback label]
    U --> E[Existing Benchmark v4 evaluation]
    P --> E
    N --> E
    B --> E
    N --> H[Independent documentary review]
    B --> H
```

The recovery Run reuses the retained outputs through the Reflector publication step. Independent review receives the complete original flag inventory, including skipped and failed flags and proposals withheld at fallback.

## Input and lineage boundary

Verify the retained Run using the existing manifest, authorization, shared reservation, sealed receipt, and deterministic replay machinery. Verify the Exact-Edge v2 design, its Parallel Discovery parent, both worker receipts where applicable, the publication checkpoint, and the frozen Source commitments. Reconstruct the verified decisions against the original Reflector packet. Version the new origin commitment separately and bind, per Observation, the reflected Run and plan, the underlying Parallel Discovery lineage, the ordered Source digest, the reflected graph and attributed candidate digests when published, and the Reflector request, receipt and verified decision digests where available. Carry inherited publication status as an operational fact.

The existing [Benchmark v4 verifier](../../private_client_graph/research/benchmark_v4_run.py) takes a workload containing answer keys. Use it from the benchmark-side adapter to verify historical lineage and project a strict, Source-only recovery origin. The recovery executor consumes that projection and its lineage commitments. Its contracts and dependencies exclude `BenchmarkWorkload`, `ResearchInput`, expected graphs, proof routes, evaluation labels, and reviewer records. The execution adapter supplies published or unavailable as a technical outcome, independent of scored correctness. Evaluation consumes graph publications and recovery audit records after publication. No evaluation object enters the recovery executor, scanner, planner, or reassessment. Material embedded in Sources is documentary data.

Bind each flag to the origin Run, Observation, Reflector decision ID, and exact canonical relationship key. Resolve the decision ID against the original Parallel Discovery packet. It is local to that packet. Confirm that the relationship still exists in the published reflected graph, using the canonical relationship key and the existing directed and symmetric identity rules. Use the exact flagged endpoints, relationship type and direction in requests. Present the planner and reassessor with an opaque flag ID. Use the frozen Observation order followed by the original packet's numeric relationship order for processing and replay.

## Stage contracts

Use strict, versioned schemas with a single response per request. Reject extra fields, missing required fields, blank text, unknown IDs, duplicates where prohibited, and values outside the frozen limits. Record structural and documentary outcomes separately. Each reasoning stage receives only the flagged relationship, its Reflector rationale and verified citations, all original Evidence attached to that relationship, and any documented cutoff information present in this material. Keep the three quotation origins visible. The reassessor also receives the plan and search record described below. Of the recovery stages, only the scanner receives the complete ordered Source list. Other relationships, bulk worker outputs, panel selection notes, and evaluation materials stay outside both reasoning requests.

The current planning prompt shows populated search and skip examples with `decision` as the sole
top-level key. DeepSeek Chat Completions receives its JSON-mode setting in the transport envelope.
Strict local validation rejects a response that includes that setting in the answer. The planner
judges whether the missing fact is specific and bears on the exact relationship. Code checks shape,
length, hints and flag identity.

The reassessment prompt shows one complete JSON example for each of `confirm`, `remove` and
`unresolved`. Each answer places every field inside the required `decision` object. Strict parsing,
passage and quotation verification, and documentary decision requirements apply to all versions.

| Stage | Contract |
| --- | --- |
| Planning input | Flag ID and the relationship-scoped record. Use Source attribution for original Evidence and Reflector citations. A documented cutoff may be expressed in a quotation. Preserve that qualification and leave an absent cutoff unspecified. |
| Planning response | Echo the flag ID. Return `search` with one concrete question about the decisive fact and one or more typed search hints, or `skip` with `no_specific_fact` or `rationale_mismatch` and a short explanation. A well-formed question remains eligible even when the answer may be absent. The planner judges whether the question actually bears on the relationship. Software verifies the flag binding, shape and limits. |
| Search input | Validated missing fact and bounded hints of kind `name`, `alias`, `document_reference`, `clause_identifier` or `phrase`, plus the complete ordered frozen Sources. Search uses the hints as data. |
| Search output | Freeze the search version and limits, searched Source IDs in order, eligible hit counts, omission counts, and returned passages. Each passage has a stable ID, Source ID, original character offsets and exact text. Record hint IDs and match types, including partial-reference hits, together with caps reached and hits omitted by those caps. The report describes lexical matches and coverage limits. |
| Reassessment input | The planning input, the missing fact, frozen hints, exact returned passages and documented limitations. Include empty results when the scan completed with zero hits. |
| Reassessment response | Echo the flag ID. Return exactly one `confirm`, `remove` or `unresolved` outcome, with a concise rationale. `confirm` and `remove` require one or more distinct returned passage IDs and an explanation tying the passages to the decisive fact and the prior Evidence. `confirm` may propose attachments. `unresolved` records one reason from `no_passages`, `irrelevant_passages`, `insufficient_passages` or `unresolved_conflict`. It may cite retrieved passages for inspection. |

A retrieved passage may establish one component of a documentary argument when read with other passages or existing Evidence. For example, C2's deed identity and operative joint delivery by the cutoff are distinct questions. A retrieval miss, truncated search, ambiguity, or a plausible competing interpretation supplies no affirmative grounds for a change. A successful scan with zero returned passages still leads to the one reassessment attempt for that eligible flag. Its only valid outcome is `unresolved` with `no_passages`. A scan integrity or execution failure preserves the flag with a technical diagnostic and ends that cycle.

The proposed v1 response limits are 1,000 characters per missing fact or reassessment rationale, 500 characters per skip explanation or attachment explanation, and four proposed attachments per confirmation. A proposed quotation is bounded by the containing passage. Keep any observations about a different relationship in the retained rationale or diagnostic record, outside the graph mutation contract.

### Recommended v1 matching defaults

Freeze these defaults in the recovery execution commitment. Variations after a pilot require a separately identified experiment.

- Admit up to eight nonblank hints of up to 160 characters each. Scan every frozen Source in its original order. Use escaped, case-insensitive literal matching for typed hints. For identifier tokens, require token boundaries so a substring of a longer reference does not count.
- For `document_reference` only, allow one literal obscured character `?` in a Source token to match one alphanumeric character in the hinted reference at the same position. Require at least four other matching alphanumeric characters and matching separators. Retain the original text and label the hit as partial. For example, return `PD-68?4-R` for the hint `PD-6834-R` without resolving which reference the document means.
- Rank hits by literal document or clause reference, partial document reference, then other literal hints. Break ties by original Source order, start offset, end offset, and hint index. Use at most 400 original characters on either side of the hit, with a total window maximum of 960 characters. Use zero-based, half-open Unicode character offsets over the original Source text. Deduplicate identical windows and count a hit as covered if its span is contained in an accepted passage.
- Admit at most three passages per Source and twelve per flag. Continue scanning to quantify omitted hits. Present the chosen passages in Source and offset order. Retain omissions by Source and limit, including whether each admitted hint returned a passage. The search makes no provider calls, maintains no persistent index, and does not use earlier worker quotation selection as a filter.

## Evidence, mutation, and publication

Before reassessment, verify every returned span's Source ID against the frozen bundle and `source.text[start:end]` against the retained text. A proposed attachment specifies a returned passage ID, a nonblank verbatim quotation within that passage, and the reason it supports the exact relationship. Derive its Source ID and occurrence offsets in software. Verify the quotation again against the original Source. References outside the returned passages fail validation. Mechanical checks establish attribution, existence, and permitted scope. The reassessor judges relevance and documentary sufficiency.

Canonical Evidence identity is the exact `(Source ID, quotation)` pair. Retain the provenance of the existing attachment, Reflector citation, and search occurrence separately even when their text overlaps. A quotation already attached to this relationship adds no attachment and may still be cited in the reassessment audit. A new attachment records its originating flag, missing fact, search passage and reassessment receipt. Keep that provenance in the recovery audit. Use canonical graph construction for Evidence IDs and relationships.

| Flag outcome | Published effect if aggregate construction succeeds |
| --- | --- |
| Valid `confirm` | Keep the relationship and clear its unresolved flag. Add only validated supporting attachments, if proposed. Original attachments remain intact. |
| Valid `remove` | Remove the exact relationship after an affirmative documentary exclusion. Remove its graph attachments with it. Evidence shared by surviving relationships remains attached to those relationships. Keep all removal citations in the audit. |
| Valid `unresolved` | Carry forward the relationship, Evidence and flag. Record whether the scan found nothing, the material was irrelevant or insufficient, or documentary conflict persisted. |
| Valid planning skip | Carry forward the relationship, Evidence and flag. Record the skip reason. Make no reassessment request. |
| Planning, scan or reassessment failure | Carry forward the relationship, Evidence and flag. Retain the technical diagnostic, including invalid citation, contradictory response, provider failure, or uncertain reservation where applicable. Reject the whole proposed change for that flag if any part fails. |

Apply validated proposals in frozen order after all flags for the Observation reach a retained outcome. Reject all proposals for a conflicting canonical target and retain diagnostics for those flags. Apply independent, valid proposals for other targets. Construct the final graph from the reflected attributed candidates using the existing canonical builder. Verify that the relationship set is exactly the reflected set less validated removals, all surviving original Source–quotation attachments are preserved, and all new attachments are the validated additions for confirmed relationships. Verify the ordered Sources and hashes again. Compare relationship keys and Source–quotation pairs since canonical IDs can be regenerated.

Publish the resulting graph and applied flag state as one Observation result. If construction or a final preservation check fails, publish the original verified reflected graph and flags with an explicit `fallback` outcome. Retain every unapplied proposal and failure diagnostic. A lineage or origin integrity failure prevents execution and publication from that origin. An unavailable but valid inherited Observation remains in the planned roster.

For reporting, a **fully recovered** Condition has applied `confirm` or `remove` outcomes for all its original flags. A **partially recovered** Condition has at least one applied resolution and at least one flag still open. An **unchanged** flagged Condition has zero applied resolutions. **Fallback**, **no flags**, and **inherited unavailable** are separate statuses. These statuses describe publication and application of decisions. Documentary correctness is assessed downstream. Report stage completion and failures separately, including valid skips and valid unresolved verdicts.

## Execution commitments and replay

- Freeze origin commitments, ordered flags, one planning slot and one conditional reassessment slot per flag, both prompts and schemas, effective model and transport settings, matching behavior, graph application rules, budget envelopes and the invocation and task ceilings. Use a deterministic attempt ID for each flag and stage. Process flags independently with one request per stage, sequentially for v1. A valid skip leaves its reassessment slot unused.
- Freeze exact planning packets and their request digests before live authorization. Reassessment packets depend on sealed planning outcomes. Commit the deterministic packet-derivation rules, exact caps and reserved slot identities before authorization. After search, materialize and hash the exact derived request before reserving that reassessment slot. Verify it again on replay. If a packet exceeds its approved envelope, record an explicit failure and preserve the flag.
- Reuse the immutable bundle, plan authorization, shared task ledger, reservation, receipt and continuation mechanisms. Reserve before dispatch. Seal the response and usage or technical outcome and retain validation separately. An unsealed reservation counts against the cap and becomes uncertain on continuation. A failed or uncertain attempt never redispatches. Only unused eligible slots may continue under the original authorization. Verify sealed stage outputs and reconstruct missing derived records through deterministic replay. A request, receipt, search result, graph, or lineage mismatch fails replay and leaves the retained record intact.
- Reuse the current DeepSeek Flash transport and model settings as the starting default for both stages, with distinct prompts, schemas, stage identifiers and token envelopes. Sharing a model keeps the treatment small. Independent documentary review supplies the separate check. Freeze effective transport settings, including disabled retries, before any authorized call.

## Experimental comparison

**Primary contrast.** Pair each recovery Run with the exact retained Reflector Run it extends. Verify the ordered benchmark scope, Plan and Source digests, and per-Observation upstream lineage. Include every Observation, with unavailable graphs represented under the existing scorer. Label inherited Parallel Discovery and Reflector failures separately from new recovery failures and fallback. Report each parent pair and any summary across pairs using the established aggregation conventions. Keep repeated Conditions linked to their Matter when interpreting the small panel.

**Hypotheses.** A targeted search can identify a passage that supports or excludes an existing uncertain relationship or can supplement its Evidence. It may also return plausible but insufficient passages, lead to unjustified confirmations or removals, or add cost without changing the graph or Evidence. Compare documentary resolution and graph or Evidence changes separately. The matched design measures the recovery package, including planning and reassessment. Estimating the isolated effect of search would require a second-look control arm. Improvement, regression, and no change are all informative. This is a development diagnostic on previously inspected Conditions.

**Benchmark metrics.** Retain Qualified Graph F1, Evidence-Adjusted F1, Evidence Support, Proof Completion, and Multi-Source Evidence Coverage under the existing Benchmark v4 rules. Report graph TP, FP, FN, precision and recall alongside F1. Preserve all 34 qualified Conditions per Run for primary graph scoring, the mixed 35-Observation diagnostic, and the existing evidence denominators of 71 formal targets and 30 Multi-Source targets. Keep U8's separate consensus scope. Compare semantic evidence deltas only under the existing compatible, completed evaluation rules. Disclose exact-only, pending, warning or incomparable states and retain fixed-denominator diagnostics. Semantic evidence equivalence remains model-assessed and has no independent human validation. See the [Benchmark v4 scoring workflow](../workflows/benchmark-v4.md) and [evidence comparison rules](../workflows/semantic-evidence-diagnostic-v1.md).

**Flag and delivery metrics.** Account for all seven original flags, including planning attempts, eligible plans, skips and failures, search execution and truncation, exact passages verified, reassessment attempts and valid outcomes, and final applied decisions. Distinguish a located passage, an attachment added to an existing relationship, and a documentary resolution. Report actual false positives removed and true positives lost against the benchmark reference, new distinct Evidence attachments, justified and unjustified confirmations and removals, remaining uncertainty, impacts withheld at fallback, and Condition delivery results. Report incremental provider attempts, tokens, measured latency and cost by stage, with unknown usage shown as unavailable and inherited spend reported separately.

### Independent documentary review

Freeze a minimal worksheet rubric and the seven-flag inventory before running the pilot. For each flag, record the original uncertainty, whether the planner's question concerns the exact relationship, the passages and existing Evidence, their bearing on the missing fact, and an assessment of `supports`, `excludes`, `still_uncertain` or `indeterminate`. Record any omitted qualification found in the full frozen bundle. Preserve Source references, reviewer identity and the rationale in evaluation custody.

Present the documentary packet with the final model verdict and its rationale masked. Record the assessment before revealing them. The reviewer can consult the complete frozen Sources and can record whether the scoped packet alone was sufficient. Reveal the verdict after that record is fixed and compare separately against the documentary assessment and the Benchmark v4 graph reference. Mark an unjustified clearing when confirmation lacks sufficient documentary grounds even if the surviving relationship agrees with the benchmark. Keep genuinely indeterminate judgments visible and separate from justified and unjustified counts. For skips and failures, review whether an investigable question was available and record that no verdict was applied. Review withheld proposals as diagnostics and count only applied outcomes in publication metrics. Reuse an existing worksheet if suitable. Keep the rubric, worksheets and labels outside all recovery inputs and subsequent model tuning for this experiment.

## Proposed frozen pilot

Use all verified flags from the two Exact-Edge v2 Runs in the [matched No-Echo campaign](reflector-no-echo-ablation.md#full-matched-comparison). The first, `e484c44ac23f56c3afdf710f746508aa`, extends Parallel Discovery Run `ac9955fac27b5e5ca243d4daffe37579`. It published 25 of 35 Observations, with eight inherited failures and two Reflector failures. The second, `34e041c824aa5e628dd6eab1390fa71f`, extends `0b0fbbcfd36d597e9979df9a9dd21f79`. It published 24 of 35 Observations, with ten inherited failures and one Reflector failure. Both graph stages and their lineage replay offline. All seven flags below remain in the pilot even if no search runs for some of them.

| Exact-Edge Run | Condition and ID | Flagged relationship | Selection dimension |
| --- | --- | --- | --- |
| First | C2 `r009` | Rhea Marden, `beneficiary_of`, Alder Quay Settlement | Competing settlement identities, an obscured deed reference and multi-document delivery conditions. |
| First | W000 `r002` | Iona Fellis, `trustee_of`, Alder Basin Trust | Conflicting accounts at the same checkpoint. Candidate for irreducible documentary ambiguity. |
| First | R000 `r005` | Petra Mowbray, `trustee_of`, Tern Lantern Trust | Certificate coverage and whether a genuine missing fact can be stated without citations in the flag. |
| First | R000 `r006` | Rhea Alder, `beneficiary_of`, Tern Lantern Trust | Candidate for resolvable ambiguity through complementary trigger, cutoff and witness records. Also exercises multiple flags in one Observation. |
| Second | T000 `r002` | Elara Venn, `parent_of`, Jules Aster | A record confirms printed content. A reader could overinterpret it as proof of parentage. |
| Second | W000 `r006` | Neve Caldrin, `trustee_of`, Alder Basin Trust | The flag rationale discusses a different person's trusteeship. |
| Second | AG001 `r002` | Oriel Marden, `beneficiary_of`, Mereglass Trust | Partially overlapping evidence of a negative event across two reporting channels and a precise time window. |

These dimensions come from the retained flags. Resolution within the Sources is a hypothesis. Use a provider-free example with known resolvable ambiguity to test the implementation. If the seven real flags contain no resolvable example, report the pilot coverage gap without substituting a case after the Run. Freeze the ordered selection rationale in evaluation custody. Recovery requests contain the operational inputs only.

Use the [independent documentary review worksheet](evidence-recovery-review-worksheet.md) after recovery. The freezer verifies both retained origins, seven exact planning packets and worst-case rendered reassessment bounds against the same Sources. It records the 8/6 split, stage limits, financial ceiling and digest in a packet with zero spending authority.

```sh
uv run python -m private_client_graph.research.recovery_pilot \
  --root RETAINED_ARCHIVE --custody BENCHMARK_CUSTODY \
  --pricing PEAK_PRICING_JSON --output PRIVATE_PILOT_JSON
```

Run the revised freezer from the clean implementation revision. It binds the packet to that
revision, the existing task identity, and the rule for deriving reassessment requests from valid
plans and deterministic search records. The new preflight bound accounts for the existing cap of
three passages per Source and for the Source span needed by a matching hint. The input and output
dispatch caps stay at 32,768 and 2,048 tokens. Use `--verify PRIVATE_PILOT_JSON` in place of
`--output` to reproduce each packet with its frozen prompts and envelope calculation.
Keep the approval packet and filled worksheets in private evaluation custody.

### Budget and execution gates

| Phase | Authority and bounds |
| --- | --- |
| **1. Provider-free implementation** | After implementation approval, use fixtures and sealed receipts. Zero new provider attempts. Deliver the frozen origin inventory, replay evidence, request envelopes, and a dry-run pilot approval packet. |
| **2. Paid pilot** | Separately approve at most **14 new attempts** across both treatment Runs, with up to seven for planning and seven for reassessment. The first Run has an eight-attempt ceiling and the second a six-attempt ceiling, under one shared task cap. The proposed pilot has zero discovery, Reflector, retry, and new evidence-judge attempts. Run deterministic Benchmark v4 and exact Evidence reporting on both arms and review all flags independently. Report any semantically assessed historical scores separately under the existing comparison rules. |
| **3. Full Benchmark v4 comparison** | Separately authorize and freeze the matched treatment workload and any new evidence-judge ceiling. Compare retained Parallel Discovery, retained Exact-Edge Reflector, Evidence Recovery, and retained Hybrid Reconciliation. The first two identify the upstream sequence and the incremental treatment effect. Hybrid is an existing architectural comparator, with lineage differences disclosed. Identify reused pilot receipts. Reusing the same two parents and flags extends the evaluation of the pilot treatment and shares its observations. |

For v1 start with separate per-request ceilings of 32,768 input and 2,048 output tokens for each model stage. Reuse the existing JSON-mode request-envelope approach for provider-free preflight. Verify the bound against the frozen rendered prompts, documentary packets, transport framing and maximum search payload. Enforce the output cap in transport. Freeze the per-stage caps and peak rates in the approval packet, and report oversized requests as failures with no dispatch. Review any revision to the caps before authorization. Use undiscounted input and output rates for a maximum charge per attempt, multiply by each stage ceiling, and sum across stages. With these defaults and a shared model the pilot ceiling is `14 × (32,768 × input rate + 2,048 × output rate) / 1,000,000` at per-million rates. Fix the actual priced ceiling only after verifying the configured peak rates at pilot authorization. Count attempted calls and unsealed reservations. Credit cache savings and reused receipts in observed usage only. For a later semantic evidence assessment, freeze its separate cost and call ceiling with the existing judge bounds and authorized reuse rules. The current bound is 71 judge attempts per newly assessed Run before any compatible reuse.

## Research Workbench scope

Register one separately runnable local Workbench Agent Design with ID
`parallel-discovery-reflector-evidence-recovery`. Design version 3 uses the same planning prompt as
design version 2 and adds the explicit reassessment examples. The two completed pilots remain
replayable with their original prompts and receipt outcomes. All versions share the strict response
schemas. Offer verified Exact-Edge origins in
the selected Experiment. Each treatment Run requires its own Run authorization under the
applicable shared task cap. Retained parent authorization confers no new spending authority.
Show the retained origin, original flag count, conditional planning and reassessment ceilings,
token and spend caps, and any separately authorized evidence assessment in the Run review.
Use the existing preview, approval, stop and continue workflow. Provider-free execution uses
fixtures or retained receipts and consumes no live authority.

Extend the existing [retained stage output projection](../../private_client_graph/workbench/reflection_inspection.py) with a recovery audit and links to the retained Reflector and Parallel Discovery origins. Show the exact targets, missing facts, hints, Source spans, limitations, response and validation details, publication outcomes, and provenance of applied or withheld additions. Include per-stage usage. Distinguish a valid unresolved result, technical failure and fallback. Add the explicit Reflector-to-recovery pairing to the existing matched comparison, with graph and evaluation summaries still derived in Python. Use the established artifact-backed Workbench boundary and typed contracts. Frontend work follows the separately approved Workbench design under [ADR 0010](../adr/0010-keep-research-artifacts-authoritative.md). No practitioner integration or new evaluation UI is needed for the independent review worksheet.

## Provider-free acceptance tests

| Area | Cases to cover |
| --- | --- |
| Origin and lineage | Replay both pilot origins and reproduce the seven flags. Refuse substituted graph, decisions, receipt, changed Source text or order, and incompatible Reflector version. Preserve inherited unavailability and make no calls for a published graph with zero flags. |
| Evaluation isolation | Capture actual model messages and scanner inputs using sentinels in expected edges, proof routes, review records and evaluation metadata. Show those values cannot reach recovery. Show the same Source-only origin produces identical recovery requests when evaluation records vary, and exercise recovery with evaluation custody unavailable once the verified origin has been projected. |
| Planning | Valid C2-shaped question, valid no-fact skip, W000-shaped mismatch skip, schema and flag-ID errors, hint limits, planning provider error and reserved-but-unsealed attempt. Keep every flag in the retained inventory. |
| Search | Exact identity, alias and clause hits, permitted obscured reference, rejection of a longer token or incorrect position, complementary passages from different Sources, repeated text with distinguishable offsets, Unicode offsets, equal-rank ordering, caps, omitted hits, no hit and wrong Source hash. Replay yields byte-identical search records. |
| Reassessment | Confirm with and without an attachment, affirmative removal, incomplete cutoff evidence, unresolved contradiction, irrelevant passages and no passages. Verify one reassessment attempt even for an eligible empty search, zero after a valid skip, and no retry after failure or uncertainty. Reject conflicting fields, unknown passage IDs, fabricated quotes, and any attempt to mutate the wrong target. |
| Evidence and graph | Correct attribution across Sources with identical text, no extra attachment for a duplicate on the same relationship, retained lineage when a worker or Reflector also cited the quotation, additive-only updates and preservation of shared Evidence after removal. Assert the exact expected relationship and attachment sets after canonical IDs are regenerated. |
| Multiple flags and publication | Apply a valid decision alongside an invalid or uncertain result on another flag. Reject conflicts deterministically. Apply none of a flag's proposed changes when any proposed attachment fails validation. Force final construction and preservation failures and verify atomic, labelled fallback with original flags, graph and Evidence. |
| Accounting and replay | Freeze distinct attempt IDs, request digests and ceilings. Reject over-budget or mismatched calls before dispatch. Resume from a plan receipt, search record, reassessment receipt and missing derived result. An uncertain reservation stays counted. Replay yields identical operational outcomes without provider dispatch. |
| Reporting and compatibility | Separate located, verified, attached, applied, withheld and independently adjudicated outcomes. Preserve fixed Benchmark v4 denominators. Exercise statuses in Workbench preview and retained outputs. Replay original Reflector v1, Exact-Edge v2 and No-Echo v3 without changing prompts, serialized commitments or results. Keep Parallel Discovery and Hybrid Reconciliation independently runnable. |

## Implementation handoff

1. After explicit architecture and implementation approval, branch from updated `main`. Add the versioned Source-only origin projection and typed stage contracts. Prove the boundary with historical replay and captured request tests before adding live dispatch support.
2. Implement deterministic search, quotation checks, per-flag change validation and final graph publication. Reuse [canonical graph construction](../../private_client_graph/graph.py), existing relationship keys and exact Source verification. Keep the recovery orchestration in research code, outside the shared analysis and evaluation pipelines.
3. Wire the new Agent Design to the existing [reservation and accounting](../../private_client_graph/research/live_accounting.py) and [observation](../../private_client_graph/research/runner.py) paths. Exercise both model stages using a substituted provider. Use the existing retained review code as a reference for reuse of primitives. Its one-attempt-per-Condition workflow does not express this design's per-flag slots.
4. Add the reporting and Workbench slice within the approved scope. Prepare the worksheet and pilot approval packet in private evaluation custody. Run `uv run pytest`, the relevant Workbench tests, and the final-diff quality gate before the implementation handoff.

The matching caps, initial model settings, request envelopes, sequential dispatch, design ID, and exact-only paid pilot evaluation are proposed defaults. The remaining gates are approval to implement, approval of the Workbench UI scope, approval of the frozen pilot and its spend ceiling, and separate approval of a full Benchmark v4 campaign. A paid approval binds the exact frozen workload and budget for that phase.
