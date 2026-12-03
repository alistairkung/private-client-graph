# Composable Agent Architecture

**Architecture closeout.** M1–M6 implement the agreed composition across the
nine existing Workbench Agent Designs. The two Hybrid child compositions are
available for recorded execution.

## Architecture-wide objective

Refactor execution across all nine existing research Agent Designs. Compose
each design from explicit injected behaviours, typed context strategies and
deterministic tools wherever they share a contract. Consolidate shared
execution mechanics such as lineage verification, plan commitments,
authorization, reservations, receipt custody and replay. Each Agent Design
keeps its public identity and versioned behaviour.

The retained-graph runner is the first shared seam. It serves designs that
actually consume a published Canonical Graph. Reconciliation consumes verified
worker outputs, Discovery and extraction start from frozen Sources, and name
resolution can consume a retained extraction. Give these paths context and
execution interfaces that fit their inputs, and share the operational primitives
they need. Preserve specialized domain operations and capability-specific
request, validation and publication contracts. Keep composition explicit in
each design and let the migrations establish where a shared interface earns
its place.

## M1 · Independent Hybrid children

The recorded entry point can freeze two independent research Runs from the
same verified Hybrid Reconciliation Run in each retained arm. Each child injects
one capability into the retained-graph runner. The children share a control
graph and evaluate one intervention each. See the
[proposed Hybrid child experiments](hybrid-child-experiments.md) for the paid
execution prerequisite, the frozen matrix, and the progression criteria.

```text
Verified Discovery worker outputs → Verified Hybrid Reconciliation Run
                                     ├─ Pruning child Run
                                     └─ Evidence Completeness child Run
```

Both children bind the same Hybrid Run and per-Condition graph commitments.
Keep the full Condition roster and its inherited unavailable outcomes.
Chaining the capabilities would change the second capability's inputs and
possibly its eligible Conditions. A combined Run needs a separate decision on
ordering, publication and failure propagation.

## Retained-graph runner

The caller supplies a verified parent Run and one explicit, versioned
capability selector. The trusted composition root binds that capability’s
versioned request derivation, tool and publication authority independently.
Before freezing, continuing or replaying a child, the runner checks the parent
commitment against the authoritative Run Artifacts. It binds
the parent Experiment, Run, plan and version, the ordered Conditions and frozen
Sources, and each published graph or unavailable outcome. It also binds the
specific ancestral artifacts needed by the capability.

The recorded runner owns the execution lock, attempt reservations and ceiling
checks, receipt custody, and replay. It accepts inert response fixtures.
Provider dispatch for the existing Workbench designs uses the shared execution
session, durable Workbench approval, and the task ledger. A live Hybrid child
requires its own authorized Workbench binding. The child plan freezes the
capability version, initial request commitments, conditional derivation rules,
eligible slots and ceilings. Before each dispatch the runner
checks the slot, request commitment and remaining authority. Continuation reuses
matching sealed receipts. Uncertain reservations stay counted and are never
automatically reissued. Replay uses the same deterministic validation and
publication path with provider access disabled.

### Agreed control flow

The injected capability owns its internal control flow. It derives one typed
next action from the frozen plan, verified Condition inputs and the ordered
history of verified operation outcomes, including sealed receipts. Its
decisions cover eligibility, conditional steps and terminal policy. It
returns actions as values. The runner checks actions and their payloads against
the independently bound authority and the frozen execution contract.
Capability-specific branching stays inside the capability.

| Next action | Runner responsibility |
| --- | --- |
| Invoke model | Verify the derived request, attempt slot and ceiling. Recorded execution reserves the slot and seals the fixture. Current live Workbench executions reserve under their approved invocation and seal the provider receipt. |
| Execute deterministic tool | Check that the operation is permitted and its inputs are bound to this Condition. Execute the approved tool and verify its retained output on replay. |
| Publish | Verify the parent graph commitment, Condition identity and capability version. Apply the permitted typed changes through deterministic publication. |
| Terminate | Validate and retain the explicit Condition outcome under the frozen contract. |

