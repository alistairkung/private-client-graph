# PCG evaluation methodology

**How accurately does PCG identify private-client relationships, and how completely can it
substantiate them using documentary evidence?**

A relationship graph can correctly identify a parent or trustee while omitting the passages a
practitioner needs to verify identity, authority, timing or an operative condition. PCG
measures relationship recovery and evidence recovery on the same final graph. A relationship
can count as correct even when its approved proof is incomplete.

| Metric | What it measures | Calculation and scope |
| --- | --- | --- |
| Graph F1 | Recovery of expected relationships and avoidance of extra ones | Pooled edge counts across 34 qualified Conditions. Combined Graph F1 adds U8 for 35 inputs. |
| Evidence-Adjusted F1 | Qualified Graph F1 with a penalty for incomplete formal proofs on recovered edges | The same qualified counts, with $\alpha U$ added to the denominator |
| Evidence Support | Whether PCG recovered any approved evidence member for a formal target | Targets with at least one matched member / 71 |
| Proof Completion | Whether PCG recovered a whole approved proof for a formal target | Targets with at least one complete approved alternative / 71 |
| Multi-Source Evidence Coverage | How much of the best approved route PCG recovered on targets that require multiple Sources | Sum of best per-target matched-member fractions / 30 |

## Benchmark population and execution

Benchmark v4 begins with an approved synthetic Source set. Its 35 inputs span 20 Matters. The
qualified cohort has **34 Environment Conditions across 19 Matters**, inherited from Benchmark
v3's frozen admissions and Evaluation Protocol v1. Each Condition has its own ordered Sources
and documentary key. The key contains expected edges, ordinary evidence annotations where
applicable, and approved Sufficient Evidence Alternatives for selected relationships. The same
relationship can count again in a different Condition. Matched variants within a Matter share a
documentary history.
[Benchmark v4 manifest](../private_client_graph/research/benchmark-v4.json),
[workload verification](../private_client_graph/research/benchmark_v4.py),
[Evaluation Protocol v1](../benchmark_v3/EVALUATION-PROTOCOL-v1.md).

The qualified cohort contains **113 expected relationship instances**. Of these, **71** are
formal proof targets. The other **42** have ordinary supporting-evidence annotations and
participate in graph scoring. Their keys lack formal sufficient-proof routes, so the four
evidence metrics draw no inference about their support. **30 of the 71** are multi-source
targets, meaning every approved alternative for each of those targets uses more than one
distinct Source. The other 41 targets can complete at least one route using a single Source.
[Reference and evidence contracts](../benchmark_v3/replay_evidence.py),
[assessment population and multi-source validation](../private_client_graph/research/semantic_evidence/inputs.py).

