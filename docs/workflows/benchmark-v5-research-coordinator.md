# Benchmark v5 Research Coordinator

The local Coordinator uses the native Case Generation and Evaluation interfaces
to execute objective-led development research. A study uses one private
artifact root and the existing task ledger. The grant, research transcript,
round commitments, capacity records and final interpretation are retained
alongside native Case and Run artifacts.
[Design decisions](https://github.com/alistairkung/private-client-graph/pull/273)

## Proposed first live development study

**Human objective.** Determine under what documentary circumstances
Exact-Edge Reflector v2 removes unsupported relationships while preserving
supported relationships, Evidence quality and graph delivery compared with its
own sealed Parallel Discovery v1 parent.

The owner sets the desired size and grant. The Coordinator discovers
documentary mechanisms, records its ranked hypotheses and decides which
independent Cases and controls to commission. It commits the minimum
scientifically useful contrast and selection criteria before inspecting the
corresponding predictions. The two arms share one immutable, development-only
snapshot. The Reflector consumes the verified publication of its own
comparison parent. The separately authorized untouched generalisation study
has its own custody.

### Recommended grant

| Grant component | Proposed ceiling or target |
| --- | --- |
| Independent, qualified, study-eligible histories | 6 |
| Total paid provider attempts | 600 |
| Total reserved expenditure | USD 180 at committed rates |
| Dispatch deadline | 8 hours from owner authorization, with the resulting UTC deadline retained in the grant |
| Active paid child workflows | 1, with native bounded qualification parallelism |
| Protected interpretation capacity | 4 Coordinator turns |

Six is the target for qualified, independent histories eligible for the study.
The Coordinator manages attrition and allocation within the study grant.
[First study profile](../../research/protocols/benchmark-v5-first-coordinator-study.yml)

The native Case profile uses objective-driven frontier construction and
pre-freeze reflection. It enables stage-specific corrections, one draft
repair, bounded same-history repair, reauthoring or extension when warranted,
and independent qualification with five blind reviewer seats and Gemini
Evidence adjudication. Both approved resource envelopes retain this same
scientific policy.

| Full native Case path | Attempts reserved | USD reserved | Native window |
| --- | ---: | ---: | ---: |
| Standard | 202 | 85.082112 | 2 hours |
| Extended, with a retained commissioning rationale | 242 | 107.016192 | 4 hours |

These are full-path contingency reservations. The shared study ledger releases
unused capacity when each Case settles. The Coordinator can select the
extended envelope before submitting a justified commission and continue a
submitted Case using its exact native plan. Serial commissioning protects the
next required control path, both evaluation arms and interpretation. More
controls may be commissioned in sequence as capacity settles. The requested
six histories may remain out of reach if commissions use much of the envelope
or independent qualification fails.

The Coordinator uses the registered GPT-5.5 frontier route with high
reasoning. Its committed ceiling is USD 1.277952 for a reasoning turn with
65,536 input and 24,576 completion tokens. At each action, native preflight
establishes the current Case or evaluation reservation. Provider receipts and
unresolved charges remain available in the retained records.
[V5 route and reservation policies](benchmark-v5-native-construction.md) ·
[V5 evaluation authorization](benchmark-v5.md#snapshot-and-evaluation)

Fresh-case completion rates, portfolio independence and live route availability
still need evidence. The retained benchmark continuation covered one
development history. The fresh-case profile is exercised with simulated
responses through the production transports.
[Benchmark v5 implementation](https://github.com/alistairkung/private-client-graph/pull/255)

The task ledger admits each semantic Evidence pair once. If the parent has
paid judgments, its settled assessment supplies receipts for matching
treatment packets. If its assessment is unavailable as a donor, the
treatment proceeds without new paid judgments. Native comparison records
either operational difference and withholds formal Evidence deltas under
unequal assessment. The report retains individual Evidence outcomes and
states when this limits the comparison. Graph comparisons still use the
sealed parent and the same snapshot.

### Acceptance criteria

- **Autonomous workflow.** Starting from the human objective, size and grant,
  retain the Coordinator's shortlist, planned contrast, eligibility decisions
  with documentary citations, commissioning dispositions and exact native
  artifact references. A tool limitation, adaptation or recovery is auditable
  in the retained transcript when it occurs.
- **Scientific result.** Deliver the precommitted minimum defensible contrast
  on qualified independent histories, or report the shortfall and an
  inconclusive outcome. Apply the committed interpretation criteria to
  canonical graph and Evidence results. A controlled finding of benefit must
  preserve supported edges, graph delivery and the committed Evidence metric.
  Distinguish correct false-positive removals, incorrect true-positive removals, graph availability, and
  unresolved semantic judging credit. A supported finding or a credible
  refutation can inform the decision. The study concerns the qualified
  development population.
- **Authority and replay.** The two Runs use the exact committed snapshot and
  the child uses the sealed incumbent. Reconcile all reservations against the
  study grant. Retain any cancellation or stop reason, unavailable observations,
  and partial findings. Provider-free verification reproduces the native
  comparison and the round verdict from the retained artifacts.

## Progress recovery

The first live study performed 136 inspections of 21 distinct queries and
commissioned zero Cases. The requests included at most four recent outcomes.
Many of those outcomes were truncated excerpts. All tool actions were
accepted and no research notes or study rounds were recorded. Full reasoning
reservations remained charged and the original protected execution allowance
began only after the Coordinator committed a round.

New studies reconstruct a notebook from the retained transcript. The model
sees recent unique observations, research notes and rejected actions with
stable turn references. It can recall older entries within the approved
context. Repeating a query returns the existing observation and decision
feedback. After eight turns without experimental progress, or when the
discretionary allowance reaches the working reserve, the worker offers
decision and execution tools. Six further turns without progress shift the
study to interpretation. An in-flight Case can settle before that decision.

Before the first round, the worker protects a standard Case, conservative
paired evaluation capacity and final interpretation. As the study advances,
it protects both precommitted evaluation arms and the next required serial
commission, including a control while its target Case is active. Each new
reasoning dispatch reserves its full route ceiling atomically with these
protections. A completed reasoning attempt can release unused dollars when
native accounting verifies the matching provider generation and cost
receipt. Attempts remain charged, and uncertain or unpriced calls keep
their full reservation. Previous study records keep their original accounting.

The follow-up proposal targets two independent histories, with a ceiling
of 520 attempts and USD 215 reserved over seven hours from authorization.
This covers the native standard and extended commissioning paths, paired
evaluation, and interpretation. The Coordinator chooses the hypotheses,
cohorts and allocation. The follow-up uses the same Reflector objective
and exact shared-parent comparison. Treat commissioning and evaluation
shortfalls as reportable outcomes. Separate approval must bind the new
preflight digest.

## Operator interface

Provide a private artifact root and a YAML grant specification. The
[checked-in profile](../../research/protocols/benchmark-v5-first-coordinator-study.yml)
supplies the first study limits. Add the approved historical references to
the private specification and review the digest. The eight-hour dispatch
window begins with separate owner authorization and survives a worker restart.

```sh
uv run --locked python -m private_client_graph.research.coordinator --root "$STUDY_ROOT" preflight study.yml
uv run --locked python -m private_client_graph.research.coordinator --root "$STUDY_ROOT" status
uv run --locked python -m private_client_graph.research.coordinator --root "$STUDY_ROOT" verify
```

Once the owner separately approves live execution, use `authorize study.yml
--approve-digest DIGEST --approval-reference REFERENCE` to retain the grant,
then `run` from the same clean reviewed checkout. The worker uses the existing
`OPENROUTER_API_KEY` and `DEEPSEEK_API_KEY` execution configuration. Use
`cancel` to request cancellation. After an interruption, invoke `run` with
the original approved root and checkout to reconcile the same study and
continue its authorized work. A reserved reasoning turn without a retained
response remains charged.

The initial brief reads pinned repository documentation and the registered
design catalogue. Optional `approved_history` entries in the owner-approved
grant provide named, read-only inspections of settled v4 Runs. Each entry
binds its private root, Experiment and Run IDs, repository revision, qualified
benchmark scope, and artifact digest. It can also identify the native private
reference custody. The Coordinator can inspect the canonical qualified results
and per-Condition diagnostics by label. Archival reads use the retained Run
and its original lineage.

The provider-free integration exercises the native Coordinator tools, Case
qualification, snapshot selection, the retained Reflector comparison,
tool-limit adaptation, shortfall handling and reasoning-attempt recovery with substituted provider
transports.

## RSI implementation authorization

An owner can add one `rsi_implementation` commitment to a development study.
The commitment names the separate synthetic candidate repository, exact parent
commit and tree, immutable image digest, coding request and maximum attempts.
The request fixes the intervention, acceptance criteria, permitted files and
runtime limit. The ordinary grant approval covers this complete commitment.
Use a repository containing only code and material approved for the candidate
worker. The checkout must have independent Git storage and no remotes.

The `implement_rsi` tool runs the committed OpenCode session through the
credentials and bounded DeepSeek relay in the trusted Coordinator process.
The shared task ledger reserves each attempt and its request digest before
transport. Settlement charges the committed per-attempt maximum for every
reservation and releases the unused hold. An interrupted launch is reconciled
from retained reservations and will not dispatch another coding session.
`verify` reproduces the outcome from those commitments, the provider receipts
and the Git seal. The seal records the implementation and its offline test
outcome for subsequent provisioning.

Recorded RSI graph admission runs the native Evaluation's exact-Evidence
path. Paid or reused pair judgments require a separately authorized native
live Evaluation Run. A future RSI graph handoff must bind its trusted graph
transport separately from semantic judge authority so the resulting Run can
replay with the correct attempt accounting.
