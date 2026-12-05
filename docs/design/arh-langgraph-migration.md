# Autonomous Research Harness LangGraph migration

**Design approved · 6 December 2026**

Add an opt-in LangGraph scheduler to the Research Coordinator. Use the same
native actions, scientific records, grant ledger, Case Generation workflow and
canonical Evaluation as the native runner. Start with the reasoning-only
precommitment and retained standalone execution profiles demonstrated in the
Reflector study. Keep the native runner as the default and the historical
reference.

## 1. Native runtime audit

| Area | Current behavior and migration seam |
| --- | --- |
| Entry point and turns | `run_study` opens the grant, checks the approved revision, takes the worker lock, initializes the round when appropriate, then enters `_work`. The loop walks numbered turn outcomes. `_execute_turn` projects progress and capacity, builds the packet and allowed tools, dispatches one retained reasoning request, validates the reply, applies one action and records the outcome. A graph can schedule one such turn at a time. [agent.py](../../private_client_graph/research/coordinator/agent.py) |
| Context, notebook and tools | The notebook projects accepted actions, observations and rejections from turn outcomes. State-aware tools and the retained execution menu already advertise reachable actions. Current Case binding supplies the sole valid slot and round when unambiguous. Eligibility packets advertise exact Source IDs and fit whole Sources into the serialized input allowance, with bounded reads by ID and offset available for the remainder. Decode against the retained request's menu and bindings. [context.py](../../private_client_graph/research/coordinator/context.py) · [notebook.py](../../private_client_graph/research/coordinator/notebook.py) · [standalone_tools.py](../../private_client_graph/research/coordinator/standalone_tools.py) · [standalone_actions.py](../../private_client_graph/research/coordinator/standalone_actions.py) |
| Authority | The reasoning-only grant freezes a native-valid plan for independent scientific review and carries only Coordinator reasoning authority. The separate execution grant binds the accepted design, review, revision, provider routes, ceilings and deadline. The demonstrated execution profile pins one specific reviewed contrast. Generalizing scientific admission to arbitrary new plans would be a separate contract change. [authority.py](../../private_client_graph/research/coordinator/authority.py) · [standalone_execution.py](../../private_client_graph/research/coordinator/standalone_execution.py) |
| Case execution | `Study` commissions and settles native Cases and records the Coordinator's eligibility decisions. Case Generation already has its own StateGraph, journal and SQLite checkpoint. Source freeze, blind qualification and adjudication, utility and eligibility have distinct records. The completion profile verifies donor custody, imports three settled enrollments, and binds one exact pre-freeze control draft to the first commissioned recovery. A new runtime Case ID for that draft retains the original documentary lineage. [study.py](../../private_client_graph/research/coordinator/study.py) · [standalone_completion.py](../../private_client_graph/research/coordinator/standalone_completion.py) · [case.py](../../private_client_graph/research/benchmark_v5/case.py) · [workflow.py](../../private_client_graph/research/benchmark_v5/workflow.py) |
| Evaluation and closure | `Study.evaluate` verifies the roster, publishes its snapshot, runs or continues the parent, and binds the child to the settled parent. Native comparison computes the canonical result and the retained profile applies its separate mechanism rules. The Coordinator interprets those results or explains a delivery shortfall. `verify_study` replays native custody and independently recomputes the scientific outputs. [study.py](../../private_client_graph/research/coordinator/study.py) · [outcomes.py](../../private_client_graph/research/coordinator/outcomes.py) · [standalone_execution.py](../../private_client_graph/research/coordinator/standalone_execution.py) · [operator workflow](../workflows/benchmark-v5-standalone-research.md) |

## 2. RSI integration and reuse