### Agreed conditional attempt slots

When constructing the plan, the capability declares the required predecessor
operation identities and versioned request derivation rule for each conditional
model slot. The frozen plan fixes those dependencies and the scope of execution
authority. The runner enforces the declarations uniformly across capabilities.

Before reserving a conditional attempt, the runner verifies that all required
predecessor outcomes are sealed and valid and belong to the same authorized
Condition and lineage. It verifies the exact request using the frozen
derivation rule and checks the requested slot, model settings and remaining
budget against the approved authority. The execution receipt binds the actual
predecessor output hashes and derived request digest. The capability may only
use the declared prerequisites and slots within the frozen authority.

Completeness selection binds the planning receipt and deterministic search
output. A valid branch with no further invocation leaves the conditional slot
unused. Retain the skip outcome for replay.

### Agreed replay and continuation

Reconstruct the typed action sequence from the frozen plan and authoritative
retained execution records. At each step, the same capability version,
verified inputs and retained operation outcomes must produce the same action
and payload. Replay checks the reconstructed actions against the following records.

- Attempt reservations and sealed model receipts.
- Deterministic tool inputs and reproduced outputs.
- Recorded skips and unused conditional slots.
- Committed publication and termination outcomes.

Those records carry the operation identities, ordering and payload commitments
needed to detect unexpected, missing or substituted operations. An action that
cannot be reconstructed or independently verified against the authoritative
records is a contract failure. A write-once completion digest in the existing
session records seals the final outcomes. Shared replay locking gives the
reader a coherent view of receipts, results and closure.

A valid interrupted recorded Run can continue from its last verified outcome
under its frozen plan. A reservation without a sealed completion stays uncertain
and is never automatically reissued. Replay verifies committed results and
uses no provider access. The existing evaluator remains authoritative for
scoring.

### Agreed verified input projection

Before freezing the execution plan, the runner and verified origin adapters
resolve the authoritative artifacts, verify lineage, and assemble a typed,
read-only input projection for each capability and Condition. The capability
receives verified domain values with deeply immutable nested contents. Artifact
access stays with the runner and adapters.

Both capabilities receive the verified parent graph, frozen ordered Sources,
exact Evidence and applicable provenance. Pruning also receives the verified
Discovery worker outputs for that Condition. Carry explicit parent outcomes
for an unavailable graph and a published empty graph. The projection exposes
only the inputs required by its capability. Benchmark references stay in the
evaluation workflow downstream of publication.

Freeze the projection schema version, origin commitments and deterministic
construction rules with the plan. On continuation and replay, reconstruct the
projection from the same authoritative artifacts and verify it against those
commitments. The retained artifacts remain authoritative for the input data.

### Research scope

The research scope keeps the fixed Shared Analysis Pipeline as a separate
interface. Compose the research designs through explicit injection and their
own stage sequences. See [ADR 0009](../adr/0009-share-one-fixed-configurable-analysis-pipeline.md)
and [ADR 0010](../adr/0010-keep-research-artifacts-authoritative.md).

| Capability | Supported parent and path | Ordering and publication |
| --- | --- | --- |
| **Pruning** | Recorded Exact-Edge v2 over Hybrid or Discovery. Live Workbench Exact-Edge over verified Discovery. Both require both sealed Discovery worker outputs. | Critique the parent’s published relationships, then apply typed removals and uncertainty annotations. Preserve surviving attachments. A failed Pruning result can be unavailable. |
| **Evidence Completeness** | Recorded v4 over Hybrid or published Exact-Edge Reflector. Live Workbench over its verified Reflector origin. The parent supplies the graph, frozen Sources, exact Evidence and applicable Reflector flags. | Seal the plan, scan the frozen Sources, then reserve selection only if the admitted search returned passages. Apply verified Evidence additions atomically and retain the parent on fallback. |
| **Evidence Recovery** | Workbench and replay over the verified Exact-Edge Reflector contract in [ADR 0012](../adr/0012-bind-evidence-recovery-to-verified-reflection.md). | Plan, scan and reassess each eligible unresolved Reflector flag. Preserve the original per-flag attempt identities, Source commitments and publication rules. |

