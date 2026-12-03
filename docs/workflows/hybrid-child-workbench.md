# Independent Hybrid children in Workbench

The [experiment specification](../agent_architectures/hybrid-child-experiments.md)
defines the two treatments, their original Hybrid controls and their research
gates. The recorded entry point continues to take inert response values. The
Workbench worker uses the same action sequence, verified origin, request builders
and deterministic publication under a durable phase approval.

## Freeze and inspect

Use the clean revision named in the private Workbench proposal, the existing
Benchmark v4 custody, and an owner-only Workbench root with its own provisioned
task. The proposal seals both arms and both treatments. Each Run binds the
proposal digest, exact parent manifest, all 35 ordered Condition projections,
capability and request versions, model settings, conditional prerequisites,
and slot allowances. The freeze command does not increase the task allowance.

```sh
uv run python -m private_client_graph.workbench.hybrid_execution \
  "$PCG_RESEARCH_ARTIFACTS" "$HYBRID_WORKBENCH_PROPOSAL" \
  --sha256 "$HYBRID_WORKBENCH_PROPOSAL_SHA256" \
  --parent-run "$HYBRID_PARENT_RUN_ID" --capability hybrid-pruning
```

Use `hybrid-evidence-completeness` for the other treatment. This is a local
operator workflow. The existing browser design catalogue has nine designs.
Inspect these research Runs through their retained artifacts, execution status,
and the authorized replay reader.

## Authorize and stop

Use the existing local Workbench `POST /api/research/v1/plans/{id}/authorize`
command with the frozen `plan_digest`, task identity, reviewed task usage and
allowance, `approved: true`, and `hybrid_phase: "canary"`. Use a distinct
invocation ID per submitted approval. The initial phase admits `A0`, `B0`,
`C0`, `D0` in each Run. The shared canary task ceiling is 24 attempts across
all four Runs. Each phase reservation spends its full allowance even when
provider usage is missing. Workbench checks the exact initial request and its
UTF-8 envelope, including 512 bytes for framing. Conditional Completeness
requests must fit the existing 65,536-byte envelope. These are local request
limits. The dollar ceiling uses the provider's combined context limit and the
worker's output limit at peak pricing. Reported usage outside the provider
context or output allowance stops execution for inspection.
[DeepSeek model context](https://api-docs.deepseek.com/api/list-models/)
[Chat Completions limits](https://api-docs.deepseek.com/api/create-chat-completion/)

Workbench seals each canary and stops. Review both arms for the treatment before
authorizing its remainder. Require zero integrity breaches, zero provenance
breaches, zero newly unavailable graphs, zero confirmed incorrect removals,
and zero materially misleading additions. An uncertain reservation stays
counted and pauses the Run. A normal stop can continue under a new explicit
approval for the same phase by setting `continuation: true`. The worker reuses
matching sealed receipts and resumes with the first unreserved operation.

The remainder requires a separate approval with `hybrid_phase: "remainder"`
and `continuation: true`. The durable grant binds the sealed canary and the
remaining slot and dollar ceilings. Its cumulative shared task ceiling is
171 attempts, of which up to 147 belong to the remainder. Each treatment
can advance independently. The graph-stage worker schedules zero upstream
attempts, retries, or Evidence judgments.

### Owner-authorized research continuation

The approved Hybrid research characterization binds the exact remainder draft,
original four Run IDs and canary seals. Use the approved draft in the task
root and the independently reviewed successor Workbench revision. Each
explicit remainder approval includes the digest of its reviewed continuation
binding. The durable grant retains the original verdict, the failed canary
seal where applicable, the research purpose, and the reviewed executable.
An operator seals the exact release revision and Workbench code digest with
the independent approvals and required CI check after verifying them. The
continuation binding commits that release record and requires its revision
and code digest to match the executable.
This scope admits Arm 2 Pruning's sealed C0 publication failure for research.
All four Runs preserve their existing canary outcomes, phase slots, ledger
and graph execution snapshot. The original progression criteria apply to
each completed treatment.

## Canonical evaluation on new proposals

The Hybrid child freeze command defaults to one combined proposal for both graph
phases and canonical semantic evaluation. Review separate graph and judge
ceilings. The verified canary still gates the remainder. A newly unavailable
canary graph holds the Run for review. After both graph phases seal, the same
Workbench assessment worker verifies the complete graph roster and evaluates the
approved pair inventory. Use `--exact-only` to explicitly select graph diagnostics
with phase-specific graph approvals. Previously frozen phase approvals retain
their original scope and can be replayed.

## Evaluate historical graph-only proposals after both phases

`hybrid_evaluation.prepare_evaluation` replays the completed Run and produces
the existing canonical Benchmark v4 graph results and semantic pair inputs.
Compare each treatment with its matching Hybrid parent using all 35 Conditions
and the original qualified denominators. Report U8 graph and citation results
separately. Project compatible sealed pair judgments through the canonical
Evidence scorer. Enumerate novel requests after publication and obtain a
separate approval for any judge dispatch. Unresolved credit yields conservative
score bounds. Use an inconclusive progression verdict when the bounds preclude
a decision.

Report Qualified Graph F1, Evidence-Adjusted F1, Evidence Support, Proof
Completion, and Multi-Source Coverage. Include availability, fallbacks, per-arm
deltas and the equal-weight mean. Report incremental attempts, provider tokens,
cost, and latency where measured consistently. The two arms are paired
development experiments.

Pruning advances only if it removes at least one qualified false positive in
each arm, removes zero qualified true positives, preserves surviving attachments
and all publication outcomes, leaves U8's exact graph intact, and improves
qualified Graph F1 in both arms. Retain unresolved flags as diagnostics.

Completeness advances only if it preserves relationship identities, existing
Evidence and publication outcomes, and its qualified Proof Completion lower
bound exceeds the parent's upper bound in both arms. Retain documentary
verdicts blind to treatment outcomes where practicable. Report materially
complementary, redundant, irrelevant and misleading additions separately.
Require at least 90% materially complementary additions and zero materially
misleading additions. The historical Reflector-based treatment failed its
documentary-quality gate.
