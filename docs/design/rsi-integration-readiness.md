# RSI feasibility closure and integration readiness

Audit recorded 4 December 2026 against main `3d5a7e70`. The [Q1–Q8 design](rsi-autonomous-architecture-improvement.md)
defines the scientific and engineering requirements. This audit records what
can be reused and what must be verified before requesting live study authority.

This is the historical closure and readiness audit. For the accepted shared base,
fixed-benchmark priority, and separate approval gate, see the
[Q8 operating amendment](rsi-autonomous-architecture-improvement.md#q8-operating-amendment--4-december-2026).

## Standalone feasibility closure

The workstream is closed. The latest two operations passed their authorized
checks and closed their unused authority. The original failure dispositions
and the owner-assisted recovery lineage are retained.

| Historical experiment | Sealed candidate and parent | Original disposition and evidence | Receipted DeepSeek attempts | Estimated USD |
| --- | --- | --- | ---: | ---: |
| First coding pilot | `149f912b718be9c652fbd59fda78db6ce115fe41` from `718b6624` | `harness_failed`. Relay denied the request. The seal has the baseline tree and there was no paired result. | 4 | 0.010638320 |
| Second coding pilot | `59ab0d3160cd1a10afd7aa76b022d6722646df88` from `718b6624` | `scope_violation`. Trusted scope rejected the seal and there was no paired result. | 12 | 0.035617032 |
| Owner-assisted Evaluation | `7e8b060ea96377132b008ac8b9328850287be567` from `59ab0d31` | The owner restored the protected test file in a new seal. Independent admission and protected paired exact Evaluation passed. Baseline run `9ea9d6a889e84daf806cca4e7c35eeda`, candidate run `8bf10b5a87e4436196a602900cf286b8`. | 6 | 0.001082640 |
| Third autonomous coding pilot | `fa4a747f776bedad160ed28d7c5ec005d68376a8` from `718b6624` | `passed`. Live OpenCode implementation, trusted independent admission and protected paired exact Evaluation passed. Baseline run `345fe58eb42843ce8f153fcc8b9e094c`, candidate run `b557a37527504337bbaa514e929d2831`. | 27 | 0.071268096 |
| Total | | Reported token use priced at the committed peak rates | **49** | **0.118606088** |

The last two comparisons replayed with a Graph F1 delta of zero. The third
pilot establishes feasibility for implementation, independent admission and
protected exact scoring. Canonical semantic qualification and demonstrated
architectural improvement remain open. Intervention selection for the
pilot came from the approved feasibility plan.

The owner-local closure archive under `runs/rsi-feasibility-closure`
contains 523 byte-verified files, including accounting, verification and
authority records, comparison receipts and the retained snapshot. Its
index records SHA-256 digests, Git identities and ref names. All four Git
bundles were independently restored and checked against the original
candidate, tree, parent and baseline. The original run directories and
candidate repositories remain in place. Keep these artifacts outside the
study's research and coding context. The isolated candidate remote's
`hackathon-baseline-v1` tag still resolves to
`718b66243a584b9af931bc4846e289cab2a708ae`, the genuine study starting
architecture.
[Baseline tag](https://github.com/alistairkung/private-client-graph-rsi/tree/hackathon-baseline-v1)

## Implementation coverage

The audit distinguishes what is on main, what exists on outstanding
branches, what has only been demonstrated outside the integrated
Coordinator, and what still requires changes. Local branch revisions are
identified by commit for handoff. Several requirements span more than one
of these states.

| Requirement | Merged on main | Outstanding implementation | Standalone or substituted evidence | Missing or requiring changes |
| --- | --- | --- | --- | --- |
| Application mandate, intervention selection and dispatch (Q1–Q2) | #276 runs OpenCode against a supplied intervention in an isolated candidate. | #275 discovers hypotheses and precommits controlled rounds over registered designs. #279 adds notebook, prioritization and progress protections. Local `3a5f6a2b` carries native dispatch from `d60bcc9f`. Its `RsiImplementationGrant` holds an owner-precommitted `ImplementationRequest`; the dispatch action names a stage. | The third pilot autonomously implemented an owner-specified intervention. | Add a native typed action for the Coordinator to precommit its own intervention and acceptance criteria, then derive implementation authority from the study grant. Allow lightweight empirical exploration. Apply progress protection to commissioning, implementation, provisioning, Evaluation and interpretation. |
| Broad candidate editing and independent test admission (Q6) | #276 seals attempts and runs tests outside the coding session. #278 binds admission to a trusted runtime. | Local `304b7197`, integrated in `3a5f6a2b`, adds broad default edit scope with protected surfaces and independent application regression and intervention acceptance tests. | The owner-assisted and third pilot admissions replayed. The second pilot demonstrates scope rejection. | Carry the broader authority into native autonomous dispatch. Derive trusted acceptance checks from the committed intervention independently of candidate-authored development tests. Bind them to the exact seal and runtime. |
| Lineage, branching and incumbent (Q3–Q4) | #276 records exact Git parents and sealed outcomes. #278 records candidate admission against runtime receipts. | #275/#279 retain design identities and research history. Local native admission retains candidate and test receipts. | Owner-assisted recovery retained the rejected parent and created a separately admitted child. | Enforce same-study ancestry from the sealed baseline. Record one Git parent and any additional ancestry. Add a default incumbent, justified alternate admitted parent selection and explicit promotion, with failed seals retained for diagnosis and recovery. |
| Packages, model assets and local services (Q6) | #278 resolves and admits hash-locked CPU wheels, builds an offline runtime and binds its identity to admission and protected rerun. | Local `dc6eab16` binds pinned model/tokenizer assets and a disposable read-only vector service to case runtime receipts. Local RSI operations record owner-side provisioning. | Substituted model and service rehearsals exercised asset validation, service cleanup and receipt binding. | Add an autonomous capability request and recovery path under standing policy. When a capability is enabled for the study, verify its admission, isolation, accounting and filtered diagnostics under the same grant. |
| Canonical graph and semantic Evaluation (Q1, Q4–Q5, Q8) | #276 supplies protected paired exact scoring; #278 reruns against the admitted package runtime. | #255 provides native Benchmark v5 Case Generation and canonical Evaluation. Local `66c8bfbd`, in `3a5f6a2b`, publishes verified protected graph receipts to the native scorer and supports the separately authorized native semantic judge. | Two live protected exact pairs passed; a substituted test exercises semantic authorization and replay. | Run all of this from the native round over the qualified, frozen paired scope. For efficiency claims record comparable full serving behaviour, including retries, initialization, local compute and service usage. |
| Scientific and promotion dispositions (Q1, Q4) | Trusted test admission is available with the RSI infrastructure. | #275 has typed primary quality outcomes and regression guardrails. Its `_verdict` disconfirms a hypothesis if any guardrail fails. | Exact-scoring pilots recorded feasibility and delivery independently of graph scores. | Separate hypothesis support, intervention success, promotion eligibility and actual incumbent change. Require paired incumbent evidence, precommitted uncertainty treatment and standing study-level cumulative regression protection. Preserve narrower findings when promotion evidence is incomplete. |
| Development, confirmation and untouched exposure (Q5) | The merged protected runner isolates execution and retains protected artifacts. | #255 provides Case qualification, immutable snapshots, development and untouched visibility and release mechanisms. #275/#279 use exploratory and targeted development Cases. | Isolated graphs were evaluated on a fixed feasibility snapshot. | Add per-role and history-level exposure and independence tracking, fresh admission and frozen inclusion before results, and recorded release to the regression portfolio. Prevent requalification of previously exposed histories as untouched, including after release. |
| Baseline-only research and coding context (Q2, Q5–Q6, Q8) | The isolated candidate repo is sealed at the baseline. #276 stages the candidate tree in a bounded coding checkout. | Local RSI dispatch checks the selected repository and exact parent. The #275 context and history tools still read original PCG material. | The third pilot was seeded from the clean baseline and independently verified. | Project baseline application knowledge, neutral tools and authorized study diagnostics for both agents. Verify the boundary across repository history, notebook, tools, provisioning, tests and error output. |
| Shared provider accounting, recovery and termination (Q7) | #276/#278 retain component authorization, implementation/provisioning receipts and controlled replay. | #275/#279 provide study jobs, progress, reservation and reasoning settlement; #279 protects required follow-on actions. Local dispatch preserves uncertain implementation attempts and their authority. | The four retained pilots reconcile provider receipts. Previous combined fixtures exercised resource and boundary components. | Enforce per-account development and final limits, stage mandatory completion allowances, settle verified Case charges and retain unknown dispatch holds. Verify integrated recovery without duplicate dispatch, continuation after a failure or promotion, terminal reconciliation and the last eligible incumbent. |
| Whole-study replay and final Evaluation custody (Q5, Q7–Q8) | The standalone components retain candidate, test, runtime and protected Evaluation artifacts. | #255 has owner-side untouched snapshot mechanisms. #275/#279 have Coordinator event and job replay. Local `3a5f6a2b` incorporates typed replay state for native RSI operations. | The authorized exact pairs, original dispositions and their provider receipts replay independently. | Replay the complete study from retained facts, including lineage, exposure, decisions, unsettled holds and partial results. Give final Case commissioning and Evaluation a separate owner authority. Seal finalist and baseline before exposure, isolate state per Case, keep references and detailed outputs in custody, and test the terminal path when no finalist qualifies. |

The baseline and candidate environment are synthetic. Final generalization
is evaluated separately against the original baseline. Practitioner
adoption stays outside the authority of this study.

## Stable integration base and merge order

| PR | Inspected head and status | Dependency and handoff |
| --- | --- | --- |
| [#276 RSI feasibility](https://github.com/alistairkung/private-client-graph/pull/276) | Merged at `20ae9c19`. | Reuse the sealed implementation, protected execution and legacy exact replay. |
| [#278 candidate runtime provisioning](https://github.com/alistairkung/private-client-graph/pull/278) | Merged at `3d5a7e70`, the inspected main. | Reuse immutable CPU package and runtime admission. |
| [#255 Benchmark v5](https://github.com/alistairkung/private-client-graph/pull/255) | Open draft at `5231a699`, based on main. A read-only merge check found one conflict in `private_client_graph/research/artifacts.py`. | Reconcile this first with main. Preserve historical v4 scoring identity compatibility and v5 artifact verification. Run both replay paths on the reconciled head. |
| [#275 Research Coordinator](https://github.com/alistairkung/private-client-graph/pull/275) | Open draft at `7371933a`, based on #255's branch. Mergeable against its observed parent. | Move its review base to the accepted #255 result. Preserve native research actions, authorization and study APIs. |
| [#279 progress and capacity protection](https://github.com/alistairkung/private-client-graph/pull/279) | Open draft at `7c7335ed`, based on #275's branch. Mergeable against its observed parent. | Consolidate the progress change with #275 as one integration milestone. If kept as separate PRs, land #279 directly after #275. Verify the notebook, settlement, useful progress and required-work protections on the combined head. |
| [#281 RSI design](https://github.com/alistairkung/private-client-graph/pull/281) | Open design draft against main. | Review the Q1–Q8 decisions, this audit and the study envelope alongside the stack. The draft has no runtime dependency and can be reviewed independently. |

After the Benchmark v5 and Coordinator revisions are stable, port only the
RSI seams already demonstrated locally. Combine `3a5f6a2b` with the stable
stack and use `dc6eab16` for capability classes proposed for the first study.
Check overlap against current main for the already merged #276 and #278
changes. The prior integration checkout at `ba4529ac` is evidence for
the port, rather than a proposed merge head. The earlier full suite passed
1,715 tests with 246 skipped, and the pinned Docker run passed 17 boundary
tests. Those runs predate the reconciled integration base.

## Critical path and parallel work

1. **Lock the shared base.** Resolve #255's artifact conflict, then
   integrate #275 with #279. Run canonical v5 and historical v4 replay
   plus Coordinator progress and authorization checks at the exact head.
2. **Build the autonomous development round.** Reuse the native notebook,
   Case Generation, OpenCode implementation, independent admission and
   native protected graph and semantic Evaluation. Add the Coordinator's
   intervention commitment, scope and baseline-only research projection.
   Precommit a fresh paired cohort and application requirements. Retain
   all four dispositions and support justified branching and continued
   research under the study grant.
3. **Verify affordable dispatch and the complete replay.** Put provider
   and final capacity protections on the shared ledger, stage Case holds
   and use verified settlement. Replay continued and interrupted work,
   including a supported hypothesis with a failed guardrail and an
   unresolved dispatch that keeps its reservation. Keep final Evaluation
   under owner custody, seal both arms before exposure, and test with and
   without an eligible finalist.
4. **Run the Q8 provider-free gate.** Use the native Coordinator with
   substituted transport responses and the OpenCode fixture. Verify
   semantic judgment admission, per-Case isolation, final data custody,
   both agents' information boundaries, deterministic promotion,
   termination, and the verified study summary. Derive the actual
   dispatch requirements from the resulting manifests before asking for
   live study authority.

The exposure and final custody fixtures, capability admission fixtures and
receipt-based capacity scenarios can be prepared independently against
existing contracts. Candidate context and trusted admission boundary tests
can be prepared against the sealed baseline and current harness. The
owner-side final workflow depends on the accepted Benchmark v5 custody
contract. Coordinator dispatch, promotion, settlement and end-to-end replay
depend on the stable #255/#275/#279 stack. Model and service integrations
beyond the capabilities admitted for the first study can follow separately.

## First-study resource decision

Keep the [provider-specific ceilings and assumptions](rsi-first-study-implementation-plan.md#conditional-provider-envelope)
as the working proposal. Protect USD 12 on each account for independent
Case commissioning and paired final Evaluation. Development would have
USD 16 on OpenRouter and USD 35 on DeepSeek, with USD 2 and USD 43 of
the stated balances outside the proposed authority. Target one meaningful
confirmatory development round, with a second contingent on settled cost,
remaining authority and independently qualified coverage. Four fresh
confirmation histories and four final histories remain planning assumptions.

The current OpenRouter Case preflight holds USD 85.082112 on the standard
path or USD 107.016192 on the extended path. Neither fits the available
USD 30. In the most recent four commissions, provider receipts report
USD 2.250238316 across 106 attempts, against USD 28.210176 in attempted
slot charges. None of those four produced an admitted Case. The
four RSI feasibility operations establish a lower observed price for
coding and exact execution; separate semantic receipts inform the DeepSeek
projection. Fix staged holds and verified settlement, then prove the exact
bound on the accepted workflow. Preserve the qualification and Evaluation
requirements if the available grant supports only exploratory findings.