Both recorded Hybrid children use the actual Hybrid graph. Pruning also uses
Hybrid’s ancestral worker outputs. Hybrid’s unresolved claims have their own
semantics. A Hybrid-based Completeness packet starts without Reflector flags.
The historical Completeness readers preserve their original full-context and
search formats. The two Hybrid children freeze independently. Capability
chaining, including
feeding a recorded Pruning result into Completeness, requires a separate
ordering and provenance contract.

### Agreed publication contract

`Publish` carries explicit, capability-specific domain operations bound to the
exact parent graph commitment, Condition identity and capability version.
Pruning may request removals of existing relationships and uncertainty
annotations on retained relationships. Evidence Completeness may attach exact,
Source-attributed Evidence to existing relationships. Each capability has
authority over its own operation types. An empty change set is valid and
preserves the parent graph.

The deterministic publication path checks those bindings and mutation limits,
applies the changes to the verified parent, constructs the Canonical Graph,
and verifies preservation and provenance before committing the result
atomically. The capability continues to own its publication policy, including
its existing failure and fallback outcomes.

## Context and deterministic retrieval interfaces

- [ReconciliationContextStrategy](../../private_client_graph/research/reasoned_reconciliation.py)
  selects exact Sources from a verified Discovery worker packet. The selection
  is checked against the frozen Sources, and the full authoritative Source
  inventory stays available for deterministic graph construction. Both current
  Workbench Reconciliation designs use `full-source-v1`. A fixture can supply a
  different strategy in request preparation. Live admission of a different
  strategy requires a new frozen design commitment and replay binding.
- [RetrievalTool and RecordedRetrieval](../../private_client_graph/research/retrieval.py)
  accept a typed search intent and ordered Sources and return attributed Source
  spans. `literal-source-search-v1` wraps the existing scanner. The recorded
  runner admits that registered tool and content-committed inert alternate
  fixtures. The tool result is verified against exact Source order, hashes,
  spans and limits. A new live tool requires a registered version, reproducible
  scoring and ordering rules, and a frozen provenance and replay contract.
- [Retained graph action selection](../../private_client_graph/research/retained_graph.py)
  receives detached domain values from the verified parent projection. The
  runner dispatches model, tool, publication and termination actions without
  capability-specific branches. Workbench adapters preserve existing slot IDs,
  accounting and result formats. Both paths call the shared Pruning and
  Completeness decisions and publication operations.

## Implemented migration

