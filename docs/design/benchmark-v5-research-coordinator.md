# Benchmark v5 Research Coordinator

The [standalone operating workflow](../workflows/benchmark-v5-standalone-research.md)
and its [completed development study](../artifacts/benchmark-v5-standalone/study.md)
document the production boundaries and the observed outcome.

Design draft. Sections record decisions agreed during the design grill.

## Q1 · Research objective and success criteria

Objective-led hypothesis testing defines Research Coordinator v1 success. The
Coordinator aims to produce scientifically defensible evidence that can inform
a decision about a registered Agent Design.

### Research mandate

The human specifies the research objective, desired benchmark size and resource
envelope. The Coordinator formulates hypotheses, designs experimental controls
and allocates Benchmark Cases across hypotheses and controls. It independently
discovers and justifies novel adversarial axes through exploratory research. The
choice of axes is open-ended and follows the research objective and available
evidence.

### Evidence standard

Before observing the relevant experimental results, the Coordinator commits
each tested hypothesis, its primary outcome, predicted observations and what
would disconfirm the hypothesis. It may formulate new hypotheses in response to
historical or exploratory findings. The study record identifies exploratory
discoveries and the controlled tests that can support or refute a precommitted
hypothesis.

A credible refutation is a successful scientific outcome. The study record
keeps inconclusive results, commissioning shortfalls and their implications
visible. Benchmark coverage and Agent Design rankings are secondary outputs.

### Rationale