The additional input, **U8**, has 65 Sources and a distinct consensus reference. Ten
independently elicited blind AI reviews voted on graph propositions. The frozen threshold was
six affirmative votes. Six relationships received all ten votes and passed separate Source-body
evidence adjudication. Four other propositions received zero votes and supply no true-negative
denominator. U8 adds six expected edges to the combined graph population, for **119** total. It
has a separate exact citation-overlap diagnostic on constructed graphs using the edge, Source
ID and quotation. It supplies zero formal targets. Panel agreement can reflect shared model
biases. U8 measures one large Matter against this reference.
[Benchmark v4 reference methodology](workflows/benchmark-v4.md#reference-methodology),
[U8 validation and scoring](../private_client_graph/research/benchmark_v4_scoring.py).

For each planned input, the Workbench follows this sequence.

1. Execute the selected Agent Design on the frozen Sources. A paired Resolver design can reuse
  a verified extraction and apply endpoint edits before construction.
2. Validate and construct one final canonical graph per input. Canonical construction pools
  attributed evidence on each relationship.
3. Compare graph edges against the frozen reference. Reference data stays on the evaluator
  side.
4. Grant exact credit for approved Source–quotation pairs attached to the correct edge.
5. Ask DeepSeek Pro to compare eligible same-Source quotations with their unmatched approved
  members.
6. Combine exact and accepted semantic matches, then test each approved alternative
  independently.
7. Publish the five metrics when the unified evaluation settles.

Benchmark v4 Agent Designs configure DeepSeek Flash (`deepseek-flash`) for extraction with
provider-default temperature, disabled thinking, a 90-second timeout and zero retries. The
Practitioner Application also defaults to `deepseek-flash` and reads its model from
`DEEPSEEK_MODEL` when configured. The benchmark evidence-equivalence judge uses DeepSeek V4 Pro
(`deepseek-v4-pro`), temperature 0, disabled thinking, a 90-second timeout and zero retries.
Its decisions affect only evidence credit.
[Agent Designs](../private_client_graph/research/agent_designs.py),
[practitioner model configuration](../private_client_graph/application/proposal_config.py),
[provider settings](../private_client_graph/research/provider.py),
[judge settings](../private_client_graph/research/semantic_evidence/assessment.py),
[Workbench execution](../private_client_graph/workbench/worker.py).

## Metric definitions

### Graph F1

Within each Condition, PCG resolves graph IDs to exact endpoint names and compares the tuple of
source name, relationship type and target name. It sorts endpoints for `spouse_of` and
`sibling_of` and preserves direction for other types. Duplicate semantic edges count once. A
relationship in both sets is a true positive (TP). A predicted edge outside the reference is a
false positive (FP). An expected edge absent from the prediction is a false negative (FN). A
wrong type, direction or endpoint can yield both an FP and an FN. Generated IDs, isolated
entities and documentary proof do not enter these counts. The possible negative edges are
open-ended, so the scorer uses no true-negative count.

$$
\mathrm{Precision}=\frac{TP}{TP+FP},\qquad
\mathrm{Recall}=\frac{TP}{TP+FN},\qquad
\mathrm{Graph\ F1}=\frac{2TP}{2TP+FP+FN}.
$$

The scorer pools counts across planned inputs before dividing (micro-averaging). Qualified
recall uses `TP + FN = 113` on a complete Run. The combined view uses 119 and the mixed
reference. The F1 denominator is the sum of predicted and expected edge counts. A missing edge
contributes an FN. An unavailable graph contributes its full expected edge count as FNs and
zero TPs and FPs. A valid empty graph is scored normally and is exact when its reference is
empty. Each zero denominator yields 0. Judge failures leave the graph counts intact. F1 can
hide how many inputs failed construction or whether errors cluster within a Matter. Read it
with precision, recall and delivery outcomes.
[Edge scorer](../private_client_graph/evaluation.py),
[qualified protocol implementation](../benchmark_v3/evaluation_protocol.py),
[combined scoring](../private_client_graph/research/benchmark_v4_scoring.py).

### Evidence-Adjusted F1

This PCG-specific score keeps graph errors visible and discounts recovered edges whose formal
proof is incomplete.

$$
\mathrm{Evidence\text{-}Adjusted\ F1}
=\frac{2TP}{2TP+FP+FN+\alpha U},
\qquad \alpha=\frac{71}{113}.
$$

All graph counts come from the 34 qualified Conditions. $U$ is the number of recovered formal
targets minus the number with a completed approved alternative under the reported evidence
state. The weight is a fixed design convention tied to formal annotation coverage. It has no
statistical calibration. A recovered formal target with no matched evidence and one with a
nearly complete route incur the same penalty. FP, missing targets and targets in unavailable
graphs are already accounted for in graph scoring. The 42 relationships without formal routes
are ineligible for the extra penalty.

The score is at most Graph F1. They coincide when $U=0$, and both are zero when $TP=0$,
including a zero denominator. Completing one more previously incomplete proof subtracts exactly
one $\alpha$ from the denominator and keeps the numerator fixed. For a fixed reference and FP
count, recovering a missed formal edge adds 2 to the numerator and at most $1+\alpha$ to the
denominator, even if the proof remains incomplete. A failed semantic assessment therefore
affects the score only through evidence members that would have been needed to complete a
recovered target's proof. Existing exact matches survive. The score can change with the judge's
assessment while the graph stays fixed.
[Weighted score and proof population](../private_client_graph/research/semantic_evidence/reporting.py),
[metric invariants and failure tests](../tests/research/test_semantic_evidence.py).

### Evidence Support, Proof Completion and Multi-Source Evidence Coverage

For a target $t$, let $M_t$ be its credited member IDs and $A_t$ its approved alternatives,
each a nonempty set of required member IDs. A member is a specific Source–quotation pair.
Define the coverage of the best approved alternative as

$$
c_t = \max_{a\in A_t}\frac{|a\cap M_t|}{|a|}.
$$

A target with a missing relationship or unavailable graph has $c_t=0$. On a recovered edge, an
absent required Source attachment yields zero for that member. Exact and accepted Equivalent
matches contribute binary member credit. Other verdicts and failed judgments add no credit.
Exact credit and accepted matches from other targets still count.

- **Evidence Support** is `count(cₜ > 0) / 71`. It measures the breadth of approved evidence
  recovery across all formal targets. A single matched member is enough even when other
  required members are absent. Its unit is a planned target, regardless of the number of
  attachments or true positives.
- **Proof Completion** is `count(cₜ = 1) / 71`. It measures whether a target has a fully
  recovered approved alternative. Each target contributes at most one, even when several routes
  complete. Matching different portions of two routes is insufficient unless the credited set
  contains a complete approved route. The score cannot distinguish near-completion from zero
  matches on an incomplete target.
- **Multi-Source Evidence Coverage** is `sum(cₜ for multi-source targets) / 30`. Each target
  gets equal weight regardless of how many members its best route requires. A route with two of
  three members contributes $2/3$ to the numerator even while the target contributes zero to
  Proof Completion. Missing or failed targets with no exact credit contribute zero and remain
  in the denominator. A judgment failure on a recovered target can leave partial or full exact
  coverage. The best route can differ between Runs. Coverage counts required members, so, for
  example, multiple matched members can originate from one Source. The separate exact-only
  Multi-Source Proof Completion diagnostic counts whole routes over the same 30 targets.

The three measures quantify recovery of approved reference evidence. Extra attached quotations
carry no direct penalty. A relevant quotation outside the approved matching scope may earn zero
credit. Full credit records completion under the benchmark key and matching policy.
[Exact routes and coverage](../private_client_graph/research/evidence_quality.py),
[semantic aggregate and route scoring](../private_client_graph/research/semantic_evidence/reporting.py),
[route and fixed-population tests](../tests/research/test_semantic_evidence.py).

## How the evidence matcher works

### From attached quotations to judge packets

The frozen keys enumerate nonempty, distinct, inclusion-minimal alternatives composed of
verified verbatim Source–quotation pairs. The evaluator reads the attachments on the correct
canonical edge and checks that both approved and attached strings occur verbatim in their
attributed frozen Source body. Source IDs must resolve. Exact matching compares both the Source
ID and the entire quotation text. Every exact match counts automatically.

For each remaining member, the evaluator pairs it with every attached quotation from the same
Source. It submits one packet per target with any eligible pair, containing the relationship,
the required members being compared, relevant attachments, and permitted context. A missing
same-Source attachment yields no pair for that member. One quotation can earn several members
only by meeting the comparison for each independently. Several accepted quotations for one
member still count once. [Exact proof contract](../benchmark_v3/replay_evidence.py),
[verified inputs](../private_client_graph/research/semantic_evidence/inputs.py),
[packet selection](../private_client_graph/research/semantic_evidence/judging.py).

### Context and direct clause lookup

The attachment is the exact text PCG saved on the graph. The evaluator adds separate, read-only
spans from the same frozen Source for interpretation. Those spans do not become graph
attachments. For every literal occurrence of the attachment, including overlapping occurrences,
the evaluator locates its character offset. It takes at most 400 characters before and 400
after, limited to the containing text and at most one adjacent blank-line-delimited block on
each side. It omits blank spans. For attachments crossing blocks, the bounds apply at the outer
ends of the attachment.

The evaluator can add one clause span when the attachment references exactly one clause and the
heading resolves uniquely in that Source. The parser recognises numbered references, quoted
names and plain names that match a recognised heading. Headings include Markdown, numbered
headings and recognised line-start clause headings. Matching folds case and, for names,
collapses whitespace. A clause span starts at the heading and ends at the next recognised
heading or after 400 characters, whichever comes first. Lookup is direct and follows no further
references.

The prompt asks the judge to use context to resolve an explicit identity, antecedent or
reference, or to qualify a claim the attachment already makes. It permits a directly named
clause to define a condition already stated in the attachment. Proof that the condition was
satisfied must come through an appropriate approved member. A qualification or contradiction
that directly applies to the attached words can defeat equivalence. Repeated occurrences must
support the same material interpretation. A conflicting or materially ambiguous occurrence
blocks Equivalent credit.
[Context selector](../private_client_graph/research/semantic_evidence/source_context.py),
[prompt and response validator](../private_client_graph/research/semantic_evidence/judging.py),
[context regression tests](../tests/research/test_semantic_evidence.py).

### Verdicts, validation and context diagnostics

| Judge verdict | Meaning | Additional member credit |
| --- | --- | --- |
| Equivalent | The attachment conveys all material content of the approved member. Different wording and non-conflicting extra detail are allowed. | One match |
| Partially Equivalent | Meaningful overlap with a material omission and no decisive contradiction | Zero |
| Not Equivalent | Different material content, decisive contradiction or no meaningful overlap | Zero |
| Uncertain | Material ambiguity | Zero |

The prompt requires material identity, role, direction, negation, dates, timing, authority,
conditions and operative status to be preserved. The judge applies a stated cutoff and cannot
invent one. A proposal, superseded appointment or conditional statement can differ materially
from a currently operative appointment. The expected relationship and comparison member define
what to check. The attachment and permitted context supply the documentary facts.

The validator requires a normally finished response (`stop`) from the frozen judge model and
JSON conforming to the response schema. It enforces exactly one verdict per requested pair and
exactly one finding per listed occurrence, with no unrequested IDs or duplicates. An Equivalent
verdict requires every occurrence to be standalone or context-assisted and have no pair-level
material differences. A Partially Equivalent verdict needs at least one material difference.
Context-assisted and qualified occurrences require citations. Standalone occurrences carry
none. Each citation identifies a different permitted span for that occurrence and a substring
appearing exactly once within that span. The validator checks these mechanical constraints. The
model decides whether a claim is materially equivalent.

The current decision reason limit is 1,000 characters. Older recognised frozen plans retain a
400-character limit. Each decision can carry up to five nonblank material differences of up to
300 characters each and each occurrence up to three citations of up to 400 characters each.
Exact-context flag reasons and citation text are capped at 400 characters. A request already
needed for semantic comparisons can also ask the judge to review exact attachments for
contradictions or qualifications. These flags are diagnostic and leave automatic exact credit
intact. No request or malformed optional exact-context diagnostics leave that context
unassessed. Malformed required verdicts invalidate the whole target judgment.

The unified stage budgets at most 71 judge calls, 12,000 input tokens and 4,000 output tokens
per call. The conservative preflight input bound uses the UTF-8 byte lengths of the frozen
system prompt and serialized packet plus 1,024 for message framing. Unified Runs omit oversized
requests and retain a warning. The standalone historical planning command rejects a plan
containing an oversized request. Compatible sealed judgments may be reused when request, Source
attribution and reference commitments match.
[Judge prompt and schema](../private_client_graph/research/semantic_evidence/judging.py),
[request limits, validation and reuse](../private_client_graph/research/semantic_evidence/assessment.py),
[Run budget](../private_client_graph/research/evidence_stage.py).

## Failure treatment and publication

| Outcome | Scoring and Run treatment |
| --- | --- |
| Valid graph with an incorrect edge or a missing expected edge | Count the FP or FN. Evidence attached to the wrong edge cannot support the expected target. A correctly recovered edge with an incomplete formal proof remains a TP and contributes one to $U$. |
| Required member's Source has no attached quote on the edge | The member stays unmatched. Other members and alternative routes can still earn credit. |
| Invalid candidate or graph | A missing Source reference, non-verbatim attachment or other construction validation error can reject the entire input's graph. Count every expected edge for that input as an FN and give its formal targets zero. Construction does not salvage a subset. |
| Extraction or Resolver provider failure, parse failure or a reserved extraction or resolution attempt whose outcome cannot be verified | The unavailable input receives the same FN and zero-evidence treatment. A Run can settle with these input outcomes. An input still awaiting execution is provisional and keeps its planned slot. |
| Malformed required judge response, sealed judge provider failure or oversized unified judge packet | That target receives zero additional semantic credit and keeps its exact credit. A settled assessment with any of these outcomes is `complete_with_failures`. Workbench can publish it as **Completed with evaluation warnings**. |
| Judge attempt unattempted, in flight, interrupted or unsealed | The assessment remains `pending`. Continuation uses the original ledger and skips reserved attempts. A stopped worker may continue unreserved work. An interrupted or unsealed attempt can leave evaluation pending with execution marked **Failed**. |
| Artifact/reference verification error or a dispatch-stopping evaluator error | Publication can fail. A missing or altered frozen Source or key is a custody error. Judge access errors such as HTTP 401, 402, 403 or 404, and reported usage above the envelope, stop further dispatch. |

An extraction or construction failure affects graph delivery. A semantic evaluator failure
occurs after graph delivery and leaves TP, FP and FN intact. The scorer distinguishes a valid
empty graph, a failed input and an unattempted slot. Retained graph reports can show
provisional counts over the planned roster after observation starts. Unstarted graphs have no
measured F1. A historical Run with no judge assessment shows its exact-only basis. A pending
assessment's report can also carry exact-only baselines for inspection. The unified Workbench
holds headline scores until the graph and evidence stages settle. If no pairs are eligible, the
assessment can finish without judge calls.
[Graph validation](../private_client_graph/graph.py),
[retained prediction handling](../private_client_graph/research/benchmark_v4_run.py),
[assessment states](../private_client_graph/research/semantic_evidence/reporting.py),
[dispatch handling](../private_client_graph/research/semantic_evidence/assessment.py),
[Workbench worker and publication](../private_client_graph/workbench/worker.py),
[score visibility](../web/research/workspace/benchmark-metrics.ts).

## Worked examples from a retained Run

Extractor v2 Run `77f4de3de6a151cd8c9b34b346df94e6` used the frozen 35-input workload. Its
integrated evidence assessment settled as `complete`, with 49 judged targets, 13 without
eligible pairs and nine with no scorable relationship or graph. The following calculations use
the verified final graph and retained decisions, with an exact-only recomputation of the
**same** Run.

| Measure | Exact-only recomputation | Published exact and Equivalent |
| --- | --- | --- |
| Qualified Graph F1 | $206/225 = 91.56\%$ | Same. TP 103, FP 9, FN 10. Precision $103/112 = 91.96\%$, recall $103/113 = 91.15\%$. |
| Combined Graph F1 | $218/237 = 91.98\%$ | Same. TP 109, FP 9, FN 10. U8 adds six TPs. |
| Evidence-Adjusted F1 | $206/(225 + (71/113)\times49) = 80.54\%$ | $206/(225 + (71/113)\times19) = 86.94\%$. Of 62 recovered formal targets, 43 have complete proof, leaving 19 incomplete. |
| Evidence Support | $25/71 = 35.21\%$ | $60/71 = 84.51\%$ |
| Proof Completion | $13/71 = 18.31\%$ | $43/71 = 60.56\%$ |
| Multi-Source Evidence Coverage | $(23/6)/30 = 12.78\%$ | $(503/30)/30 = 55.89\%$. The 30 target contributions sum to $503/30$, including ten whole proofs. |

### DA000 trustee relationship

DA000 tests activation of a trust that requires a cleared receipt. The retained graph correctly
recovered its `trustee_of` edge. The frozen target has two three-member alternatives, **{M1,
M3, M4}** and **{M1, M2, M3}**. The table uses the report's member, quotation and Source
labels. Verbatim private key and receipt text stays in benchmark custody.
[DA000 in the research catalogue](../benchmark_v3/RESEARCH-CATALOGUE.md#da--trust-activation-versus-outright-testamentary-distribution).

| PCG attachment | Attributed Source | Approved member and recorded result |
| --- | --- | --- |
| Q1 | S1 | M1, Equivalent as a standalone quotation |
| Q2 | S2 | M2, automatic exact match |
| Q3 | S3 | M3, Equivalent as a standalone quotation |
| Q4 | S4 | M4, automatic exact match |
| Q5 | S5 | No approved member from S5, so no eligible pair |

With exact credit alone, each route has one of its three members matched. The two exact matches
are on different routes, so the best coverage is $1/3$. This target already counts once toward
Evidence Support, contributes zero to Proof Completion and adds one to $U$. The accepted
semantic matches supply M1 and M3, which both approved routes require. The target now completes
both routes and still contributes just one completed proof. Its $U$ contribution falls from one
to zero and its Multi-Source Evidence Coverage contribution rises from $(1/3)/30$ to $1/30$, a
gain of about 2.22 percentage points at the Run level. Its graph contribution remains one TP.

### DB000 parentage and adjacent context

The recovered `parent_of` edge from Orla Vennick to Leona Sedgewick has two singleton
alternatives in distinct Sources, **{M1}** and **{M2}**. The Run attached Q1, “Orla Vennick is
the parent of the person named above.” It also attached Q2, “Leona Sedgewick is my child.”
Neither whole Source–quotation pair matched its approved member exactly. The judge accepted Q1
for M1 with the verified adjacent span “Person identified in this note: Leona Sedgewick”. That
span sits outside the extracted quotation and resolves its explicit reference. The judge
accepted Q2 for M2 as standalone. Either accepted member completes the target. The target adds
one to Support and Proof Completion relative to exact-only, removes one from $U$, and
contributes no term to the 30-target coverage metric because each approved route uses a single
Source. The short excerpts also appear in the repository's mocked regression fixture. The
results here come from the retained Run.
[DB000 in the research catalogue](../benchmark_v3/RESEARCH-CATALOGUE.md#db--direction-of-parentage-across-participant-perspectives),
[context regression fixture](../tests/research/test_semantic_evidence.py).

## Reproducing and comparing results

In the Workbench, open **Relationship confusion matrix** to see the pooled edge counts for
the selected graph scope. **Evidence-aware confusion matrix** uses the qualified cohort and
breaks its true positives into complete formal proofs, incomplete formal proofs and edges
without formal targets. It shows the penalty separately. In a published Run, expand
**Quotation context** and select a target to inspect occurrence findings, citations and any
exact-match flags.
[Metric cards and matrices](../web/research/workspace/PCGEvaluation.tsx),
[quotation inspection](../web/research/workspace/QuotationContext.tsx).

The retained manifest, final graph and provider receipts, evidence plan and its sealed
decisions, and the task ledger are the sources of record. Preserve the verified private custody
paths and associated manifests. The database is a rebuildable index. The CLI can recompute
stored metric values without credentials or fresh model calls. Use the existing owner-only
artifact root and set `PCG_BENCHMARK_V4_CUSTODY` to the matching verified custody root.
[Artifact authority ADR](adr/0010-keep-research-artifacts-authoritative.md),
[Workbench setup](workflows/benchmark-v4.md#open-the-private-workbench).

```sh
run_id=77f4de3de6a151cd8c9b34b346df94e6
uv run python -m private_client_graph.research summarize "$PCG_RESEARCH_ARTIFACTS/$run_id"
uv run python -m private_client_graph.research.semantic_evidence report "$PCG_RESEARCH_ARTIFACTS" --run-id "$run_id"
```

In the first report, use `benchmark_v4` for combined and qualified graph counts and `quality`
for deterministic evidence diagnostics. In the second, use `graph_f1`, `evidence_adjusted_f1`
and `target_summary` for the canonical evaluation, and filter `targets` by `condition` and
`edge` to inspect routes, attachments, verdicts and context. To reproduce the exact-only
column, use only the member IDs in `exact_matches` when computing each route fraction, then
apply the same metric formulas. The full report includes private quotations. Check the Run
manifest SHA-256 `965a1f93d6ce690c6493d12aefdcc0c50d3610b87623be362bf503baae9a6c05` and
evidence plan SHA-256 `67cbe63913118c5b4811a39ea853982b02db36d9a997bba5f72a186c16393bcd` for
this example.

When comparing Agent Designs, choose the same Graph F1 scope on both sides. The graph
comparison checks benchmark and scorer commitments and observation origin. The semantic
comparison also requires compatible qualified reference, report version, formal targets and
routes, and judge contract, including prompt digest and settings. It withholds evidence deltas
and per-target transitions unless both reports are `complete` without warnings. On a compatible
comparison, Graph F1 deltas can remain available when the evidence deltas are withheld. The
Workbench also shows delivery and evidence diagnostics, and reports included pipeline usage
only when accounting can be verified.
[Graph comparison](../private_client_graph/workbench/benchmark_v4_comparison.py),
[semantic comparison](../private_client_graph/research/semantic_evidence/comparison.py),
[comparison display](../web/research/workspace/PCGEvaluation.tsx).

Read score changes alongside TP, FP, FN, unavailable graphs, the composition of incomplete
proof counts and per-target transitions. A smaller $U$ can reflect fewer recovered formal
relationships. Higher Evidence Support with unchanged Proof Completion indicates more targets
with some credit without an increase in the number of whole proofs. A graph comparison on the
mixed scope can move because of U8 alone. A paired Resolver Run can hold the original
extraction fixed. Fresh extraction Runs can differ because of both the selected design and
model variability. Scope compatibility supports descriptive comparison. Isolating the design
effect requires matched Sources, model, settings, execution conditions and frozen comparison
contracts with the intended treatment identified in advance.
[Agent Design lineage](workflows/agent-designs.md),
[controlled comparison protocol](../benchmark_v3/EVALUATION-PROTOCOL-v1.md#4-controlled-comparisons-and-sealed-evaluation).

## Interpretation limits

The [Evidence Recovery design](agent_architectures/reflector-led-evidence-recovery.md)
uses the same benchmark reference after publishing a final graph. Its pilot
uses exact-only evidence scoring and separately reviews the original flags.
Agreement with a reference relationship measures graph correctness. The
independent documentary review assesses whether the new material justified
resolving the uncertainty. Neither review supplies inputs to recovery.

- The frozen synthetic annotations define the comparison. Missing annotations and plausible
  evidence from other Sources can go uncredited. The selectively annotated 71 targets measure a
  specific proof workload and cannot estimate support across all expected relationships or
  across client files.
- The model judge can miss qualifications or accept weak equivalents. Bounded context, strict
  attribution and response validation constrain its inputs and outputs. They do not
  independently verify semantic correctness. Replaying sealed judgments reproduces the reported
  calculation. A fresh assessment can return different verdicts, even at temperature 0.
- Documentary equivalence under the benchmark is evidence for an approved proposition under
  that key. Legal sufficiency depends on applicable law, the complete file and professional
  review.
  [Professional review boundary](adr/0001-separate-professional-review-from-benchmark-evaluation.md).
- Extraction can also vary between Runs, and related Conditions within one Matter do not
  provide independent samples. Counts and score gaps describe this roster. In particular, one
  U8 result cannot establish an effect of Source count or general performance on large Matters.
- The fixed $71/113$ penalty reflects annotation coverage by convention. Its value is a scoring
  choice and has no interpretation as a cost or probability. Exact-only and semantically
  assessed results use different evidence bases. Judge failures can depress a published score
  even when the application output is the same. Read the five metrics together to see graph
  errors, evidence breadth, whole proofs, partial multi-source recovery and the penalty
  trade-off.
