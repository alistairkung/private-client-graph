# Native v5 evaluation of retained-upstream Agent Designs

This is a prerequisite for the initial v5 generalisation experiment with Hybrid Reconciliation and Exact-Edge Reflector. It can proceed independently of a Case Generation feasibility pilot. The [case-first specification](benchmark-v5.md) governs qualification, weighting and snapshot custody.

## Native execution boundary

V5 preflight admits registered fresh-input designs, Hybrid Reconciliation v1 and Exact-Edge Reflector v2. The latter two take the native Run ID of an authorized Parallel Discovery v1 parent with the exact ordered inputs and snapshot in the same task. The parent graph publication is sealed separately from its Evidence assessment. Both children use the existing PCG packet builders and native execution entry points.

| Role | Existing PCG machinery |
| --- | --- |
| Parallel Discovery parent | Native worker requests, receipts and graph replay in [parallel_discovery_replay.py](../../private_client_graph/research/parallel_discovery_replay.py) |
| Retained parent verification | Source and worker receipt identity, unavailable conditions and packet commitments in [benchmark_v4_discovery_origin.py](../../private_client_graph/research/benchmark_v4_discovery_origin.py) |
| Hybrid Reconciliation | Verified independent worker outputs, registered reconciliation contract and deterministic publication in [reasoned_reconciliation.py](../../private_client_graph/research/reasoned_reconciliation.py) and [reconciliation_replay.py](../../private_client_graph/research/reconciliation_replay.py) |
| Exact-Edge Reflector | Verified parent graph and worker outputs, versioned request and mutation boundaries in [reflection.py](../../private_client_graph/research/reflection.py) and [reflection_replay.py](../../private_client_graph/research/reflection_replay.py) |

## Verification and generalisation milestones

1. **Commit parent lineage in v5 preflight.** Add a typed parent Run reference for the two approved retained-input designs. Bind the immutable parent plan, exact v5 snapshot and ordered Source commitments, parent design and observation origin, per-case worker receipt digests, and the child's design, prompt and response schema. For reflection, also bind the published parent graph and exact request digest. Require the caller to have access to both Runs under the snapshot's owner policy. Exercise successful preflight and refusal of wrong snapshot, Source order, parent design, execution mode, ownership, unfinished parent stage and tampered or missing receipts. A historical v4 Run cannot serve as a v5 parent.
2. **Reconstruct packets and run through the native entry points.** Derive DiscoveryOrigin and ReflectionOrigin from provider-free parent verification, keeping v4 workload validation at its existing boundary. Reuse validated worker receipts and the native packet builders. Hybrid receives only permitted independent worker outputs and Sources. Exact-Edge Reflector also receives the verified parent graph in the registered projection. Exercise proof and reference isolation, exact-edge mutation checks, and unavailable-parent cases. Apply the existing missing-graph penalties when a case cannot yield a child graph. Reserve only incremental child and Evidence-judge calls. If the snapshot has N eligible parent conditions and T formal Evidence targets, reserve up to N candidate calls and T semantic calls per child, then report actual usage and inherited parent usage separately.
3. **Verify publication, replay and comparisons.** Reconstruct the retained child artifacts using the existing stage replay and then apply the same v5 graph and Evidence scorer. Exercise both children against one provider-free v5 parent fixture. Use recorded transports and fixture authorization for live-only registered contracts without changing their live eligibility. Verify exact graph and Evidence results, full missing-graph penalties, cancellation and continuation without redispatch, and provider-free replay after a fresh process start. Bind exact parent lineage into matched comparisons. Any comparison claiming an isolated post-discovery intervention must use the same parent execution for the matched cases. Retain separate reporting for complete architecture comparisons.
4. **Prepare the generalisation run.** Freeze exact Agent Design revisions and the comparison plans before v5 exposure. Use the independently generated exploratory snapshot, and authorize its release and each live execution separately. Calculate the required authorization from the actual immutable snapshot and approved native call envelopes. Run the provider-free acceptance suite and review the resulting lineage before requesting live authorization.

Keep the v4 retained-origin and scoring contracts in force. The v5 additions belong at v5 preflight, parent lineage admission and native result verification. The Evaluation Graph can continue delegating execution to the runner.


## Matched comparisons and accounting

Precommit architectural field changes separately from differences in judge allowance, ordered donor commitments, wall-clock limit, USD ceiling and task ceiling. A controlled post-discovery intervention uses one verified parent, either as the incumbent itself or as the common parent of both children. Controlled interventions require the same wall-clock limit. Unequal semantic allowances or donors make the Evidence comparison descriptive. The canonical evaluator can still expose compatible score bounds.

Each report prices only its own graph and semantic attempts as incremental evaluation expenditure. It reports retained upstream graph attempts separately, includes them in total architecture cost, and reports the evaluation total including upstream. Unknown usage leaves a known subtotal and an explicit unpriced count. Reused judge receipts are excluded from new expenditure.