PR #311 is merged at `cbfa2e24f358345a03a602bc9c79453d1421983d`.
PR #310 integrated through `4e6e239e44829c1e9eb88f56bee522ec7de5644a`,
retaining its reviewed head `d7cadaceee3a37ff06dd138f198c7c3e985ef334`
after required CI passed. The ARH branch starts from that merge. The separate
RSI feasibility checkout retains its original
`8628027cc1491dce14c20c3689af5d0503f0aaca` runtime. [ARH consolidation](https://github.com/alistairkung/private-client-graph/pull/311) ·
[RSI PR and integration notes](https://github.com/alistairkung/private-client-graph/pull/310) ·
[Integrated CI](https://github.com/alistairkung/private-client-graph/actions/runs/47540164229) ·
[RSI operator architecture at the inspected head](https://github.com/alistairkung/private-client-graph/blob/d7cadaceee3a37ff06dd138f198c7c3e985ef334/docs/workflows/rsi-langgraph-improver.md)

| Reuse | Proposed scope |
| --- | --- |
| Native entry point and turn | Use #310's extracted `coordinator_turn`, precommitment settlement and CLI dispatch seam. Start there for parity. Extract the packet and native action portions further only where a deterministic route needs them. Keep grant-specific requests and tool allowlists attached to the native turn. [RSI integration in agent.py](https://github.com/alistairkung/private-client-graph/blob/d7cadaceee3a37ff06dd138f198c7c3e985ef334/private_client_graph/research/coordinator/agent.py#L281) |
| SQLite, recovery and status | Share the smallest concrete pieces with RSI as the second consumer. Use owner-only SQLite files and sidecars, restricted serialization, grant-scoped threads, synchronous checkpoints, typed interrupt acknowledgement and a coherent status read. Reuse the flat projection where possible. Keep RSI specialist phases, nested namespace selection and coding counters in RSI. Its status parser uses pinned LangGraph channel names. Prefer the public `StateSnapshot` where it gives a coherent read, or keep one shared and tested version-specific adapter. [RSI workflow and status](https://github.com/alistairkung/private-client-graph/blob/d7cadaceee3a37ff06dd138f198c7c3e985ef334/private_client_graph/research/coordinator/rsi_workflow.py#L28) · [RSI recovery nodes](https://github.com/alistairkung/private-client-graph/blob/d7cadaceee3a37ff06dd138f198c7c3e985ef334/private_client_graph/research/coordinator/rsi_workflow_state.py#L15) |
| Policies, accounting and replay | Reuse `ProgressLimits`, native menu filtering, owner/worker and dispatch locks, exact-operation admission, receipt verification, capacity settlement, cancellation and `verify_study`. Keep typed ARH state alongside RSI state. The RSI specialist graph, campaign and promotion policy, and OpenCode dispatch stay with the RSI runner. [Shared progress policy](../../private_client_graph/research/progress.py) · [Native authority](../../private_client_graph/research/coordinator/authority.py) · [Artifact custody ADR](../adr/0010-keep-research-artifacts-authoritative.md) |

Both examined revisions lock LangGraph **1.2.25**, checkpoint **4.3.2**, and
SQLite saver **3.1.3**. Use those pins and the local, single-worker operating
model. [Repository lock](../../uv.lock)

## 3. Graph and responsibilities

```mermaid
flowchart TD
  Start([Start or continue]) --> Advance[Load grant and reconcile native state]
  Advance -->|Judgment or investigation| Coordinate[Run one Coordinator turn]
  Coordinate --> Advance
  Advance -->|Native child needs settlement| Settle[Settle Case or Evaluation publication]
  Settle --> Advance
  Advance -->|Roster ready and Evaluation committed| Evaluate[Publish snapshot and run paired Evaluation]
  Evaluate --> Advance
  Advance -->|Protected decision or interpretation| Decide[Run one bounded decision turn]
  Decide --> Advance
  Advance -->|Terminal evidence or operational stop| Close[Reconcile and publish native closure]
  Close --> End([End])
  Advance -.->|Recoverable local failure in a scheduled node| Pause[Await operator acknowledgement]
  Pause -->|Resume pending node| Advance
```

Use a flat `StateGraph` with conditional edges and one Coordinator decision at a
time. The investigation and completion nodes share the same turn implementation.
For reasoning-only grants the graph can investigate, revise, precommit or
decline. Publication of the precommitment ends that grant. Independent review
and owner authorization then form the handoff to a separate execution thread.
Further investigation within an open grant uses its existing menu. Follow-on
experiments require the appropriate new precommitment and grant.

- **Coordinator judgment.** Choose hypotheses and rivals, controls,
  disconfirmation and analysis, commission briefs and cohort choices where
  alternatives exist, assess eligibility and comparability using frozen
  Evidence before predictions, decide how to adapt after a failure, and
  interpret results or justify closure. Independent reviewers and the owner
  retain their existing approval responsibilities.
- **Deterministic scheduling.** Bind unambiguous administrative references,
  expose Source discoveries, settle already terminal Cases, count recorded
  enrollments by cohort, check remaining work and authority, and recover
  already committed operations. Keep an explicit choice where multiple Cases
  or cohorts are valid. Keep the setting that enforces qualification,
  construction utility and unique documentary histories in the native
  contracts.
- **Committed Evaluation.** On the demonstrated completion profile, schedule
  `Study.evaluate` when it is the sole valid next action and the native
  roster, provider and time checks pass. A retained accepted Evaluation
  action can continue under the same gates. If the profile offers a genuine
  choice between evaluation and closure, keep that choice with the
  Coordinator. Keep snapshot publication and the parent/child sequence in one
  graph node initially, with the existing native durable records between
  effects. The child uses the exact sealed parent, snapshot, comparison
  binding and verified reuse policy. A wholly incomplete or cancelled
  parent blocks child dispatch. An unavailable individual observation follows
  the existing canonical paired rules.
- **Child workflow boundary.** Invoke the existing Case Generation StateGraph
  through its native service and saver. Use the same context isolation as
  RSI when making child calls. Canonical Evaluation likewise stays behind
  its native interface. There is no ARH-owned subgraph in the first slice.
  Consider a compiled subgraph only if ARH acquires a distinct multi-turn
  responsibility with a real state or visibility seam. [Subgraph persistence](https://docs.langchain.com/oss/python/langgraph/use-subgraphs#subgraph-persistence)

## 4. Explicit graph state

Use a small, versioned `TypedDict`. Checkpoint scheduler position and native
references. Rebuild the decision context from current custody at each routing
decision. Runtime services and provider adapters are injected outside state.

| State | Meaning |
| --- | --- |
| `schema_version`, `grant_digest`, `runner_revision`, `profile` | Bind the thread, scheduler schema and preflight commitment. The grant and checked-out code verify the binding. |
| `phase`, `mode`, `next_turn` | Current scheduled transition, progress mode and position in the contiguous native turn journal. Advance the turn cursor only after a durable native outcome. |
| `commitment_digest`, `round_id`, `last_outcome_ref` | References to the verified plan and latest reasoning outcome. The notebook and owner approval remain native records. |
| `pending_operation` | Optional kind, native operation key and request or plan digest, with the bound Case slot or arm as needed. Resolve child IDs, the snapshot and exact parent from verified native bindings. |
| `resume_phase`, `pause_reason` | Bounded operational reason and intended re-entry. Reconcile first on resume. LangGraph supplies interrupt and checkpoint IDs. |

Derive paid capacity, completion holds, active children, cohort deficits and
Evaluation results from native state. Prompts, raw Sources, provider responses,
credentials and scientific decisions stay in their original custody. Automated
native actions retain an auditable operation/result reference without
fabricating a provider turn. Feed the settled result back into the next
Coordinator packet and verify equivalent notebook progress where it already
counts as a formal advance.

## 5. Checkpoint and recovery

Use an owner-only ARH saver file under the study directory, keyed by the grant
digest and one executor under the existing worker lock. Use
`durability="sync"`. A SQLite commit covers graph state. Native dispatch
locks, operation identities and receipts cover side effects, including the
crash window between publication of a native effect and its graph checkpoint.
[LangGraph durability](https://docs.langchain.com/oss/python/langgraph/checkpointers#durability-modes)

| Native evidence on re-entry | Action |
| --- | --- |
| Verified terminal outcome, including result ahead of graph cursor | Reconcile or publish idempotently from the retained record. Treat already-settled publication separately from new dispatch eligibility. Require a contiguous journal and exact operation match before catching up. |
| Retained exact request with no consumed attempt | Reuse the retained request, turn index and menu/bindings. Verify the grant, operation key and digest, native allowance, deadline and cancellation before dispatch. |
| Consumed attempt with verified response | Recover the same attempt, validate its response/receipt and settle through native accounting. Apply an already accepted action only through its idempotent native path and current authority. |
| Consumed attempt with no verified response | Apply native uncertain-attempt rules and retain the conservative charge. Any different attempt must be an independently allowed native turn or operation. |
| Digest, lineage or receipt mismatch | Record the native integrity stop and preserve evidence and unsettled custody for investigation. |
| Owner cancellation, deadline or capacity exhausted | Stop admitting new requests. Reconcile active work, retain verified results and outstanding exposure, and release only provably unused holds through native rules. |

Implement an effect-free `interrupt` node for a recoverable local I/O failure or
operator pause. A failed node can use `Command(goto=...)` to reach that node,
with conditional ordinary edges suppressed on the recovery path. For abrupt
process loss, continue the same thread from the latest checkpoint after
reconciliation. For an explicit pause, `run` reports it and `resume` passes
`Command(resume=...)` to acknowledge it, then reloads custody before routing.
The interrupted node starts again from its entry. A resume acknowledgement
carries scheduling intent only. Keep native cancellation effective during a
pause and at every dispatch gate. [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)

Acceptance requires fault injection around retained reasoning requests and
responses, capacity reservation, Case submission and settlement, snapshot
publication, both native arm bindings, and result and terminal publication.
In particular, `Study.commission` can persist the native submission before the
Coordinator slot record, and `_run_arm` can submit before its arm record.
Recover those gaps from exact operation identity and digest. Prove the native
path for each gap or make a focused fix before enabling scheduler-driven
continuation for that operation. Apply the same check when terminal Case
publication exists but the Coordinator has yet to settle it.

## 6. Progress, termination and status

Recompute `ProgressLimits`, protected work and route-specific headroom from
settled native records. Retain the distinct precommitment and execution
allowances. Move from exploration to decision or closure while committed
Cases, both arms and interpretation still fit. Prefer free settlement and
publication work before considering a new turn. Tool selection preserves useful
investigation, validation feedback and bounded correction. A shortfall enters
the protected closure menu when available. End only after native closure, or
expose a recoverable operational or integrity stop. Report unresolved work
with its native status and keep science verdicts tied to their recorded inputs.

Use `RemainingSteps` for scheduler headroom. At the routing node, preserve
enough supersteps for the longest configured bounded decision and reconciliation
path before opening another discretionary turn. Route to a decision, native
closure or an operational pause while those transitions still fit. Treat an
actual `GraphRecursionError` as an operational fault. Headroom is recalculated
on each invocation. Native journals and ledgers continue to own cumulative
attempts, token envelopes, provider and aggregate ceilings, protected
allowances and time. [LangGraph recursion control](https://docs.langchain.com/oss/python/langgraph/graph-api-control-flow#handle-recursion-with-remainingsteps) ·
[Pinned loop](https://github.com/langchain-ai/langgraph/blob/1.2.25/libs/langgraph/langgraph/pregel/_loop.py#L1936)

Expose runner, checkpoint ID and time, pending and last completed node,
interrupt reason and current round or operation through Coordinator `status`.
Read the graph projection from one checkpoint snapshot. The native projection
supplies terminal state, active children, deadline and balances with their
own provenance. A pending node is a scheduling position. An active worker
requires worker or native dispatch evidence. An idle graph requires verified
native terminal evidence before reporting study completion. Keep operator
observability local through this status and retained receipts, with RSI's
isolation from automatic tracing. [LangGraph StateSnapshot](https://reference.langchain.com/python/langgraph/types/StateSnapshot)

## 7. Historical replay and migration

Set `arh_runner: langgraph` on a fresh, compatible preflight spec. Omit the
default native field from serialized grants, following RSI. Reject unsupported
profiles, conflicting runner options and native `resume` before credential
loading. A new owner grant binds the runner and reviewed revision for its
lifetime. Historical replay uses the original revision, original grant and
original native custody independently of the new SQLite file. Use
`coordinator verify` to inspect history. LangGraph time travel can execute
downstream nodes again and belongs in isolated substituted-provider fixtures.
[Native replay workflow](../workflows/benchmark-v5-standalone-research.md#authority-cancellation-and-replay) ·
[LangGraph replay behavior](https://docs.langchain.com/oss/python/langgraph/use-time-travel)

The native execution baseline is `e827f066fc8bb42025832fe6050b0386c21ae650`.
For this design, native `verify` completed with provider credentials removed
for the three earlier grants and the completed grant from their exact
revisions. The earlier grants closed as inconclusive with no published
Evaluation snapshot. The final replay recovered the four-history snapshot,
38 formal Evidence targets in the retained roster, exact paired lineage and
the two inconclusive verdicts. The final result, accounting and offline replay
artifact hashes match the index. Mechanism A's unavailable parent observation
left opportunity unknown and formal Evidence comparison withheld. Mechanism B
supplied three correct removals, and both controls had measured zero
opportunities. The mechanism rule was
`paired_delivery_incomplete_no_prior_breach`. Use the retained study and its
sanitized index as the oracle. [Completed study and artifact index](../artifacts/benchmark-v5-standalone/study.md) ·
[Verification index](../artifacts/benchmark-v5-standalone/verification-index.json)

## 8. Incremental implementation and provider-free acceptance

1. **Establish the dependency and runner configuration.** The reviewed #310
   merge is the implementation base. Both runners share checkpoint I/O,
   resume input validation, one-snapshot status projection and guarded
   operational recovery. The ARH routes and RSI campaign rules live in their
   respective workflows.
2. **Establish parity.** Bind the runner at preflight. Schedule the existing
   single-turn path through the real Coordinator CLI for reasoning-only and
   retained execution fixtures. Compare native and graph artifacts on matched
   inputs in separate roots with substituted provider transports and network
   blocked. Keep the existing four-history CLI test as a native reference.
   Reuse the retained-decoy CLI rehearsal's semantic Evidence, carried
   admission and roster-completion variants for both runners. Check plan
   freeze and reasoned decline, independent review and
   exact-digest grant admission, Case commissioning and settlement, blind
   qualification, pre-prediction eligibility and matching, roster and snapshot,
   both canonical arms, exact parent and judgment reuse, separate verdicts and
   terminal interpretation. Compare scientific payloads and lineage after
   resolving fixture-local identities. Check grant and runtime bindings
   directly within each root.
3. **Move deterministic work to conditional routes.** Use the retained
   wrong-slot and wrong-Source trajectories to verify sole-Case binding,
   explicit choice on ambiguity, Source discovery and pagination. Exercise
   failed draft recovery, failed documentary utility, imported enrollments
   and insufficient roster capacity. Assert identical authoritative scientific
   outputs for equivalent operations and count the removed administrative
   turns separately. Test any difference in accounting against actual fixture
   receipts. Assert protected completion availability under low route,
   aggregate, stage and scheduler limits.
4. **Prove recovery and operator status.** Reopen the graph through real
   `run`, `resume`, `status`, `cancel` and `verify` entry points. Inject
   process loss, explicit pause, malformed checkpoint references, cancellation
   on either side of dispatch, uncertain attempts and settled publication
   ahead of the checkpoint. Reconcile receipts and confirmed, estimated,
   conservatively charged and outstanding amounts. Assert zero duplicate
   dispatches and zero dispatch on verification or after cancellation or
   expiry. Compare status under concurrent reads, and verify completed
   artifacts with the saver unavailable. Run focused and full repository
   tests, perform the code-quality review and preserve original replay roots.
   [Existing CLI lifecycle test](../../tests/research/test_standalone_coordinator_lifecycle.py) ·
   [Retained-execution CLI fixtures](../../tests/research/test_standalone_decoy_execution.py) ·
   [Retained tool regressions](../../tests/research/test_standalone_current_case.py) ·
   [Native accounting checks](../../tests/research/test_coordinator_provider_accounting.py)

The acceptance criterion is orchestration correctness with equivalent evidence
and authority. Scripted parity and recovery tests establish that property.
Count removed administrative turns as an operational measure. A claim about
live autonomous performance requires a separate study and owner approval.
This design phase used zero paid provider calls.


## 9. Operator examples

Use the same approved revision and private root for `run`, `status`, `resume`,
`cancel` and `verify`. The normal native status includes aggregate capacity
and child activity. The ARH workflow section adds the round, next node,
checkpoint and native operation holds. The operation basis describes the
ledger value. For Evaluation it is the committed stage rate. Case settlement
can combine individually verified receipts with reservations for unresolved
attempts. Operator acknowledgement of a pause keeps the same grant and
operation identity.

Selected workflow fields after a reasoning response was retained, before its
provider completion and settlement were published:

```json
{
  "runner": "langgraph",
  "phase": "operator_recovery",
  "next_nodes": ["operator_recovery"],
  "checkpoint": {"state": "paused"},
  "operator_interrupts": [
    {"reason": "transient_local_io", "phase": "coordinator_turn"}
  ],
  "operations": [
    {
      "operation": "reason-000000",
      "consumed_attempts": 1,
      "settlement": null,
      "state": "uncertain",
      "basis": "grant_ceiling"
    }
  ]
}
```

A completed reasoning-only run has an empty `next_nodes` list, checkpoint
state `idle`, native terminal reason `precommitment_recorded`, and scientific
review status `pending`. `verify` reads the native artifacts even if the
scheduler database is unavailable. A malformed or missing operational
checkpoint is a custody issue for a running grant. The preserved scientific
records and native ledger provide the replay evidence.
