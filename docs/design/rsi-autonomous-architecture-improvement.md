# RSI autonomous architecture improvement

Design draft. The owner resolves one consequential question at a time. Each
agreed decision, rationale, constraint and implication is recorded here and
pushed before the next question. Q1 is open.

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

Published revisions inspected on 4 December 2026 were open drafts. The
recovery revision was inspected on its local branch.

| Workstream | Observed implementation and limits |
| --- | --- |
| [Benchmark v5 #255](https://github.com/alistairkung/private-client-graph/pull/255) | At `5231a699`, native Case Generation, admission and immutable snapshots feed Evaluation. The native evaluator resolves registered Agent Designs and verifies retained results. It already produces graph, proof, delivery and accounting observations. [Evaluation](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/evaluation.py#L58-L130) · [Comparison](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/comparison.py#L64-L121) |
| [Coordinator design #273](https://github.com/alistairkung/private-client-graph/pull/273) | At `b68dd274`, the owner gives an objective and the Coordinator precommits a hypothesis, primary outcome, controls and disconfirming observations. Its historical-context policy needs an RSI-specific projection to preserve independent discovery. [Design decisions](https://github.com/alistairkung/private-client-graph/blob/b68dd2744b5f92dfd279e543fcb56c690b2c1a20/docs/design/benchmark-v5-research-coordinator.md#q1--research-objective-and-success-criteria) |
| [Coordinator implementation #275](https://github.com/alistairkung/private-client-graph/pull/275) | At `7371933a`, the native tool dispatch runs controlled rounds over registered designs with typed outcomes, delivery and Evidence guardrails, and shared reservations and settlement. The current primary-outcome type covers five canonical quality metrics. RSI implementation and provisioning are absent from the tool dispatch. [Round contract](https://github.com/alistairkung/private-client-graph/blob/7371933a06363687afb28831bf1ec7326ee6b598/private_client_graph/research/coordinator/contracts.py#L40-L96) · [Tool dispatch](https://github.com/alistairkung/private-client-graph/blob/7371933a06363687afb28831bf1ec7326ee6b598/private_client_graph/research/coordinator/agent.py#L292-L317) |
| [Coordinator progress #279](https://github.com/alistairkung/private-client-graph/pull/279) | At `7c7335ed`, the follow-up adds a retained notebook and progress and capacity protections after the first live study repeatedly inspected context and commissioned zero Cases. The workflow describes a separately authorized follow-up. [Progress recovery](https://github.com/alistairkung/private-client-graph/blob/7c7335ed854ea39a658ac40ef00d15f96a990903/docs/workflows/benchmark-v5-research-coordinator.md#progress-recovery) |
| [RSI feasibility #276](https://github.com/alistairkung/private-client-graph/pull/276) | At `2e5411a3`, the standalone implementation lane seals changes and runs tests outside the coding session. The protected Evaluation adapter replays exact scoring. The reported first live coding run stopped at admission, produced no code change and yielded no paired scores. Local recovery revision `be64d372` records a provider-free rehearsal and a proposed second authorization. A successful live recovery and a canonical semantic comparison via the Coordinator remain to be verified. [Implementation](https://github.com/alistairkung/private-client-graph/blob/2e5411a3a294a267270e687e7c1ceeb59f98d6ea/private_client_graph/rsi/implementation.py#L19-L74) · [Pilot result](https://github.com/alistairkung/private-client-graph/blob/2e5411a3a294a267270e687e7c1ceeb59f98d6ea/docs/workflows/rsi-live-feasibility.md#authorized-pilot-result) |
| [Capability provisioning #278](https://github.com/alistairkung/private-client-graph/pull/278) | At `cda54e8b`, trusted tooling can admit hash-locked CPU wheel profiles, build offline install layers and bind profile and image receipts to candidate admission and exact Evaluation. Model weights and local services remain outside that lane. [Provisioning and admission](https://github.com/alistairkung/private-client-graph/blob/cda54e8be44a612dcc737b4cd6b0a15c2c2b0592/docs/workflows/rsi-capability-provisioning.md) |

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

**Status**. Open for owner decision.

PCG reconstructs reviewable family and trust relationships with documentary
Evidence. The proposed mandate must say which gains are worth pursuing and
which regressions can disqualify them. The Research Coordinator already
supports an objective-led round with one precommitted primary outcome and
deterministic guardrails. An RSI-wide policy can build on that shape.

- Canonical Benchmark v5 reports Graph F1, Evidence-Adjusted F1, Evidence
  Support, Proof Completion and Multi-Source Evidence Coverage. Graph F1
  pools edge counts. For a settled unavailable graph, the Case's expected
  relationships are false negatives and its formal targets earn zero credit.
  Explicit graph-delivery outcomes still matter because pooled scores can rise
  while more Cases go without a graph.
- Evidence-Adjusted F1 uses the frozen formal-target share as its weight. The
  weight can differ across snapshots, and formal Evidence deltas require
  compatible, settled assessments. Exact-only scores and incomplete or
  unequal semantic assessments limit the claims available.
- Provider attempt receipts already retain usage, provider latency and
  estimated cost, with unpriced attempts disclosed. Serving a Case may also
  involve local compute, initialization and fallback. Trusted end-to-end
  measurement and attribution would need explicit design if treated as
  primary outcomes. [Evaluation methodology](../evaluation-methodology.md) ·
  [Benchmark v5 report and accounting](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/evaluation.py#L500-L596)

| Alternative | Trade-offs |
| --- | --- |
| **One canonical score for every intervention** | Gives each round an auditable ranking within a fixed snapshot. Graph F1 can miss proof regressions. Evidence-Adjusted F1 captures some proof loss but can conceal availability or cost regressions, varies with the snapshot's target mix, and may be unavailable. |
| **A broad mandate with a precommitted primary outcome and regression limits for each experiment** | Lets the Coordinator pursue graph quality, Evidence quality, delivery or an explicitly authorized efficiency goal while protecting the other dimensions. Requires explicit thresholds and trusted operational measurements where applicable. Some trade-offs remain unresolved by design. |
| **A Pareto frontier across quality, delivery, cost and latency** | Keeps useful specialist candidates and preserves explicit trade-offs. Noisy estimates and common non-dominance can leave several plausible candidates and no clear choice for the next iteration. A selection policy would still be needed. |

**Recommendation for discussion**. Use a broad mandate with one precommitted
primary outcome per experiment. The owner specifies the permitted objectives
and tolerances. The Coordinator chooses the hypothesis, primary outcome and
experiment within that mandate and commits its effect threshold and material
regression limits before seeing treatment results. Require canonical paired
evidence for quality claims and comparable trusted measurements for
operational claims. A cost or latency win can qualify when the mandate permits
it and the quality and delivery requirements are met. Missing evidence leaves
the relevant claim inconclusive. The generalization and promotion rules remain
open for later questions.

For example, a candidate with higher pooled Graph F1 could leave more Cases
without a usable graph and complete fewer formal proofs. Under the recommended
mandate, agreed delivery or Evidence limits could rule out an improvement
claim even with a clear gain on the primary score. The observed gain and the
regressions would remain in the study record.
