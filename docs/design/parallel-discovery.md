# Parallel Discovery implementation specification

**Status** — Approved for implementation. Paid execution requires separate approval of the frozen Run plans.

See the [Parallel Discovery architecture](../agent_architectures/parallel-discovery.md)
for the catalogue entry and implementation status.

Parallel Discovery tests whether the complete two-worker design improves documentary evidence completeness while preserving graph accuracy on the frozen PCG Benchmark v4 workload. The approved workflow is two independent calls, a deterministic merge, one canonical graph per successful Condition, and the existing unified evaluation. Reasoned reconciliation, reflection, RAG and the two-call Graph Worker control are deferred.

## Worker prompts and output

Send both workers the same complete, ordered, frozen Sources. Each worker receives its own system prompt and the existing supported relationship vocabulary, direction conventions, explicit Source IDs, rules for operative state, and verbatim quotation requirements. The two requests contain only their respective instructions and the Sources. Worker outputs and benchmark references stay outside the other worker’s request.

| Worker | Prompt responsibilities |
| --- | --- |
| Graph Worker | Start from Hackathon Baseline’s graph instructions. Discover the complete operative relationship set, prioritising correct identity, type, direction and current status. Provide direct Source support for each proposal and flag material qualifications. |
| Evidence Worker | Reuse the material-evidence instructions from Evidence-Focused Extraction. Examine the full Source set for distinct passages that establish identity, direction, authority, timing, conditions, fulfilment, contradiction or supersession. Follow explicit references and unambiguous documentary chains. Emit a candidate for each passage confidently associated with an operative relationship, even when it establishes only part of the proof. Use repeated candidate rows for complementary quotations, including for relationships the Graph Worker may miss. Put contradictions, conditions, supersession and uncertain links in Documentary Findings when they cannot safely support an operative candidate. |

Both workers return the same two-list structured output.

- **Relationship candidates.** Reuse `SourcedRelationshipCandidate` with its named endpoints, relationship type, Source ID and exact supporting text. Use repeated rows to attach distinct supporting passages to an operative relationship. A passage may establish one part of the claim when read with the others.
- **Documentary Findings.** Each entry contains the subject relationship’s named endpoints and type, a kind (complementary support, condition, contradiction, supersession, identity or direction), one or more exact Source–quotation pairs, and a concise explanation. A finding can raise a relationship absent from both candidate lists. For an unconfirmed condition, cite the passage imposing it and describe what remains unconfirmed.

The Graph Worker and Evidence Worker have equal standing. Both can raise cited challenges. The structured worker contract belongs to Parallel Discovery and reuses the existing candidate and Source-attribution fields.

## Execution and failures

Use a fixed Parallel Discovery executor in the existing Agent Design registry and extend the finite Benchmark v4 plan and retained verifier for its two stable worker attempt roles per Condition. Reuse the existing Workbench supervisor, provider transport, reservation ledger and sealed receipts. [Agent Design registry](../../private_client_graph/research/agent_designs.py) · [Run plan](../../private_client_graph/research/run_plan.py)

- Use `deepseek-flash` for both workers at the provider’s default temperature, with thinking disabled, a 90-second timeout and zero retries. Use the existing Run token envelopes.
- Reserve both attempts under the approved Run and task limits before either is dispatched. Run the pair concurrently, with one pair in flight at a time. A full 35-input Run has 35 observation slots and at most 70 discovery attempts.
- Require both structured outputs. A valid empty candidate list is a completed output. Validate Documentary Finding citations against the attributed frozen Source before accepting the worker output. A provider error, timeout, malformed output or invalid finding citation makes the observation unavailable. Retain both attempts and their failure details. The existing graph builder validates the combined candidate rows. Construction failure also makes the observation unavailable. Continue with the next Condition when execution remains authorised.
- Continue from verified sealed receipts and derive any pending merge from those receipts. Reserved uncertain attempts stay counted and are never automatically retried. An unavailable Condition has no partial graph and contributes through the existing evaluator’s missing-graph handling.

## Deterministic merge and final graph

Combine the candidate rows from both workers. Use the existing exact endpoint identity and relationship keys, supported directions, and symmetric relationship normalisation. Keep one-worker proposals that pass canonical construction. Pool distinct Source–quotation pairs on matching relationships and deduplicate identical pairs on the same relationship. Preserve each quotation’s original Source attribution, including identical text from distinct Sources.

Documentary Findings and unresolved challenges are inspectable artifacts. They supply neither new candidate rows nor automatic vetoes. The merge performs no alias inference, direction correction or supersession judgment. If the workers propose opposing directed claims that both pass mechanical validation, retain both and surface the discrepancy. Rules that require reading intent or deciding operative status belong in the worker prompts. Verbatim matching establishes where a quotation occurs.

