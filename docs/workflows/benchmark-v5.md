# Benchmark v5 local research workflow

The approved [case-first design](../design/benchmark-v5.md) defines the scientific contracts. This CLI uses a private artifact root. Evaluation stays on the native research runner. The common evaluation preflight accepts a v5 snapshot or a versioned v4 request and delegates v4 to native Workbench planning.

## Provider-free case preflight

```sh
uv run python -m private_client_graph.research.benchmark_v5 discover
uv run python -m private_client_graph.research.benchmark_v5 preflight case.yml
```

A case request may contain a brief, a hypothesis or neither. For example:

```yaml
documentary_brief: A small fictional family trust file assembled for an annual officeholder review.
criteria:
  - unit: sources
    minimum: 4
    maximum: 6
  - unit: multi_source_targets
    minimum: 1
```

Use `interactive --save case.yml` for schema-driven prompts and review. Use `--kind batch` with a YAML request containing `template`, `max_cases` and typed `goals` to count outcomes from the same case workflow. A qualified case can be admitted with a caller criterion unmet.

The commissioning objective defaults to `relationship_coverage`, including in exploratory generation. Set `objective: negative_control` explicitly to commission an absence-of-support contrast. Use the brief and typed criteria to describe its scope. The objective guides construction. Benchmark use follows independent qualification and explicit snapshot selection.

`submit` returns a durable execution ID by default. Use `status`, `result`, `continue`, `cancel` and `verify` with that ID. Supply `--recorded responses.json` to submission and continuation for a provider-free transport fixture. This file maps each generation stage to a typed provider response. Waiting is optional. The root must be owner-only for all operations that retain case material.

## Snapshot and evaluation

Use `snapshots` to discover visible commitments and `pin-portfolio` to capture available admissions and `publish selection.yml` to commit an explicit selection by case IDs or a pinned portfolio and eligibility criteria. No candidate execution is used to select membership.

Use `designs` to discover registered IDs, versions, supported settings, and v5 eligibility. Then use `evaluation-preflight` and `evaluation-submit` with a YAML evaluation request containing the exact snapshot commitment and configuration. Use `evaluation-continue --recorded` for fixture evaluation. `verify --kind evaluation` reconstructs the native scores without a provider. `comparison-plan` commits a treatment before candidate submission and `compare` reads two retained Runs. V5 supports registered fresh-input designs plus Hybrid Reconciliation v1 and Exact-Edge Reflector v2. For v4, submit a request with `benchmark: v4` and its native `configuration`, including the exact frozen v4 commitment. Continue the resulting v4 Run with native Workbench authority. In v5, set `upstream_run_id` to the completed native Parallel Discovery Run on the exact snapshot and task for either retained Review design. Its graph publication and worker receipts are verified before a child can be approved.

The Coordinator's recorded RSI graph admission publishes the owner-approved graph
receipts into private v5 custody. A trusted caller can select that publication by
digest in `EvaluationRequest.protected_rsi_graph`. Preflight checks the exact
development snapshot, Case roster, ordered Sources and admitted predictions. The
native Run has zero graph attempts and a separate finite semantic judgment
allowance. Submit it with native `LiveAuthority` for the exact judge-only plan and
use `continue_evaluation(..., judge=...)` with the trusted substituted judge. The
ledger exercises native reservation and receipt verification using fixture usage
and estimated cost. The receipt replay reports an offline fixture observation
origin. Judge execution requires an isolated fixture task. Provider credentials,
CLI continuation and Coordinator study spending are disabled for this lane.

For v5 evaluation, `judge_calls` reserves a maximum number of semantic pair requests under the native Run approval. Its default is zero. An approved `reuse_from` list can name settled donor Runs on the exact same snapshot. Reuse is applied before the call ceiling, and a changed snapshot requires a fresh assessment. Recorded Runs report exact credit and bounds on possible semantic credit. Live Runs preserve isolated failures as warnings, distinguish the graph and assessment states, and show the number and cost of incremental attempts. A headline Evidence point is available where the relevant endpoints agree. Compare the canonical paired bounds when individual judgments remain unresolved.

