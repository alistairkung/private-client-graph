# Composable Agent Architecture

**Design proposal. Control flow and publication are agreed. Conditional slot commitments are open.**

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
specific ancestral artifacts needed by the capability. The capability receives
read-only verified inputs for the Condition.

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

At every replay step, the same capability version, frozen plan, verified inputs
and sealed receipts must produce the same typed action and payload. Deterministic
tool outputs are reproduced and checked before they inform later actions. Replay
uses sealed model receipts and preserves the original outcome of uncertain
reservations. The existing evaluator remains authoritative for scoring.

The design is scoped to research and uses explicit injection for the two
capabilities. A registry, generalized workflow engine and runtime wiring are
outside this proposal. See [ADR 0009](../adr/0009-share-one-fixed-configurable-analysis-pipeline.md)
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

## Provider-free equivalence gate

Use merged baseline `b42596af715257604e138c662729fabe07638413` for all
unchanged paths. Cover all nine [selectable Agent Designs](README.md) and their
supported historical versions. Verify the eight matched Reflector-chain Run
projections, the four comparator Run projections and the sealed 14-Run
Benchmark v4 baseline from retained artifacts. Compare at the Run and
Condition or attempt level as applicable.

| Comparison point | Required match for unchanged paths |
| --- | --- |
| Requests | Exact rendered prompts and request bodies, schemas, model settings, hashes, slot eligibility and conditional dispatch decisions. |
| Publication | Original success, failure, unavailable and fallback outcomes. Match canonical graph identity and relationships, exact Source–quotation attachments, graph and Evidence provenance, and flag identity, disposition and origin. |
| Execution | Original attempt IDs and parent bindings, reservations, ceilings, sealed receipts, usage and attribution. Reproduce continuation and uncertain-attempt outcomes from retained records or deterministic fixtures. |
| Search | Exact ordered Source hashes, query and passage IDs, Unicode spans, ordering, coverage and omissions. Verify byte-identical deterministic search records. |
| Evaluation | Canonical Benchmark v4 scores and bounds for Qualified Graph F1, Evidence-Adjusted F1, Evidence Support, Proof Completion and Multi-Source Coverage. Match per-Condition outcomes, denominators, U8 reporting and compatible sealed judgment reuse. |

The closeout already established request formation with existing builders for
all 57 published graphs across the two Hybrid arms. After design approval,
use those graphs for offline input and request checks, then use fixtures to
exercise child publication, unavailable parents and interrupted execution.
For each new capability, compare typed action sequences and payloads during
replay, including skipped actions. Verify that the runner rejects a request
outside the frozen authorization or a tool input from a different Condition.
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

## Open decision on conditional slot commitments

The initial model request can be frozen byte for byte. A Completeness selection
request depends on the sealed planning receipt and the deterministic search
result. Its exact body becomes available only after those operations.

Should each conditional model slot freeze its required predecessors and the
versioned rule that derives the request, or should the capability identify the
predecessors at execution time within the slot's frozen request type and limits?

- **Recommended. Freeze the predecessors and derivation rule per slot.** For
  Completeness selection, bind the named slot to a verified planning receipt
  and search result for the same Condition. Use the versioned derivation to
  verify the exact request before reserving the attempt and bind its digest to
  the receipt. A scan with no passages leaves the slot unused. The capability
  supplies the ordering and derivation rules, which the runner enforces through
  the frozen contract.
- **Let the capability identify predecessors during execution.** Freeze its
  version, allowed request type, slot and ceilings. Retain the actual verified
  predecessor bindings and request digest when the capability requests the
  slot. The frozen plan then authorizes an envelope for the operation, and the
  execution record supplies the specific derivation inputs.