Pass the merged rows and frozen Sources through the existing canonical builder and publish the standard final graph. Feed only that verified graph into the unchanged Benchmark v4 evaluator, including the existing semantic-equivalence stage. In C0, the workers can complete the proof by supplying the parent deed, designation and delivery passages as candidate rows for the same operative relationship. [Canonical builder](../../private_client_graph/graph.py) · [Evidence evaluation](../workflows/semantic-evidence-diagnostic-v1.md)

## Provenance and Workbench

Freeze the design ID and version, worker roles, exact prompts and hashes, model settings, ordered Source and benchmark commitments, evaluator commitment, and attempt identities in the Run plan and manifest. Retain the original structured outputs, safe provider receipts and any failure details. Retain the merged candidate snapshot and final graph, linked to both verified receipts. The retained verifier checks those links and reconstructs the deterministic merge and graph before scoring.

For each worker, record attempt status, returned model and fingerprint where available, input, cached and output tokens, provider latency and estimated cost. Record parallel-pair elapsed time independently of the two provider durations. Account separately for discovery and the existing evidence assessment and preserve unavailable usage as unavailable.

| Stable ID | Display name | Description |
| --- | --- | --- |
| `extractor-v1` | Hackathon Baseline | Original single-pass relationship extraction. |
| `extractor-v2` | Evidence-Focused Extraction | Single-pass extraction prioritising comprehensive documentary evidence. |
| `extractor-v1-generative-resolver` | Extraction + Name Resolution | Baseline extraction followed by generative name resolution. |
| `parallel-discovery` | Parallel Discovery | Independent Graph and Evidence Workers with deterministic merging. |

Register Parallel Discovery as version `1`. Apply the three existing design renames as display metadata. Preserve existing IDs, behaviour, prompt commitments and historical Run compatibility.

Reuse the existing dropdown and show the selected design’s description beneath it. In performance plots, show its name, description and selected metric score on hover, keyboard focus or selection. In **Retained stage outputs**, group each Parallel Discovery Condition into Graph Worker, Evidence Worker and Deterministic Merge. Show each worker’s original candidates, findings and status. Show the final retained candidates, pooled evidence, deduplication, unresolved challenges and validation failures. Reuse the existing graph, Evidence and evaluation inspectors.

## Provider-free regression tests

- Verify independent requests with identical ordered Sources, distinct frozen prompts, and two reservations before concurrent dispatch. Cover caps, stable role IDs, completion in either order and one pair in flight.
- Cover complementary and duplicate quotations, one-worker proposals, identical text in distinct Sources, directed and symmetric relationships, unpromoted findings and challenged claims. Verify exact attribution, deterministic output and canonical validation failures.
- Cover empty outputs, timeout, parse failure, invalid finding citations, continuation with sealed or uncertain receipts, and no partial graph. Verify that a failed Condition leaves other Conditions executable.
- Verify retained replay and receipt linkage, one final observation per Condition, unchanged scoring and historical Run compatibility. Check the dropdown, Condition grouping, and plot inspection by hover, focus and selection with recorded fixtures.

Run the relevant Workbench checks and `uv run pytest`. Apply the repository’s mandatory final-diff review before handing back implementation.

## Controlled Benchmark v4 evaluation

Run four fresh, full-roster Runs in two matched blocks. Run Hackathon Baseline then Parallel Discovery in block one, and reverse the order in block two. Freeze the same 35 inputs, Source ordering, Flash settings and unified semantic-equivalence contract. Freeze each design configuration and worker prompt before dispatch. Use retained Evidence-Focused Extraction Runs as historical exact-only context.

Report both paired comparisons with qualified Graph F1, Evidence-Adjusted F1, Evidence Support, Proof Completion and Multi-Source Evidence Coverage. Prioritise gains in Proof Completion and Multi-Source Evidence Coverage. Apply a provisional guardrail of at most a 2 percentage point drop in mean qualified Graph F1. Include TP, FP and FN, per-Condition outcomes, construction failures, U8 as a separate diagnostic, latency, returned model fingerprints, token usage and cost. Compare evidence changes between compatible completed assessments. Treat the results as descriptive estimates of the complete design, including the second call, worker specialisation and deterministic merging.

| Campaign planning limit | Maximum |
| --- | ---: |
| Discovery attempts | 210 |
| Existing semantic evidence assessment attempts | 284 |
| Total attempts | 494 |
| Estimated spend ceiling | US$78 |

The campaign caps are planning limits. After implementation approval and validation, prepare the four frozen Run plans with verified pricing, aggregate ceilings and plan digests for separate approval before any paid call.