For live generation or evaluation, review the resolved digest and limits and provision the existing research task ledger. Live submission requires an explicit digest-bound approval and applicable credentials, with generation and evaluation separately authorized. The [two-Matter generation feasibility pilot](benchmark-v5-feasibility.md) has a separate approval gate. Do not put credentials or approval records in request YAML.

## Standalone operating details

- **Machine lifecycle.** `submit_case` durably records a case identity for its caller. A local service can dispatch that identity on its bounded executor using `dispatch_case`, or use the existing detached CLI worker. `case_status`, `case_result` and `cancel_case` use the durable identity. The future returned by `dispatch_case` is a process-local convenience. After a restart, reconcile by ID and dispatch the same case again. Per-case locking and the attempt ledger prevent duplicate execution and admissions.
- **Portfolio independence.** The exact-duplicate gate fingerprints the sorted frozen Source titles and bodies, independently of Source IDs and order. Renaming a participant or rewording documents changes that fingerprint. The Matter Designer receives a pinned inventory of visible prior settings and contributions, and retains its explanation of how the documentary mechanism differs. This is a lightweight planning judgment based on summaries. Semantic independence and coverage remain unverified by this check.
- **Provider commitments.** Preflight resolves model, serving provider, model family and conservative rate ceilings from the repository's versioned OpenRouter text policy. The plan commits the resolved envelope. Dispatch sends the price caps and disables provider fallback. A response with uncommitted route metadata or usage above the envelope is retained as a failed observation, with reported usage where available. Confirm route availability and actual serving labels during the separately authorized pilot. [Routing and price caps](https://openrouter.ai/docs/guides/routing/provider-selection) · [Serving identities](https://learn.openrouter.ai/courses/first-request/read-the-response)
- **Author and reviewer output contracts.** Case protocol v3 uses pinned native JSON Schema for those two stages, plus full local validation. Receipts retain normalized and native completion reasons and reasoning-token counts where supplied. Preflight resolves default output limits of 2,048 author tokens and 8,192 reviewer tokens unless the request specifies an override. One separately reserved retry per slot can be authorized with `limits.output_retries: 1` for definitive structural or connection failures. [Failure investigation and follow-up protocol](benchmark-v5-output-reliability.md)
- **Reviewer canonicalisation.** Case protocol v4 commits the V5-only reviewer contract. It gives compatible repeats one vote and retains their observations, rationales and complete Evidence routes. Conflicting assertions and Source IDs used as entities invalidate the seat. [Contract, counterfactual replay, and frozen-input follow-up](benchmark-v5-reviewer-canonicalisation.md)
- **Autonomous remediation.** Case protocol v5 can preauthorize one conditional corrective provider attempt per selected slot. Validation diagnostics and both attempts are replayable. [Remediation policy and frozen-input pilot](benchmark-v5-autonomous-remediation.md)
- **Tool-using execution.** Case protocol v6 can commit a bounded draft and tool loop. Rejected actions become feedback for the same role, and each mutation is independently validated. [Execution policy and full feasibility experiment](benchmark-v5-tool-execution.md)
- **Deterministic task completion.** Case protocol v7 completes a corrected artifact when all validators pass and constructs quotation patches from frozen Source selections. [Policy and retained-pilot findings](benchmark-v5-tool-completion-and-quotations.md)
- **Designer coverage.** Case protocol v8 gives the Designer the canonical relationship ontology, private-client domain, commissioning objective and criteria. Its private design reflection precedes Source authoring. [Policy and two-Matter feasibility protocol](benchmark-v5-designer-coverage.md)
- **Objective-driven coordination.** Case protocol v9 can assess independent utility and authorize bounded same-Matter construction revisions under the ordinary standalone lifecycle. Native Evidence resource tiers are available on the committed Gemini route. [Coordination policy and development feasibility proposal](benchmark-v5-objective-case.md)
- **Construction reflection and verified repair.** The same standalone preflight, submit and continue operations accept `coordination.reflection` and a bounded native construction profile. Set `limits.native_construction` and commit the registered frontier Designer route. The optional `limits.construction_handoff: pcg-v5-construction-handoff-v1` enables field-specific repair feedback, the more capable direct repair author, and a separate projection of single-Source status from independently approved alternatives. A claimed single-Source proof without an approved route requires clarification. A Multi-Source target still requires the independent completeness assessment. The [native construction record](benchmark-v5-native-construction.md) documents the live development history and its separate, retained-only diagnostic commands.
- **Comparison control.** Precommit each changed field with its exact before and after values, such as `settings.temperature` from `null` to `0.2`. Comparison verifies those values against the frozen incumbent Run and candidate plan. A design version change can count as one intervention when the registered stages still match.
- **Semantic Evidence reliability.** V5 uses the [shared pair evaluator](semantic-evidence-pair-v2.md) with its own frozen population and weight. The [integration record](../design/benchmark-v5-semantic-evidence-integration.md) covers custody, compatibility and provider-free verification.
- **Retained-upstream evaluation.** The [implementation record](../design/benchmark-v5-retained-upstream.md) describes retained lineage, cost reporting and the comparison controls.

