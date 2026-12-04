# RSI autonomous architecture improvement

Q1–Q8 are agreed. The owner accepted the readiness audit and authorized
provider-free integration on 4 December 2026. Live study authority remains
separately gated on integration, receipt review and available balances.

## Research objective

Investigate whether the Research Coordinator can independently improve PCG
Agent Designs from the Hackathon Baseline. It investigates weaknesses, forms
hypotheses, commissions independently qualified Benchmark Cases, precommits
experiments, delegates implementation, evaluates sealed candidates, and learns
from the outcomes within an authorized study grant.

## Established constraints

- Start genuine improvement experiments from commit
  `718b66243a584b9af931bc4846e289cab2a708ae` in the isolated candidate repository.
  The remote `hackathon-baseline-v1` tag resolves to that commit. Feasibility
  candidates are excluded from the experimental starting point.
  [Baseline tag](https://github.com/alistairkung/private-client-graph-rsi/tree/hackathon-baseline-v1)
- Extend the existing Research Coordinator. The initial coding engine is
  OpenCode CLI with DeepSeek V4 Pro. Its implementation capability consumes an
  intervention specification and returns a sealed candidate, independent test
  outcomes, execution receipts and resource accounting. Trusted orchestration
  stays outside the editable candidate environment.
- Use native Benchmark v5 Case Generation and canonical Evaluation. The
  candidate changes PCG Agent Designs. Research logic, the harness, reference
  graphs, qualification policy, scoring and protected evaluation infrastructure
  remain under trusted control.
- Give the researcher and coding agent the application knowledge, neutral
  engineering capabilities and authorized development diagnostics needed to
  investigate independently. Withhold subsequent human-developed solutions and
  findings that could guide discovery. Reserve untouched material for final
  independent evaluation. This design record is maintained in the original
  repository for the human design review.
- Support controlled provisioning of general-purpose libraries, retrieval
  tools, model assets, indexes and local services within the grant. Capability
  descriptions must leave architecture selection to the researcher.
- Reuse the Coordinator's grant, reservation, settlement, cancellation and
  receipt contracts. The owner sets the authorized envelope. Routine choices
  within that envelope belong to the researcher. Live execution has its own
  authorization.
- Use synthetic research material. Benchmark results can inform engineering
  decisions. Practitioner application adoption has its own authority.
  [Professional Review](../adr/0001-separate-professional-review-from-benchmark-evaluation.md) ·
  [Shared Analysis Pipeline](../adr/0009-share-one-fixed-configurable-analysis-pipeline.md) ·
  [Research authority](../adr/0010-keep-research-artifacts-authoritative.md)

## Infrastructure inspected

The [integration readiness audit](rsi-integration-readiness.md) records the
4 December 2026 merge status, closed feasibility receipts and outstanding
integration requirements. The table below identifies the reviewed
workstream revisions.

| Workstream | Observed implementation and limits |
| --- | --- |
| [Benchmark v5 #255](https://github.com/alistairkung/private-client-graph/pull/255) | At `5231a699`, native Case Generation, admission and immutable snapshots feed Evaluation. The native evaluator resolves registered Agent Designs and verifies retained results. It already produces graph, proof, delivery and accounting observations. [Evaluation](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/evaluation.py#L58-L130) · [Comparison](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/comparison.py#L64-L121) |
| [Coordinator design #273](https://github.com/alistairkung/private-client-graph/pull/273) | At `b68dd274`, the owner gives an objective and the Coordinator precommits a hypothesis, primary outcome, controls and disconfirming observations. Its historical-context policy needs an RSI-specific projection to preserve independent discovery. [Design decisions](https://github.com/alistairkung/private-client-graph/blob/b68dd2744b5f92dfd279e543fcb56c690b2c1a20/docs/design/benchmark-v5-research-coordinator.md#q1--research-objective-and-success-criteria) |
| [Coordinator implementation #275](https://github.com/alistairkung/private-client-graph/pull/275) | At `7371933a`, the native tool dispatch runs controlled rounds over registered designs with typed outcomes, delivery and Evidence guardrails, and shared reservations and settlement. The current primary-outcome type covers five canonical quality metrics. RSI implementation and provisioning are absent from the tool dispatch. [Round contract](https://github.com/alistairkung/private-client-graph/blob/7371933a06363687afb28831bf1ec7326ee6b598/private_client_graph/research/coordinator/contracts.py#L40-L96) · [Tool dispatch](https://github.com/alistairkung/private-client-graph/blob/7371933a06363687afb28831bf1ec7326ee6b598/private_client_graph/research/coordinator/agent.py#L292-L317) |
| [Coordinator progress #279](https://github.com/alistairkung/private-client-graph/pull/279) | At `7c7335ed`, the follow-up adds a retained notebook and progress and capacity protections after the first live study repeatedly inspected context and commissioned zero Cases. The workflow describes a separately authorized follow-up. [Progress recovery](https://github.com/alistairkung/private-client-graph/blob/7c7335ed854ea39a658ac40ef00d15f96a990903/docs/workflows/benchmark-v5-research-coordinator.md#progress-recovery) |
| [RSI feasibility #276](https://github.com/alistairkung/private-client-graph/pull/276) | Merged at `20ae9c19`. The standalone implementation lane seals changes and runs tests outside the coding session. The protected Evaluation adapter replays exact scoring. The owner-assisted operation and third autonomous coding pilot passed independent admission and protected paired exact Evaluation. The four original dispositions and receipts are retained in the [closure record](rsi-integration-readiness.md#standalone-feasibility-closure). Integrated canonical semantic Evaluation remains a readiness requirement. |
| [Capability provisioning #278](https://github.com/alistairkung/private-client-graph/pull/278) | Merged at `3d5a7e70`. Trusted tooling can admit hash-locked CPU wheel profiles, build offline install layers and bind profile and image receipts to candidate admission and exact Evaluation. Model weights and local services remain outside that lane. [Provisioning and admission](https://github.com/alistairkung/private-client-graph/blob/cda54e8be44a612dcc737b4cd6b0a15c2c2b0592/docs/workflows/rsi-capability-provisioning.md) |

## Agenda additions to resolve

- **Authority and scope of the claim** (Q1, Q4). Distinguish a supported or
  refuted hypothesis, a candidate eligible to become the study's incumbent,
  an untouched generalization result, and authority to adopt a design in the
  practitioner application.
- **Operational measurement and attribution** (Q1, Q4, Q6). Define what the
  architecture is charged for serving a Case, including retries, local compute,
  warm-up and reused work. Distinguish development and evaluator spend. Decide
  which model, runtime or resource changes constitute the treatment and which
  must be held fixed.
- **Leakage through tools and artifacts** (Q5, Q6). Cover repository history,
  dependencies and asset metadata, error messages, notebooks, test output and
  cached artifacts. Specify which roles can see each projection and what
  happens if information crosses a custody boundary.
- **Progress, recovery and handoff** (Q3, Q7, Q8). Specify what counts as
  substantive progress and what evidence survives interruption. Distinguish
  continuing the same authorized attempt from changing the experiment, and
  define when recovery, escalation or termination is appropriate. Include a
  verified record of incomplete work, uncertainty and resource settlement.

## Q1 — What counts as architectural improvement?

**Agreed decision**. The owner defines an application-oriented research mandate
to improve how well PCG satisfies its intended application requirements. The
permitted objectives include graph correctness, Evidence quality, graph
delivery and operational efficiency. The owner sets the overarching quality
requirements and non-negotiable constraints.

Within those boundaries, the Coordinator autonomously identifies weaknesses,
selects hypotheses and chooses one primary outcome for each experiment. It
proposes and justifies the experiment-specific minimum meaningful improvement
and regression tolerances under the standing mandate. Freeze these commitments
before observing the relevant treatment results and enforce them deterministically
thereafter. The standing mandate authorizes those experiment-specific choices
without routine owner approval.

Use canonical paired Evaluation for graph and Evidence claims. Efficiency
claims require trusted, comparable measurements of the full serving behaviour,
including retries and local computation. Provider expenditure is one input to
that measurement. Retain multidimensional outcomes and architectural
trade-offs. Use experiment-specific outcomes and constraints throughout the
study, with global weighted objectives and mandatory Pareto optimization outside
the design.

Report five separate outcomes.

1. Whether the hypothesis was supported, refuted or inconclusive.
2. Whether the intervention satisfied its experimental success criteria.
3. Whether the candidate is eligible for promotion within the study.
4. Whether independent evaluation demonstrated generalization.
5. Whether the Practitioner Application adopts the design.

Retain failed interventions and inconclusive outcomes with the evidence and
limitations that make them useful for later research.

### Rationale

A candidate can raise pooled Graph F1 while delivering fewer usable graphs or
completing fewer formal proofs. A primary outcome tied to the hypothesis keeps
the experiment interpretable. Explicit regression limits give the Coordinator
a way to account for those losses when judging success. The Research Coordinator
already commits one primary outcome and applies typed graph delivery and
Evidence guardrails. Benchmark v5 supplies canonical score and delivery
observations and records provider usage, latency and estimated expenditure.
[Coordinator outcome contract](https://github.com/alistairkung/private-client-graph/blob/7371933a06363687afb28831bf1ec7326ee6b598/private_client_graph/research/coordinator/contracts.py#L40-L96) ·
[Benchmark v5 report and accounting](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/evaluation.py#L500-L596)

### Implications and open decisions

The experiment record needs to bind the primary outcome, meaningful effect,
regression limits and measurement scope before treatment results are visible.
Operational claims need an end-to-end measurement alongside the existing
provider receipts. Q3 and Q4 record candidate evolution and promotion.
Numerical owner-level tolerances remain open.

## Q2 — How does RSI discover and select interventions?

**Agreed decision**. Reuse the Research Coordinator's hypothesis discovery,
qualitative prioritization and notebook. Within the RSI information boundary,
the Coordinator chooses what to investigate using baseline or candidate code,
application requirements, empirical diagnostics, permitted findings from
earlier experiments and neutral engineering documentation. Its capability
catalogue describes available engineering tools. Prior human-developed PCG
solutions and findings stay outside its research context. The Coordinator
chooses the investigation sequence and decides when a baseline survey or
targeted diagnostic is worthwhile.

### Exploratory investigation and formal experiments

For exploratory investigation, record a short justification of what the
action could teach and retain the resulting observations with their scope and
limits. Exploratory actions can include targeted Case commissioning, baseline
Evaluation and bounded engineering probes under the study grant. Use their
findings to form or revise hypotheses. Confirmatory improvement claims and
candidate promotion require evidence beyond exploratory findings.

For a formal experiment, retain the proposed mechanism, supporting observations
or code-based reasoning, credible rival explanations, a discriminating contrast,
the primary outcome, success criteria and disconfirming observations before
the relevant treatment results are visible. Apply the Q1 precommitment and
enforcement requirements.

### Selection, progress and adaptation

Explain the next action qualitatively in terms of expected application impact,
marginal information gain, feasibility and total experimental resource
requirements. One compelling action with a clear rationale can suffice. The
Coordinator uses engineering and scientific judgment in place of fixed
numerical rankings or a prescribed shortlist size. When more speculation or
repeated inspection is unlikely to change the decision, favour a useful
empirical action.

Reuse the progress protections from PR #279. Count substantive advances in
Case commissioning, empirical diagnosis, implementation, provisioning,
Evaluation and interpretation. Protect enough grant capacity to complete
meaningful comparisons. After a failed implementation, a refutation or an
unavailable capability, assess the next feasible research action within the
grant and retain what the study learned.

### Rationale and implications

The existing Coordinator can retain mechanisms, observations, rival
explanations and qualitative selection reasons. Its first live study made
136 inspections across 21 distinct queries and commissioned zero Cases.
PR #279 adds notebook recall and operational progress and capacity protections.
RSI can reuse those mechanisms while defining substantive progress across its
broader workflow. Q7 records the capacity allocation, stopping and recovery
rules.
[Hypothesis design](https://github.com/alistairkung/private-client-graph/blob/b68dd2744b5f92dfd279e543fcb56c690b2c1a20/docs/design/benchmark-v5-research-coordinator.md#q3--hypothesis-generation-and-prioritization) ·
[Coordinator research contracts](https://github.com/alistairkung/private-client-graph/blob/7371933a06363687afb28831bf1ec7326ee6b598/private_client_graph/research/coordinator/contracts.py#L16-L96) ·
[Progress recovery](https://github.com/alistairkung/private-client-graph/blob/7c7335ed854ea39a658ac40ef00d15f96a990903/docs/workflows/benchmark-v5-research-coordinator.md#progress-recovery)

## Q3 — How do candidates evolve within a study?

**Agreed decision**. Start each genuine study from the sealed Hackathon
Baseline. Maintain one incumbent as the default parent for implementation.
The Coordinator may autonomously branch from any verified, admitted candidate
that originated within the same study. This includes candidates from refuted
or inconclusive experiments. Explain an alternative parent choice in terms
of expected information gain, application impact and resource requirements.
The standing grant authorizes this choice without routine owner approval.
The Coordinator may abandon an architectural direction when the evidence
warrants it.

### Admission, experiment and promotion

Record implementation admission, experimental success and incumbent promotion
as separate decisions. Failed or unadmitted implementations remain available
for bounded diagnosis and recovery. Independent admission is required before
one can become an ordinary research parent. If recovery earns admission,
retain the original failed disposition alongside the later evidence.

The Coordinator may combine useful ideas from authorized branches. In v1,
each implementation attempt has one exact Git parent. Record additional
intellectual or implementation ancestry so later readers can see where the
combined changes came from. Evaluate the resulting candidate independently to
test how the changes behave together.

Improvement relative to a branch parent supports a finding about that
comparison. Q4 defines the evidence required to replace the incumbent.

### Research memory

Retain all attempted candidates, hypotheses, implementation receipts, runtime
commitments, test outcomes, Evaluation results and scientific dispositions.
Reuse the research notebook to locate this history and the candidate registry
to verify admissions and lineage. The Coordinator selects research directions
using the same qualitative judgment agreed in Q2. A separate evolutionary
search framework, population management algorithm or mandatory numerical
ranking is outside the v1 design.

### Rationale and implications

The standalone implementation already seals an attempt against one Git parent
and retains its disposition. The registry verifies lineage, the runtime and
passing tests. The provisioning path can re-test an eligible sealed attempt
under a verified runtime while keeping the original result. These records
support branching and recovery. The study still needs a trusted record of
which admitted candidate is incumbent and why it was selected.
[Implementation receipts](https://github.com/alistairkung/private-client-graph/blob/cda54e8be44a612dcc737b4cd6b0a15c2c2b0592/private_client_graph/rsi/implementation.py#L27-L75) ·
[Candidate admission](https://github.com/alistairkung/private-client-graph/blob/cda54e8be44a612dcc737b4cd6b0a15c2c2b0592/private_client_graph/rsi/registry.py#L18-L72) ·
[Coordinator notebook](https://github.com/alistairkung/private-client-graph/blob/7c7335ed854ea39a658ac40ef00d15f96a990903/private_client_graph/research/coordinator/notebook.py#L16-L74)

## Q4 — What evidence is required to promote a candidate?

**Agreed decision**. Test the intervention against the comparator appropriate
to its proposed mechanism. Promotion within the study requires precommitted
paired evidence against the current incumbent. A comparison designed for both
purposes may support the scientific finding and the promotion decision.

Before observing the relevant treatment results, freeze the qualified Case
scope, comparator, intended architectural differences, primary outcome,
minimum meaningful effect, regression tolerances and treatment of uncertainty.
Use canonical Evaluation for graph and Evidence claims and trusted full-serving
measurements for operational claims.

### Scientific and study decisions

Record four distinct outcomes.

1. **Hypothesis disposition.** Did the results support or refute the
   hypothesis, or was the contrast inconclusive?
2. **Intervention success.** Did the result meet the experiment's success
   criteria, including its applicable regression limits?
3. **Promotion eligibility.** Does precommitted evidence against the current
   incumbent meet the promotion requirements and standing study constraints?
4. **Promotion decision.** Did the Coordinator promote the eligible candidate,
   and what was its rationale?

The current Coordinator treats every guardrail failure as hypothesis
disconfirmation. RSI must correct this coupling. A result can support the
hypothesis while failing the intervention's broader success criteria and
leaving the candidate ineligible for promotion. A guardrail failure affects
hypothesis disposition only when it bears on the precommitted hypothesis.
[Coordinator verdict](https://github.com/alistairkung/private-client-graph/blob/7c7335ed854ea39a658ac40ef00d15f96a990903/private_client_graph/research/coordinator/outcomes.py#L11-L69)

### Cumulative regression and uncertainty

Experiment-specific tolerances operate within the standing study-level
application requirements across changes of incumbent. Establish enough broad
regression evidence to detect whether a series of locally acceptable
trade-offs has cumulatively degraded the architecture beyond those
requirements. The Coordinator justifies the coverage needed for the decision,
including which prior regression evidence remains applicable. A justified
subset of historical Cases can suffice.

Distinguish unresolved semantic judgments, variation across independent
documentary histories and stochastic execution variability. The Coordinator
justifies and precommits an evidence plan proportionate to the claim.
Choose the number of independent histories and whether to repeat executions
or use formal statistical tests for that decision. Where missing evidence or
material uncertainty could change eligibility, keep the incumbent and retain
any narrower finding the evidence supports.
[Paired Evidence bounds](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/semantic_evidence/comparison.py#L48-L63) ·
[Coordinator interpretation design](https://github.com/alistairkung/private-client-graph/blob/b68dd2744b5f92dfd279e543fcb56c690b2c1a20/docs/design/benchmark-v5-research-coordinator.md#interpretation)

### Promotion authority and implications

The study grant lets the Coordinator autonomously promote an eligible
candidate after deterministic checks pass and it records its rationale.
Reserve untouched independent Evaluation for the separate generalization
claim. Practitioner Application adoption has its own authority.

Native Benchmark v5 can verify binding to a common snapshot and distinguish a
controlled intervention from a precommitted comparison of complete
architectures. Reuse those comparisons and retain the distinct dispositions
and verified incumbent transition in the study record. The protected RSI
feasibility comparison currently covers direct parents and exact scoring.
Q5 establishes how Case exposure and custody support the different claims.
[Benchmark v5 comparison](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/comparison.py#L33-L120) ·
[RSI feasibility comparison](https://github.com/alistairkung/private-client-graph/blob/cda54e8be44a612dcc737b4cd6b0a15c2c2b0592/private_client_graph/rsi/evaluation_v5.py#L140-L155)

## Q5 — How does RSI reuse Cases while protecting independent evidence?

**Agreed decision**. Use the same Benchmark v5 Case Generation, qualification,
snapshot, Evaluation and custody mechanisms for three scientific purposes.
Distinguish reusable development and regression Cases, fresh confirmation
Cases for formal findings and study promotion, and untouched final Cases for
independent generalization.

### Development and regression

Allow detailed development diagnostics to inform hypotheses, implementation
and debugging within the RSI information boundary. Let the reusable regression
portfolio grow as the study discovers weaknesses and application requirements.
Completed confirmation cohorts can join it after their experimental disposition
is settled and their release is recorded. The Coordinator may select a
justified regression subset when it supplies sufficient evidence against
the standing application requirements in Q4.

### Fresh confirmation

When earlier observations shaped a hypothesis or intervention, independently
devise documentary histories for confirmation. Several independent histories
can deliberately exercise the same mechanism. Superficial variations of an
existing history share its dependence for this purpose.

Track exposure across the Coordinator, coding agent, candidate implementation
process and delegated tools. Determine independence and untouched status from
documentary lineage and exposure evidence, with Case identifiers, Source
fingerprints and admission labels as supporting checks.

Freeze the candidate, cohort eligibility, comparison commitments and
inclusion and exclusion rules before relevant treatment results are visible.
Retain transparent commissioning, qualification, inclusion and exclusion
records. Apply the committed rules regardless of candidate performance and
keep any additional commissioning within the precommitted design and stopping
rules. A narrower population identified from results requires a new
experimental commitment.

### Untouched final evaluation

Keep final evaluation under independent owner-side custody. Precommit an
application-relevant evaluation plan and seal the final candidate and
comparators before their execution environments receive final material. Compare
against the original Hackathon Baseline. Include human-developed architectures
only where separately agreed.

Provide the isolated execution runtime with the documentary inputs needed for
each Case. Isolate execution state between Cases. Keep final material out of
the research notebook, coding environment, persistent candidate state and
subsequent improvement decisions. Keep references, detailed results, traces
and other revealing artifacts in trusted custody until authorized release.
Treat released material as exposed. Further development requires a new
independent final cohort for the next untouched generalization claim.

### Rationale and implications

Benchmark v5 already verifies frozen snapshots and records owner-authorized
release for development. Its duplicate check fingerprints frozen Source
titles and text, and its original admission visibility persists after
release. Extend exposure and eligibility tracking to verify the intended
scientific use. Reuse the existing qualification framework.
[Snapshot custody and release](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/snapshot.py#L77-L157) ·
[Portfolio independence](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/docs/workflows/benchmark-v5.md#L40-L43) ·
[Benchmark v5 publication and exposure design](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/docs/design/benchmark-v5.md#L85-L93)

Reserve sufficient resources for fresh confirmation and independent final
Evaluation. The Coordinator justifies the amount and breadth of confirmation
and regression coverage for each claim and promotion decision. If independent
evidence falls short within the grant, preserve the narrower findings and
apply the original promotion and generalization requirements.

## Q6 — What engineering authority does RSI have?

**Agreed decision**. Give OpenCode broad modification authority across the
candidate application by default, within the standing research mandate.
Keep prior human-developed PCG solutions outside the agent research context
and trusted research infrastructure outside the editable environment. Keep
the application contract, protected semantics,
trusted tests, Evaluation, credentials, authorization and accounting under
their existing authority. Candidate code may refactor architecture, add or
remove modules, change internal data structures, prompts and orchestration,
and add or revise development tests. The pilot's file-by-file allowlist is
specific to that feasibility intervention.

The Coordinator owns the hypothesis, intervention specification, experimental
controls and observable acceptance criteria. OpenCode owns implementation,
debugging, refactoring and development testing within those commitments. It
can return capability requirements and blockers. The Coordinator may request
provisioning, revise implementation guidance or choose another authorized
recovery. A material change to the scientific intervention requires an
appropriately revised experimental commitment.

### Independent test authority

Candidate-owned development tests provide engineering feedback. Independently
controlled application regression tests protect the application contract.
Independently controlled intervention acceptance tests verify the agreed
observable behavior. The trusted controller determines admission from the
required checks on the sealed candidate and exact runtime. Candidate-authored
test outcomes are separate from that admission evidence.

### Capability provisioning

Let RSI discover and request general-purpose libraries, model assets and local
services within the standing policy and research grant. Supply neutral
documentation and capability discovery. Keep subsequent PCG architectures,
human research findings and historical dependency choices out of the candidate
context. The initial catalogue describes available capabilities and leaves
the choice of engineering techniques to RSI. The catalogue can grow through
requests under the standing policy.

Trusted provisioning verifies approved sources, artifact identities and
hashes, dependency closure, runtime compatibility, resource limits and
service configuration. Bind admitted capabilities to the immutable
candidate runtime and independent test receipts. Use isolated, bounded
local services and disposable execution state consistent with Q5. Account
for provider calls, local compute, provisioning overhead, initialization,
storage and service usage under the applicable research and operational
measurement contracts.

### Recovery and authority

Return actionable diagnostics for denied capabilities, failed builds and
failed tests, filtered for the receiving role. Allow autonomous recovery
within existing authority. The trusted host owns provisioning policy,
isolation, protected contracts and permission grants. Expanding standing
authority requires explicit owner approval. Routine decisions within the
grant belong to RSI.

V1 prioritizes a useful, extensible capability environment. Record which
capabilities are unavailable and give the Coordinator a chance to adapt the
research direction within the grant.

### Rationale and implementation implications

PR #278 provides hash-locked CPU package provisioning and runtime admission.
Local model asset and vector service rehearsals at `798abb48` and `c265e373`
exercise pinned offline assets and a disposable service. The local native
dispatch at `d60bcc9f` can launch an owner-precommitted coding job and settle
it on the Coordinator ledger. The test-authority follow-up at `fd668e69`
separates development, regression and acceptance testing after a live
attempt sealed an implementation whose test edit exceeded the pilot's scope.
Reuse these boundaries and integrate them through the Coordinator. Treat
the limits of the standalone lanes as capability evidence for the design.
[Published package provisioning](https://github.com/alistairkung/private-client-graph/blob/cda54e8be44a612dcc737b4cd6b0a15c2c2b0592/docs/workflows/rsi-capability-provisioning.md#owner-command-and-protected-evaluation) ·
[Published implementation contract](https://github.com/alistairkung/private-client-graph/blob/2e5411a3a294a267270e687e7c1ceeb59f98d6ea/private_client_graph/rsi/contracts.py#L23-L43)

## Q7 — How does RSI allocate the study grant and decide when to stop?

**Agreed decision**. The owner authorizes an overall study grant. Within it,
the Coordinator chooses how to allocate resources among investigation, Case
Generation, implementation, capability provisioning, Evaluation, recovery and
interpretation. Phase budgets, iteration counts and generation limits apply
where the owner mandate specifically requires them. The default objective is
continuous application-oriented improvement within the grant.

### Resource protection

Before opening a formal round, establish a credible path within the available
time and resources through required implementation, provisioning, confirmation,
paired Evaluation and interpretation. Protect independently authorized final
Evaluation capacity from discretionary development spending.

Distinguish expected expenditure for planning, conservative allowances to
complete required work, hard authorization reservations before dispatch, and
settled expenditure and remaining authority. Use dynamic reservations and
release unused capacity after verified settlement. Consider optional retries,
remediation and extended qualification in planning. Reserve them when selected
and protect whatever contingency the committed comparison requires.

The Coordinator can choose a smaller scientifically meaningful experiment
when a larger one is infeasible. Preserve scientific commitments and promotion
requirements. A material change to the experiment needs a new commitment under
Q2, with the original outcome or shortfall retained. Apply hard spending limits
before dispatch and keep capacity already committed to required downstream work
available to that work.

### Continuation and recovery

Use the existing Coordinator notebook, job lifecycle, reservation, settlement
and progress protections. Preserve findings, candidate lineage, experimental
commitments and accounting across interruption and resumption. Continuing an
existing operation uses its retained identity and authority. A new experiment
has its own commitment under the study grant. Keep the reservation for an
uncertain provider dispatch until reconciliation and prevent duplicate dispatch.

Promotion is a milestone. Failed implementations, rejected Cases, refutations
and inconclusive experiments supply evidence for adaptation. At each checkpoint
the Coordinator chooses the next useful authorized action, including recovery,
branching or a new experiment, while a feasible action remains.

### Termination

Stop when the precommitted study-level scientific stopping condition is met,
no informative authorized action remains feasible, a hard resource limit or
deadline prevents further useful dispatch, the owner cancels, or an integrity
failure prevents safe continuation. Treat the budget as a ceiling and close
the study when its stopping rules apply.

Reconcile outstanding work using retained receipts. Preserve partial findings
and the last eligible incumbent. Produce a verified summary of outcomes,
limitations, expenditure and unresolved research directions. Include
unreconciled items with their retained status.

### Rationale and implications

The Coordinator already protects downstream work atomically during reservation
and reconciles reservations and receipts during verification. PR #279 extends
the protection to prospective commissioning, paired Evaluation and
interpretation. Local RSI dispatch at `d60bcc9f` reuses the ledger for a
committed coding job and reconciles interrupted launches. Extend those
mechanisms across RSI capabilities and preserve an audit trail for resource and
scientific decisions. Q8 records the first study design and the evidence
required to size and authorize its grant and final Evaluation allowance.
[Coordinator reservation and settlement](https://github.com/alistairkung/private-client-graph/blob/7c7335ed854ea39a658ac40ef00d15f96a990903/private_client_graph/research/coordinator/authority.py#L244-L347) ·
[Progress and capacity protections](https://github.com/alistairkung/private-client-graph/blob/7c7335ed854ea39a658ac40ef00d15f96a990903/docs/workflows/benchmark-v5-research-coordinator.md#progress-recovery)

## Q8 — What should the first autonomous improvement study demonstrate?

**Agreed decision**. Start from the sealed Hackathon Baseline `718b6624`.
Give RSI the Q1 application-oriented mandate, a baseline-only research
context, neutral engineering capabilities and the authority agreed in Q1–Q7.
The Coordinator discovers the initial weakness, selects the hypothesis and
intervention, and chooses the primary outcome.

Treat the first settled formal round as an autonomous research checkpoint.
The Coordinator interprets the result and continues useful research within
the study grant under the Q7 stopping rules. A successful intervention or
promotion is a milestone. Routine progression requires no owner gate.

### Success and final Evaluation

Report these outcomes independently.

1. **Autonomous research process completed.** A self-selected intervention
   reaches trusted admission and a precommitted canonical comparison, with
   verified settlement and interpretation. A scientifically valid refutation
   can satisfy this outcome.
2. **Within-study architectural improvement demonstrated.** The evidence
   satisfies the precommitted promotion requirements and standing regression
   protections.
3. **Independent generalization demonstrated.** The sealed finalist meets the
   precommitted requirements on untouched Cases paired against the original
   Hackathon Baseline.

The first study can meet its aims with one qualifying improvement and a
baseline comparison. Keep final Evaluation authority separate from discretionary
development expenditure. Precommit an application-relevant final cohort and
evaluation policy under independent owner custody. Seal the finalist
selected under that policy before final execution. If the study yields no
eligible improved candidate, retain and report that outcome and preserve the
original promotion criteria.

### Resource evidence and authority

Use the planning ceilings in the first study implementation and resource
plan. Development allows up to USD 35 on DeepSeek and USD 16 on OpenRouter.
The independent final plan protects USD 12 on each provider. These amounts
are contingent on verified dispatch bounds and current balances. Review the
retained Case Generation, implementation and Evaluation receipts. Report
observed expenditure by operation, qualification yield and attrition, actual
usage or expenditure against reservation, standard and extended qualification
paths, expected semantic Evaluation cost, opportunities for dynamic settlement
and realistic elapsed time.

Distinguish expected expenditure, conservative completion allowances and hard
dispatch ceilings. Assess whether the envelope can fund multiple meaningful
rounds after protecting the required downstream and final work. Use
approximately four fresh confirmation histories and four independent final
histories as initial sizing assumptions. Qualify the resulting coverage for
the intended claim under Q4 and Q5. Preserve scientific qualification,
reference independence, canonical Evaluation and hard authorization
enforcement when revising the estimate.

### Fixed development mode

The same Coordinator loop can run against one owner-pinned roster of
qualified development Cases, with no discretionary Case Generation in
that mode. Existing v4 development material may be projected into canonical
Evaluation from its verified Sources and original qualification. Keep its
historical architecture outputs and findings out of both agents' context.
Findings from the reused roster describe fixed-benchmark optimization.
Full hypothesis-driven research still requires its own fresh Case
commissioning and confirmation. Both modes preserve the owner-side final
Evaluation against the original baseline.

### Provider-free readiness gate

Before requesting live authority, verify the integrated workflow using
substituted model responses and provider-free tooling.

- The Coordinator independently selects and commits an intervention,
  commissions and qualifies Cases, dispatches OpenCode without an
  owner-precommitted intervention, and requests provisioning when needed.
- Trusted tests independently admit the sealed candidate in its committed
  runtime. Canonical paired Evaluation executes with semantic judgments.
  Hypothesis disposition, intervention success and promotion eligibility
  remain distinct. The Coordinator promotes or rejects according to Q4.
- The Coordinator continues, recovers or terminates under the common grant
  and produces a verified research summary and complete accounting replay.
- Both agents receive the baseline-only research context. Verify final
  Evaluation custody for documentary inputs, per-Case and persistent
  candidate state, references, traces and results.

Recommend a numerical envelope after integrated verification and receipt
review. Live spending requires separate owner authorization.

See the [first study implementation and resource plan](rsi-first-study-implementation-plan.md)
for the balance-constrained proposal and integration sequence.

## Q8 operating amendment · 4 December 2026

The owner authorized preparing fixed-benchmark development as the first live
study, with a separate approval still required for model calls. The shared base
was accepted at `609b3257`. [Coordinator design](benchmark-v5-research-coordinator.md) ·
[RSI implementation](https://github.com/alistairkung/private-client-graph/pull/283)

Begin at the sealed Hackathon Baseline and independently evaluate it before the
first Coordinator decision. Use the owner-pinned v4 development Snapshot
`655afd114ad674a413780c4d364470745e2878bf7641cb6e0b9b1de7a0b61284` of
34 original-qualified Conditions across 19 documentary histories. Exclude Case
Generation from this grant. Keep historical human architectures, results and
feasibility candidates outside the Coordinator, delegated analysis and OpenCode
contexts. The generated-Case mode retains the commissioning and confirmation
requirements agreed in Q1–Q8.

Use GPT-5.5 through OpenRouter for the Coordinator and DeepSeek for OpenCode,
protected graph execution and semantic Evidence Evaluation. The separate
DeepSeek frontier diagnostic failed typed validation of its retained reflection.
Its optional frontier profile remains outside the first study configuration.

Prepare a two-hour dispatch window with up to three intervention rounds.
Development ceilings are proposed at USD 35 for DeepSeek and USD 16 for
OpenRouter. Independently protect USD 12 per provider for owner-side final
Evaluation. Each dispatch and its required follow-on work must fit retained
authority. A fixed-roster promotion is provisional development evidence.
Untouched final Evaluation, with the original baseline as comparator and
separate owner custody, remains necessary for a generalization claim.