| Milestone | Shipped scope |
| --- | --- |
| [M1](https://github.com/alistairkung/private-client-graph/pull/259) | Recorded Pruning and Evidence Completeness children with verified Hybrid parents, fixture execution and replay. |
| [M2](https://github.com/alistairkung/private-client-graph/pull/260) | Reflector family shares the Run execution session. Shared Pruning and Completeness decisions and publication work across the compatible origins. Recovery retains its specialized per-flag behaviour for execution and replay. |
| [M3](https://github.com/alistairkung/private-client-graph/pull/261) | Explicit Reasoned and Hybrid Reconciliation behaviours over verified worker context. Workbench request authorization checks the exact frozen request before reservation. |
| [M4](https://github.com/alistairkung/private-client-graph/pull/262) | Parallel Discovery shares execution admission and keeps independent worker requests and deterministic merge. |
| [M5](https://github.com/alistairkung/private-client-graph/pull/263) | Hackathon Baseline and Evidence-Focused Extraction share extraction execution. Extraction + Name Resolution adds bounded resolution over the verified retained extraction. |
| [M6](https://github.com/alistairkung/private-client-graph/pull/264) | Shared attempt handling and versioned operations replace duplicated dispatch and review logic. Historical readers and adapters preserve sealed formats and supported earlier design versions. |

The six implementation PRs merged in milestone order. The resulting `main`
tree at `5fe6fab1` is identical to independently reviewed `b24ab1e6`.
[Implementation merge](https://github.com/alistairkung/private-client-graph/commit/5fe6fab1bff70ee7f3455fc9e8df4338f0557334)

## Provider-free equivalence gate

Require provider-free behavioural equivalence before switching any existing
path or removing its superseded machinery. Compare each migrated path against
its existing implementation using the same frozen inputs and fixtures or
sealed receipts. Preserve historical readers and replay through the original
commitments. Use merged baseline `b42596af715257604e138c662729fabe07638413`
as the common regression reference for all nine [selectable Agent Designs](README.md)
and their supported historical versions. Verify the eight matched
Reflector-chain Run projections, the four comparator Run projections and the
sealed 14-Run Benchmark v4 baseline from retained artifacts. Compare at the Run
and Condition or attempt level as applicable.

| Comparison point | Required match for existing paths |
| --- | --- |
| Requests | Exact rendered prompts and request bodies, schemas, model settings, hashes, slot eligibility and conditional dispatch decisions. |
| Publication | Original success, failure, unavailable and fallback outcomes. Match canonical graph identity and relationships, exact Source–quotation attachments, graph and Evidence provenance, and flag identity, disposition and origin. |
| Execution | Original attempt IDs and parent bindings, reservations, ceilings, sealed receipts and their integrity checks, usage and attribution. Reproduce continuation and uncertain-attempt outcomes from retained records or deterministic fixtures. |
| Search | Exact ordered Source hashes, query and passage IDs, Unicode spans, ordering, coverage and omissions. Verify byte-identical deterministic search records. |
| Evaluation | Canonical Benchmark v4 scores and bounds for Qualified Graph F1, Evidence-Adjusted F1, Evidence Support, Proof Completion and Multi-Source Coverage. Match per-Condition outcomes, denominators, U8 reporting and compatible sealed judgment reuse. |

The implementation closeout exercised all nine Workbench designs with 35
Conditions each, matched the 12 retained projections and the sealed 14-Run
baseline, and formed both existing child requests for all 57 published graphs
across the two Hybrid arms. The fixture runs verified cross-origin composition,
publication, unavailable parents and interrupted execution.
Verify projection reconstruction, deeply immutable nested inputs and explicit
unavailable and empty graph outcomes. Reject substituted parent or worker
artifacts and mismatched projection commitments. Check that the capability
receives only its declared domain inputs.
For each new capability, compare typed action sequences and payloads during
replay, including skipped actions. Verify that the runner rejects a request
outside the frozen authorization or a tool input from a different Condition.
Interrupt and continue at every operation boundary, especially between
planning, search, selection and publication. Include interruptions after
reservation and before receipt sealing, and after a terminal outcome commits.
Verify that the uncertain attempt stays counted, the committed outcome remains
authoritative and an inconsistent record fails verification.
Exercise missing, invalid and substituted predecessor outcomes, a mismatched
derived request and an undeclared slot. Verify rejection before reservation and
check that a recorded skip leaves the slot unused on continuation and replay.
Exercise empty publication, incorrect parent, Condition or capability
bindings, and claims outside the capability's mutation authority. Verify that
rejected changes and construction failures yield the existing capability-specific
outcome without partial publication.
The retained baseline establishes compatibility for existing paths. New Hybrid
child outcomes require a separately approved experiment.

The private closeout report is retained under
`runs/reflector-benchmark-v4-integration-2026-12-03`. Recovery remains
experimental with zero headline metric gain. Evidence Completeness remains
experimental and retains the failed documentary-quality verdict. See the
[supplementary evaluation](../../research/results/benchmark-v4-semantic-reliability/supplementary-results.md).
