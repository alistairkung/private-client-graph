# Composable Agent Architecture

**Design proposal. The architecture-wide objective and M1 scope are agreed. The migration roadmap is proposed.**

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

Start two independent research Runs from the same verified Hybrid
Reconciliation Run in each retained arm. Each child injects one capability
into a retained-graph runner. This gives Pruning and Evidence Completeness
the same starting graph and makes each intervention measurable on its own.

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
capability. Before freezing a child and on continuation or replay, the runner
checks the parent commitment against the authoritative Run Artifacts. It binds
the parent Experiment, Run, plan and version, the ordered Conditions and frozen
Sources, and each published graph or unavailable outcome. It also binds the
specific ancestral artifacts needed by the capability.

The runner owns the execution lock, attempt reservation and budget checks,
provider dispatch under a separately authorized frozen plan, receipt custody,
and replay. Reuse the existing artifact and accounting primitives. The child
plan freezes the capability version, initial request commitments, conditional
derivation rules, eligible slots and ceilings. Before each dispatch the runner
checks the slot, request commitment and remaining authority. Continuation reuses
matching sealed receipts. Uncertain reservations stay counted and are never
automatically reissued. Replay uses the same deterministic validation and
publication path with provider access disabled.

### Agreed control flow

The injected capability owns its internal control flow. It derives one typed
next action from the frozen plan, verified Condition inputs and the ordered
history of verified operation outcomes, including sealed receipts. Its
decisions cover eligibility, request content, conditional steps, response
validation and publication policy. Capabilities return actions as values.
The runner validates and executes each permitted action using the frozen
execution contract. Capability-specific branching stays inside the capability.

| Next action | Runner responsibility |
| --- | --- |
| Invoke model | Verify the request commitment, authorization, attempt slot and budget. Reserve before dispatch and retain the authoritative receipt. |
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
and payload. Verify the reconstructed actions against:

- Attempt reservations and sealed model receipts.
- Deterministic tool inputs and reproduced outputs.
- Recorded skips and unused conditional slots.
- Committed publication and termination outcomes.

Those records carry the operation identities, ordering and payload commitments
needed to detect unexpected, missing or substituted operations. An action that
cannot be reconstructed or independently verified against the authoritative
records is a contract failure. The execution records are the sole durable
account of the sequence.

A valid interrupted Run can continue from its last verified outcome under its
existing authority. A reservation without a sealed completion stays uncertain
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

| Capability | Verified inputs | Publication policy |
| --- | --- | --- |
| **Pruning** | Hybrid's actual published graph, frozen Sources and exact Evidence, and both sealed Discovery worker outputs from Hybrid's verified ancestry. The graph defines the relationship IDs in scope. | Apply the existing Exact-Edge validation and removal rules to those relationships. Preserve surviving Evidence, retain unresolved flags with the decisions, and record publication failures as unavailable. |
| **Evidence Completeness** | The same Hybrid graph, frozen Sources and exact Evidence. Use the existing shared literal Source scanner. | Reuse planning, deterministic scan and conditional selection. Admit exact quotations returned for the nominated relationship and Source. Publish valid additions atomically, preserving relationship identity and original Evidence. Retain the parent under the existing fallback rules. |

Hybrid's unresolved claims and Reflector flags retain their distinct semantics.
The initial Hybrid-based Completeness request has no Reflector flags. The
existing Reflector-based Completeness and Recovery paths retain their original
verified origins, inputs and flag semantics. [ADR 0012](../adr/0012-bind-evidence-recovery-to-verified-reflection.md)
continues to govern Recovery.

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

## Proposed migration roadmap

| Milestone | Agent Designs and work |
| --- | --- |
| **M1 · Validate the seam** | Build only the two Hybrid children, one for Pruning and one for Evidence Completeness. Use verified retained parents and deterministic fixtures to exercise plan freeze, execution, publication, interruption and replay. Keep the current execution and replay paths as compatibility controls. |
| **M2 · Migrate the Reflector family** | Move Parallel Discovery + Reflector, Parallel Discovery + Reflector + Evidence Completeness, and Parallel Discovery + Reflector + Evidence Recovery onto shared retained-graph execution in separate equivalence-checked steps. Preserve each origin contract, Reflector versions, Completeness context modes, and Recovery's per-flag planning and reassessment rules. Reuse the existing literal Source scanner where applicable. |
| **M3 · Migrate reconciliation** | Move Reasoned Reconciliation and Hybrid Reconciliation to injected reconciliation behaviours over the verified Discovery worker context. Share worker admission and request execution where the contracts align. Preserve Reasoned's disposition ledger and Hybrid's final-relationship selection and candidate accounting. |
| **M4 · Migrate Discovery** | Move Parallel Discovery to reusable worker execution over frozen ordered Sources. Preserve the independent Graph and Evidence Worker requests, role-specific validation, deterministic merge, and the retained worker contract consumed by reconciliation and the Reflector family. |
| **M5 · Migrate extraction and name resolution** | Move Hackathon Baseline and Evidence-Focused Extraction to the shared extraction infrastructure while keeping their frozen extraction contracts. Move Extraction + Name Resolution to an injected bounded resolution behaviour over a verified retained extraction. Preserve the fixed Shared Analysis Pipeline, graph construction and the existing retained extraction contract. |
| **M6 · Consolidate execution** | Remove superseded execution paths and duplicate mechanics once every current caller has migrated and the equivalence gate confirms their removal is safe. Keep historical readers, versioned replay adapters and any specialized implementation still required to interpret original commitments or continue supported frozen Runs. |

Validate M1 before migrating existing designs. The later milestones can land
in smaller PRs. Each migrated path must pass the equivalence gate before
callers switch. The roadmap is design-only. Implementation and any paid
execution use their own approvals.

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

The closeout already established request formation with existing builders for
all 57 published graphs across the two Hybrid arms. After implementation
approval, use those graphs for offline input and request checks, then use
fixtures to exercise child publication, unavailable parents and interrupted
execution.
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
Use the retained baseline to demonstrate compatibility for existing paths.
The Hybrid children have no historical treatment outcomes to compare. Any
later paid experiment needs its own approval.

The private closeout report is retained under
`runs/reflector-benchmark-v4-integration-2026-12-03`. Recovery remains
experimental with zero headline metric gain. Evidence Completeness remains
experimental and retains the failed documentary-quality verdict. See the
[supplementary evaluation](../../research/results/benchmark-v4-semantic-reliability/supplementary-results.md).
