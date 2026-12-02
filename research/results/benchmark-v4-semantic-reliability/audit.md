# Benchmark v4 Semantic Evidence reliability

## Root cause

The four-Run assessment used one judge request per formal proof target. A request contained every eligible same-Source member–quotation pair for that target, all permitted occurrences and context, and the exact-context inspections. Reuse required a validated receipt for the matching target ID, Source map and complete request digest. Adding Evidence changed the packet and could also renumber the quotation, Source and occurrence labels. Matching inherited quotations by original Source ID and verbatim text found no removed attachments. The reuse key still changed because it named the whole request.

The 68 control judgments all validated. The treatments reused 42 target judgments and attempted 25 new requests. All 25 had sealed receipts, 24 validated, and none failed at the provider or was retried. The preflight and results distinguish three effects.

| Failure | Retained evidence | Cause |
| --- | --- | --- |
| Lost credit without reassessment | Arm 1 A0 (14,761) and AG000 (14,997), and arm 2 AG000 (13,918) exceeded the 12,000 input envelope | The limit applied to the entire target. AG000 went from 4/4 to 0/4 in each arm. The existing exclusion preserved the envelope and discarded the whole target's opportunity for new semantic credit. |
| Different verdicts on the same text | Arm 2 T000 lost M3 as its packet grew from 1 to 2 pairs (request digest `1c3c7770…` to `fa962b31…`). O000 lost M1 and M5 as its packet grew from 6 to 9 pairs (`e1baddc0…` to `e35f4bcd…`). | The reuse boundary forced new model decisions on unchanged inputs. Their different verdicts establish instability under changed packet composition. The retained observations cannot isolate stochastic variation from other comparisons in the packet. |
| Invalid response | Arm 2 E000 cited a full-name verification sentence to a before-span containing file metadata | The validator correctly rejected the citation. Request-level validity discarded the other pending decisions in that response as well. Exact M1 retained credit. |

The official comparison required two compatible, complete assessments. It correctly withheld the paired result because each treatment had assessment failures. The historical descriptive proof counts were 40/71 in both arm 1 Runs and 38/71 in both arm 2 Runs. The original documentary gate and failed progression verdict still govern Evidence Completeness.

## Documentary adjudication

This provider-free review joined judgments to the exact approved member and the original attributed quotation. For material omissions it checked the permitted neighboring spans and the other approved proof routes. These findings concern the disputed relationships and leave the historical receipts and scores intact.

| Condition | Documentary finding under the existing contract |
| --- | --- |
| D1, Nia Bell | Arm 2 control M1 legitimately covered the instrument reference PI-67Q4, clause 4.2 and the 12 October effective date. Treatment attached that member exactly. Treatment's M2 approval for the designation alone omitted the replacement act and Tess Calder's signature, capacity and date. Treatment's M5 approval for the Variation Officer power excerpt omitted the separate rule governing pre-effective-date signature. The inherited companion excerpts were separate Evidence, so neither M2 nor M5 qualified. M3's earlier beneficiary provision and M4's express appointment of Calder were absent from the relationship's attachments. A signature claiming a capacity supplies no appointment. Documentary review supports one of five members. |
| AG000, Oriel Marden | In both controls the portal nil lines omit the continuity, window or receipt scope needed to establish a complete negative record. The longer arm 2 paper register extract gives dates and nil entries, but omits the checked consecutive numbered register and its coverage limitation. The beneficiary-trigger excerpts omit the operative definition of a qualifying nomination, including accepted, timestamped delivery through the two routes, and the window/exclusions or provenance in the approved Sources. Separate treatment attachments add some missing details without forming complete single excerpts for these members. The two over-limit treatments establish missing judgments. The earlier 4/4 awards overstate the documentary support. |
| T000, Elara Venn and Jules Aster | M1 and M2 remain exact. The inherited issuer-reference row gives the two proposed identities, but omits the worksheet's date, provenance and express qualification that checks were outstanding and the entries recorded nothing observed. The added undated excerpt supplies the qualification without the row. The treatment's Partial judgments are consistent with the contract. The control's standalone claim of an exact match for M3 was incorrect. |
| O000, Nora Beck | The inherited continuation sentence omits the dated deed, settlor's appointment power and the operative retirement and appointment language required by M1. The inherited acceptance excerpt really is exact M7. For M5, neighboring text states the initial appointment by Iris Fen, but that supplies the appointment act and authority missing from the acceptance excerpt. The additional effect excerpt describes a distinct trustee transition. The treatment's M1/M5 downgrades are justified, and exact M7 leaves the best approved route 1/2. |
| E000, Orla Virell and Soren Talloway | M1 is exact. The two witness excerpts containing the complete dated confirmation support M2 and M4. For M3, the added letter really contains both exact ID–name mappings. Its relationship disclaimer limits the letter to identity verification, which is the approved member's role. The judge incorrectly expected M3 to establish parentage and cited the disclaimer outside the named span. These findings establish a plausible four-member route for separate documentary review. They confer no historical semantic credit. |