`evaluation-continue --max-new-graph-attempts N` pauses at a graph dispatch boundary within the original authorization. Continue using the same native Run ID. A sealed response can be republished without another dispatch. Deadline, cancellation, and terminal fault stops prevent further dispatch.

## Replay from an original checkout

Case submission retains the Git revision and dirty state in `runtime.json`. Native Runs retain both in their manifest provenance. Preserve the reviewed clean Git revision, the locked dependency environment and the private artifact root for each live commission. A dirty revision needs the exact working-tree snapshot in addition to its Git SHA. If the current contract differs, run verification from the reviewed original revision. Use source from trusted repository history and the original Python runtime and lock file.

In a checkout of that revision, with the locked environment already provisioned, use:

```sh
uv run --locked --offline --no-sync python -m private_client_graph.research.benchmark_v5 --root /path/to/private-artifacts verify CASE_ID --kind case
uv run --locked --offline --no-sync python -m private_client_graph.research.benchmark_v5 --root /path/to/private-artifacts verify SNAPSHOT_DIGEST --kind snapshot
uv run --locked --offline --no-sync python -m private_client_graph.research.benchmark_v5 --root /path/to/private-artifacts verify RUN_ID --kind evaluation
```

Verification runs without provider credentials, uses retained judgments, and checks the committed code and runtime before replay. Supply the retained owner reference where required. For early draft Case Generation receipts without `runtime.json`, recover the original revision from the experiment record, then verify the retained protocol hashes in that checkout.


## Release scope and follow-up research

The stable entry points are the standalone Case and batch lifecycle, snapshot
publication, and the native Benchmark evaluation interface. Objective
coordination is private to one commissioned Matter. It manages bounded
construction and qualification and returns its outcome to the caller. A
Research Coordinator can consume these interfaces in a separate implementation.

The existing Workbench owns its own Run supervision and approval. Standalone
Case dispatch can be concurrent within a caller's bounded executor and shared
attempt ledger. The historical recovery and continuation commands remain
available for versioned replay. Their permitted spend and retained donor
commitments are specific to their experiments.

The live development completion establishes feasibility on one retained
history. It leaves fresh-case completion rates, portfolio diversity,
generalisation on an untouched population and cost distributions for future
research. Consensus remains a reference assurance level. V5 evaluates its
currently registered fresh and retained-review designs on frozen snapshots.
Eligibility for additional retrieval configurations and cross-snapshot
judgment reuse requires separate validation. Historical replay requires
the original revision, runtime and private artifacts.