The matched Benchmark v4 Hybrid study illustrates why the primary outcome
depends on the hypothesis. Pruning reduced Qualified Graph F1 and introduced
unavailable graphs. Evidence Completeness preserved graph delivery and added
materially complementary Evidence, while the lower bound on improvement in
Proof Completion stayed at zero in both arms. The distinct outcomes informed
both progression decisions.
[Completed Hybrid study](../agent_architectures/hybrid-child-experiments.md#completed-full-cohort-study)

The case-first Benchmark v5 specification places research planning with the
caller of Case Generation and Evaluation. This design specifies that caller's
research responsibilities.
[Benchmark v5 specification](https://github.com/alistairkung/private-client-graph/blob/505e878752c01751f2a376f4d9ea246c114a930a/docs/design/benchmark-v5.md)

## Q2 · Research context and information boundaries

The Coordinator starts with a versioned research brief and has bounded,
read-only drill-down into approved development artifacts. Build the brief from
authoritative PCG resources at the pinned revision. Use direct repository reads
and existing artifact views as the v1 knowledge base. The thin read layer
resolves follow-up reads from those same sources.

### Research context

The brief brings together the human research mandate, existing PCG application
documentation, GLOSSARY.md, Agent Design specifications,
relevant implementation code and prompts, registered design eligibility,
evaluation methodology, historical benchmark results and per-Condition
diagnostics. Use brief summaries and references for larger artifacts so the
Coordinator can retrieve the relevant detail on demand. Bind the context to
exact repository revisions, snapshot commitments and Run identities where they
apply. [PCG glossary](../../GLOSSARY.md)

The Coordinator decides which architecture mechanisms, historical failures and
documentary Cases warrant investigation. Historical findings carry any
compatibility limits from different populations, scoring or lineage. A failed
delivery informs operational reliability. A measured performance deficiency
under a compatible evaluation can motivate a scientific hypothesis.

### Access boundaries

Untouched populations stay under the existing owner custody and release rules.
The Coordinator receives only the projections the owner approves for
disclosure. Candidate execution receives ordered Sources and permitted upstream
artifacts through the existing Evaluation projection. Hypotheses and answer
keys stay with the research and evaluation roles authorized to use them.

Expose the relevant controlled results to the Coordinator only after Q1
precommitment. Apply the same custody, projection and precommitment checks to
partial status responses, which may contain scores and per-Case diagnostics.

### Rationale

The v3 Research Architect established a precedent for staged development
findings. The v4 Workbench inspection and v5 Case and Evaluation result
interfaces provide existing views for drill-down. These sources retain the
lineage needed to judge whether a historical experiment informs the current
question.
[V3 commissioning](../workflows/benchmark-v3-packets.md#research-architect-commissioning) ·
[V4 inspection workflow](../workflows/benchmark-v4.md) ·
[V5 workflow](https://github.com/alistairkung/private-client-graph/blob/505e878752c01751f2a376f4d9ea246c114a930a/docs/workflows/benchmark-v5.md) ·
[V5 evaluation status](https://github.com/alistairkung/private-client-graph/blob/505e878752c01751f2a376f4d9ea246c114a930a/private_client_graph/research/benchmark_v5/evaluation.py#L310-L321)

## Q3 · Hypothesis generation and prioritization

One capable frontier reasoning model generates, critically challenges and
qualitatively prioritizes hypotheses. It derives adversarial axes from the
research objective, the available evidence and its reasoning about Agent
Design mechanisms.

### Hypothesis record

Each viable hypothesis records:

- The architectural mechanism and its supporting observations.
- The predicted outcome and primary metric.
- Plausible rival explanations and the experimental contrast that could
  distinguish them.
- The observations that would disconfirm the hypothesis.

Check feasibility against registered Agent Design eligibility, Case Generation,
Evaluation and the available resource envelope. Retain the shortlist and the
reasons for selecting, deferring or rejecting proposals. An empty shortlist is
valid when no scientifically meaningful experiment is currently feasible.

### Prioritization

Rank proposals by expected decision value and marginal information gain. Judge
what the plausible outcomes would resolve, including what a refutation would
teach, and what each test adds to the other proposals. Explain the ranking
qualitatively from the evidence and trade-offs for this study.

### Rationale

The v3 Research Architect ranked proposals by marginal scientific value and
looked for shortcuts. In Family B, a first-contact heuristic reproduced the
expected graph change. An explicit rival explanation helps the Coordinator
choose a contrast that can distinguish documentary reasoning from such a
shortcut. Case Generation already accepts a compact hypothesis for
commissioning. The study record retains the additional reasoning and ranking.
[V3 Research Architect prompt](../../benchmark_v3/instructions/research-architect-v1.md) ·
[Family B findings](../../benchmark_v3/planning/INITIAL-DEVELOPMENT-FINDINGS.md) ·
[V5 hypothesis contract](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/contracts.py#L30-L34)

## Q4 · Experimental design, controls and Case allocation

Paired Agent Design Runs use the same immutable snapshot. Commission
independent documentary control cohorts when the hypothesis warrants them. The
Coordinator derives the adversarial mechanism and the required controls from
the hypothesis.

### Experimental commitments

Before observing the relevant experimental results, commit:

- The intended adversarial mechanism.
- Control characteristics and relevant comparability requirements.
- Cohort eligibility criteria.
- Planned allocation of independent histories and the minimum scientifically
  useful contrast.
- The primary outcome and interpretation criteria.

Verify the intended documentary mechanism and the cohort criteria against each
Case's qualified record before selecting the snapshot. Case Generation admission
establishes benchmark eligibility. Experimental eligibility also requires
evidence that a Case exercises the mechanism or meets the control
characteristics for its cohort.

### Allocation and strength of claims

Treat the requested benchmark size as a target for independent, qualified
histories eligible for the study. Protect resources for necessary controls and
both evaluation arms before expanding the shortlist. Retain commissioning
shortfalls and assess the achieved contrast against the committed minimum.

Architecture-level pairing holds the snapshot fixed across Runs. Independent
documentary cohorts support comparisons over the commissioned populations,
with possible differences between histories limiting causal attribution to the
documentary mechanism. Stronger same-history claims require appropriately
verified matched Conditions. V1 commissions standalone Cases through existing
Case Generation and draws any same-history contrasts from already qualified
matched Conditions. Exploratory stress Cases can probe a mechanism when a
defensible control is unavailable, with conclusions limited to the observations.

### Rationale

Benchmark v3 treated a documentary history as the independent unit even when
it included several matched Conditions. Benchmark v5 Case Generation admits at
most one Case per request, and the evaluation interface pairs Runs on the same
snapshot. The v1 design uses those existing capabilities for architecture
comparisons and independently commissioned documentary cohorts.
[V3 evaluation protocol](../../benchmark_v3/EVALUATION-PROTOCOL-v1.md#1-units-and-frozen-commitments) ·
[V5 Case Generation and Evaluation](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/docs/workflows/benchmark-v5.md#snapshot-and-evaluation)

## Q5 · Adaptive experimentation and interpretation

Use frozen experimental rounds with predeclared checkpoints. Within the
original research mandate and authorized resource envelope, the Coordinator
can autonomously precommit and initiate follow-up rounds.

### Checkpoints and follow-ups

- **Operational recovery** reconciles existing attempts and resumes the same
  frozen execution within its committed limits and stopping rules.
- **Exploratory investigation** examines authorized observations and generates
  new hypotheses. Retain the observations that prompted each hypothesis as
  exploratory evidence.
- **A scientific change** starts a new round with a new precommitment. A
  controlled test of a hypothesis derived from earlier observations requires
  fresh independent evidence.

Preserve each round's original hypothesis, primary outcome, eligibility
criteria, controls, stopping rules and verdict. Keep the committed metrics and
Case population when interpreting results. Apply the predeclared sampling and
stopping rules even when interim results favor a particular outcome.

### Interpretation

Apply the precommitted support, disconfirmation and inconclusive criteria to
canonical evaluation results and conservative bounds. Retain commissioning
shortfalls, unavailable outcomes and operational failures alongside the
scientific verdict. Semantic Evidence bounds describe the effect of unresolved
judgments on scorer credit. Consider sampling uncertainty across independent
histories and variability across model executions separately.

### Rationale

The v4 Hybrid study kept its original canary verdict when the owner later
authorized completion of the frozen roster. V5 Evaluation can continue a
frozen Run at an existing dispatch boundary using its retained identity and
limits. These precedents support adaptation through recorded checkpoints and
newly committed rounds.
[V4 Hybrid progression criteria](../agent_architectures/hybrid-child-experiments.md#progression-criteria) ·
[V5 continuation and comparison](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/docs/workflows/benchmark-v5.md#standalone-operating-details)

## Q6 · Case Generation and Evaluation integration

Expose the existing standalone Case Generation and Evaluation interfaces as
native Coordinator tools through a thin, local typed Python adapter. Reuse
their validation, execution, authorization, accounting and replay contracts.
The native tool lifecycle supports asynchronous commissioning, durable Case
and Run identities, status inspection, continuation and cancellation.

### Responsibilities

The Coordinator owns hypotheses, study commitments, experimental eligibility,
Case allocation and artifact references. Case Generation remains authoritative
for construction and scientific qualification. Snapshot publication,
execution and scoring use the existing native workflows. The adapter
translates study commitments into native requests and returns approved
projections of those workflows' artifacts.

### Tool sequencing

Before publishing the immutable snapshot, apply the precommitted experimental
eligibility checks and retain the documentary evidence for each decision.
Cases whose eligibility cannot be established can inform exploration. Snapshot
membership for a controlled round comes from Cases with documented eligibility.

For retained-upstream comparisons, precommit the intended contrast and lineage
requirements before execution. Bind the dependent native Run after the
required parent's publication is sealed and verified against that commitment.

Keep result visibility and scientific precommitment checks at the tool
boundary, including for partial status responses.

### Adapt to tool capability limitations

When Case Generation or Evaluation cannot support the preferred design, the
Coordinator records the missing capability and the scientific consequence. It
considers alternatives supported by the available tools, selects the most
scientifically defensible design and precommits it before commissioning or
evaluation. It continues autonomously within the original research objective
and authorized resources.

Retain the preferred design and the design the tools can execute. Record how
the difference changes causal attribution or the strength of conclusions. For
example, when new same-history matched Conditions are unavailable, a shared
snapshot with independently commissioned documentary cohorts can still support
a comparative finding. Differences between histories limit attribution to the
documentary mechanism.

When no feasible design can test a hypothesis defensibly, defer it with the
reason and investigate another hypothesis with meaningful decision value.
Record warranted recommendations for future tool development. V1 adaptation
selects experiments within the existing capabilities and scientific standards
of Case Generation and Evaluation.

### Rationale

The standalone interfaces already support provider-free preflight, durable
submission, continued execution and replay. The local adapter provides the
study-level bindings while reusing the existing worker, evaluator and scoring
reports.
[V5 Case and Evaluation workflow](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/docs/workflows/benchmark-v5.md) ·
[Retained-upstream evaluation](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/docs/design/benchmark-v5-retained-upstream.md)

## Q7 · Shared authorization, resource allocation and termination

Use one human-approved research grant with bounded delegation to native Case
Generation, Evaluation and Coordinator reasoning operations. Bind the research
mandate, permitted operations, aggregate paid-attempt and expenditure
ceilings, deadline, concurrency limits and applicable execution policies.

### Authorization and accounting

Reuse the existing task ledger and native authorization mechanisms. Trusted
deterministic code validates each proposed operation against the grant,
atomically reserves capacity and binds the derived authority to the resolved
child digest. Reconcile retained attempts and receipts against the same ledger.
Uncertain reservations remain charged under the existing continuation rules.
Execution authority and disclosure authority are separate. Untouched custody
and disclosure retain their independent owner authorization.

The Coordinator allocates resources adaptively within the grant. Protect
capacity for necessary controls, paired evaluation and final research
interpretation. Draw eligible recovery from remaining study resources when
the native continuation contract and original grant permit it. Use one
active paid child workflow at a time initially, with bounded parallelism
inside the native workflow. Only the human can expand the grant.

### Termination

Stop dispatch when the research objective is achieved, no scientifically
useful action remains feasible, authorized resources are exhausted, the owner
cancels, or a mandatory integrity stop applies. Apply the Q5 and Q6 adaptation
rules when a Case fails, a hypothesis is disconfirmed, or a desired experiment
exceeds current tool capabilities. Continue with the next defensible action
when one fits the mandate and grant.

Reconcile work in flight, retain partial findings and preserve the terminal
rationale with the study record.

### Rationale

The task ledger already accounts for shared paid attempts and retains
uncertain reservations. The Case batch workflow derives child authority from
a committed template. The research grant carries this pattern across native
workflows and Coordinator reasoning, with aggregate capacity and child
bindings enforced through the same ledger.
[Research authority ADR](../adr/0010-keep-research-artifacts-authoritative.md) ·
[Case batch authority](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/batch.py#L64-L114) ·
[Shared reservation implementation](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/live_accounting.py#L283-L319)

## Q8 · First autonomous development study

Use Exact-Edge Reflector v2 against its own sealed Parallel Discovery v1
parent. The human research objective is to determine under what documentary
circumstances reflection removes unsupported relationships while preserving
supported relationships, Evidence quality and graph delivery.

The Coordinator independently inspects architecture specifications,
implementation code and historical benchmark results. It formulates and
prioritizes hypotheses, discovers adversarial axes, designs controls and
allocates independent Cases. The objective guides the study. The Coordinator
derives the mechanisms and shortlist from the available research context.

Keep the study in development custody. Precommit the contrast, lineage,
eligibility and interpretation criteria. Use one immutable snapshot and
verify that the Reflector consumes the comparison parent's exact sealed
publication. Canonical evaluation supplies the outcomes and any Evidence
bounds. Preserve the distinction between correct false-positive removals,
incorrect true-positive removals, Evidence changes and unavailable graphs.
The separate untouched generalisation study retains its own population and
authorization.

### Rationale

Exact-Edge v2 removed 54 false positives and three true positives in the
full matched v4 ablation. It published 49 of 52 eligible graphs across two
retained parents. The v4 Conditions had informed development. Fresh v5
histories give the Coordinator independent documentary evidence with which
to investigate the circumstances behind those outcomes. The retained-child
interface isolates the added review stage over the same upstream publication.
[V4 matched Reflector ablation](../agent_architectures/reflector-no-echo-ablation.md#full-matched-comparison) ·
[V5 retained-upstream evaluation](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/docs/design/benchmark-v5-retained-upstream.md)

## Implementation amendments · 4 December 2026

The decisions above record the commissioned-case Coordinator and its first
Reflector study. Shared infrastructure landed at `609b3257` through #255,
#275 and #279. The [operating workflow](../workflows/benchmark-v5-research-coordinator.md)
defines the supported CLI and records both retained development studies.

The first study reached its exploratory stop after 136 inspections across 21
distinct queries and no Case commissions. The subsequent progress protections
retain stable notebook observations, return duplicate-read feedback, and
require a decision after eight stalled turns or when protected capacity
tightens. Six further stalled turns move the workflow to interpretation.
The grant protects a viable standard Case, both Evaluation arms, and
interpretation. A committed control stays protected while its target Case is
active. These are operational protections for Q5 and Q7.

The shared ledger verifies native Case and Evaluation charges against
reservations. Verified, priced reasoning receipts can release unused capacity.
Uncertain dispatches retain their reserved charge. A retained comparison with
unequal semantic allowances or judgment donors may support a compatible
graph comparison while its Evidence deltas remain descriptive.

The later [RSI design](rsi-autonomous-architecture-improvement.md) reuses this
Coordinator. RSI fixed-benchmark development uses owner-pinned development
Cases and baseline-only context under its own grant. The Reflector objective,
registered-design context and Case commissioning decisions above continue to
describe the original Coordinator study.