### Separate judge-quality experiment

The v1 and v2 validators can check completeness of the response, IDs, occurrence coverage and verbatim citations. They cannot determine from the response alone whether the judge missed a substantive condition, incorrectly treated authority as incidental, or supplied a missing operative act from nearby context. Retaining a validated decision controls comparison variability and can preserve a mistaken decision. A separate experiment would use these cases and independently adjudicated controls to measure false equivalence for conditions, authority, attribution and negative-record scope. Its rubric, budget and any prompt variants require their own approval.

## Implementation specification

- Version the assessment as `pcg-semantic-evidence-pair-v2`. Keep the matching criteria and registered prompts. A single request contains one semantic pair or one previously eligible exact-context inspection. This gives each judgment one documentary input and removes dependence on its neighbors.
- Commit the Benchmark v4 scope, qualified reference and deterministic scorer, observation origin, formal target and relationship, required member, attached verbatim quotation, original Source ID and frozen Source hash, and every allowed occurrence and span. Commit the judge settings, prompt, transport endpoint and token limits. Packet labels are stable across graph revisions and translate back to the Run's display IDs after response validation.
- Admit compatible sealed judgments before allocating paid slots. Deterministically order the remaining semantic pairs before optional exact-context inspections. Retain an explicit unassessed outcome for each comparison outside the input or Workbench call ceiling. Each attempt reserves once in the existing ledger, seals its own receipt and retains provider and parse errors individually.
- Aggregate the union of exact and validated Equivalent member credit per target. Calculate coverage for each approved Sufficient Evidence Alternative and take the best route. Compatible inherited credit survives pending, failed and oversized siblings. Exact-context flags remain visible and exact scoring follows its existing deterministic rule. Treat pending and failed assessments as ineligible for official paired reporting.

## Offline replay and compatibility

1. Replayed the four historical graph Runs with archived repository commit `32cb89799e0bc788152a041a68513855d5244202`. Each produced 71 inputs exactly equal to the corresponding sealed v1 assessment. The treatment manifests use the on-branch Completeness schema. On current `main` their upstream replay requires that archived revision.
2. Replayed the retained v1 result with the patched evaluator and compared it byte for byte with the original `matched-results.json`. This verified original plan digests, receipt and ledger seals, accounting, target results and withheld comparisons. Main previously rejected the `matched_prompt_sha256` field written by the original supplemental runner.
3. Rebuilt the pair inventory from the four pinned v1 assessment digests and original Run manifests. The import verified all Sources and quotations against the present frozen custody, rederived the allowed context and proof routes, and preserved the v1 judge prompt chosen for the experiment. The v2 Workbench default uses the repository's existing compact prompt. V1 observations and the two prompt encodings remain separately identified.
4. Published and verified the first executable phase offline. The report shows 131 planned requests, zero reserved or completed attempts and a US$4.15008 phase ceiling. Later phases bind the first sealed judgment for shared pairs and depend on complete predecessor receipts.

The matched pairs share 126 request identities in arm 1 and 125 in arm 2.
All four arm 1 and all five arm 2 AG000 control requests remain eligible in
treatment. In arm 2, all three T000, seven O000 and four E000 control requests
for the disputed relationships remain eligible with the same keys. D1 keeps
11 shared requests, with exact M1 credit now replacing its semantic comparisons.

The historical package is in private custody at `runs/parallel-discovery-2026-11-30/reports/evidence-completeness/full-matched-v4/semantic-evidence-assessment`. The [supplementary packet](supplementary-plan.json) lists the immutable inputs and request commitments. [Evaluator workflow](../../../docs/workflows/semantic-evidence-pair-v2.md)
