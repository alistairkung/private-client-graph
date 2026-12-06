# PCG Benchmark v4

Benchmark v4 is the operational evaluation suite for PCG’s evidence-grounded
graph construction workflow. It has 20 synthetic Matters and 35 evaluation
inputs. The benchmark starts after a practitioner has approved the Sources.
Matter intake receives functional, integration and safety tests separately.

## Reference methodology

| Scope | Inputs | Reference |
| --- | ---: | --- |
| Originally qualified | 19 Matters, 34 Environment Conditions | Frozen Benchmark v3 admissions and documentary keys |
| Consensus adjudication | U revision 8, one input, 65 Sources | Ten blind AI reviews and separate Source-body evidence adjudication |
| Benchmark v4 | 20 Matters, 35 evaluation inputs | Mixed references |

The project adopted v4 to measure graph delivery across a practical range of
workloads using one pipeline. The 65-Source Matter gives upcoming full-context
and retrieval runs a larger workload while reusing the originally qualified
cohort. Its original qualification attempt ended with an unresolved
title-dependent proof issue. The later consensus reference has a different
basis and carries less assurance than the original qualification, which used
documentary keys, independent qualification and precommitted proof alternatives
and controls.

Ten independently elicited blind AI reviews voted on graph propositions. The
frozen aggregation admitted propositions with at least six affirmative votes.
Six relationships received all ten votes and passed a separate Source-body
evidence review. Four other propositions received zero affirmative votes.
Agreement measures consistency within this panel and can reflect shared model
biases. The four zero-vote propositions record the panel's dispositions and
supply no true-negative denominator. The frozen Source release, reference
projection and freeze record are tied to precise SHA-256 commitments. The
custodian can replay the aggregation from the retained reviewer outputs. The
original release and freeze records still carry their original v3 eligibility
flags. The v4 manifest supplies the product admission.

This is one large Matter. Its individual F1 describes performance against its
consensus reference. Its single observation cannot estimate performance across
large Matters or isolate a causal effect of Source count, case complexity or
retrieval.

## Scoring

The [evaluation methodology](../evaluation-methodology.md) defines the five
headline metrics, matching contracts, failure denominators, and comparison rules.

Each Run uses the same ordered roster, common relationship ontology,
canonicalisation and semantic-edge scorer. Graph delivery reports use the
following pooled counts across planned inputs.

- Precision is TP / (TP + FP). Recall is TP / (TP + FN).
- Micro-F1 is 2 × TP / (2 × TP + FP + FN). A zero denominator yields zero.
- An unavailable graph contributes its expected edge count to FN, and zero TP
  and FP. Construction successes, failures, uncertain outcomes and inputs
  awaiting extraction remain visible. A valid empty graph counts as
  constructed. It is exact only when its reference is also empty.
- The combined score uses mixed references. The same counts and denominators
  are available for the qualified cohort, U8 and each Matter. Partial Runs are
  provisional. Unstarted Runs have no measured graph score.

Evaluation Protocol v1 continues to score Sufficient Evidence Alternatives,
including Multi-Source proofs, on the 34 original Environment Conditions. The
U8 diagnostic counts exact overlaps with frozen adjudicated citations for the
same relationship, Source ID and quotation. It is assessed when the graph is
constructed. Accepted citations support the reference and are a limited set
against which overlap can be reproduced. Other correct citations may exist.
U8 supplies no formal proof-sufficiency denominator. The Workbench and CLI
report [Deterministic Evidence Quality v1](deterministic-evidence-quality-v1.md),
including Graph F1 on both scopes, Proof Completion and Multi-Source Evidence
Coverage of exact Source–quotation pairs.

## Historical transition

The versioned [Benchmark v4 manifest](../../private_client_graph/research/benchmark-v4.json)
refers to the original v3 admissions register and the separate frozen U8
release. Historical Sources, keys, proof alternatives, Evaluation Protocol v1
and baseline artifacts are reused from custody.

Benchmark v3 remains independently accessible through the
[historical import and replay workflow](benchmark-v3-workbench.md).
The frozen DeepSeek baseline retains TP 91, FP 10 and FN 22, graph micro-F1
0.850467, 20/34 exact graphs, 18/71 complete proofs and 0/30 complete
Multi-Source proofs. Those figures describe the original 34 Conditions. A new
full-context v4 Run will supply the first measured 35-input baseline.

## Open the Workbench from a checkout

Start the Research Workbench from the repository root.

```sh
docker compose up --build -d research
```

Open [the local Research Workbench](http://127.0.0.1:8080). **Benchmark v4**
lists all 35 frozen inputs. The checkout includes the ordered synthetic Sources,
qualified graph and Evidence references, and frozen U8 consensus reference.
The loader verifies these against the existing public admissions register and
Benchmark v4 manifest. The published v4 references support reproducible
experiments.

Local Compose enables live mode by default. To select Agent Designs,
provision a zero-allowance task once per new artifact directory.

```sh
docker compose exec research python -m private_client_graph.workbench.approval \
  /artifacts --label "Benchmark v4 ablations"
```

To run a paid experiment, add `DEEPSEEK_API_KEY` to your ignored `.env` file,
recreate the service, and explicitly approve the Run. To disable live mode,
set `PCG_RESEARCH_LIVE_ENABLED=0` and recreate the service.

Create an **Experiment**. For a shared-upstream ablation, start with **Parallel
Discovery**, then use that completed Run as the origin for separate **Reasoned
Reconciliation**, **Hybrid Reconciliation**, or **Parallel Discovery + Reflector**
Runs in the same Experiment. Compare the resulting Runs in Workbench. Dense and
Lexical–Dense Reconciliation also need the [pinned local encoder](dense-benchmark-v4.md#prepare-the-local-cpu-runtime).
Use the normal per-Run [review and authorization](#run-and-approve-benchmark-v4)
for every live Run.

## Use historical custody

For replay with the custodian's original archives, use the original Benchmark v3
custody root and a dedicated local Workbench artifact root and PostgreSQL
database. Create the artifact directory with owner-only permissions and set
these values in the environment used to start the Workbench.

| Setting | Purpose |
| --- | --- |
| `PCG_RESEARCH_ARTIFACTS` | Existing absolute owner-only artifact directory outside Git |
| `DATABASE_URL` | Local dedicated Research Workbench database |
| `PCG_BENCHMARK_V4_CUSTODY` | Absolute owner-only v3 custody root containing the frozen admissions, U8 Source release and U8 consensus freeze |
| `PCG_BENCHMARK_V4_PRICING_FILE` | Optional local USD agent rates conforming to `Pricing`. New Runs freeze these rates and use at least the published peak rates in the budget estimate. Historical Runs can still use the file as a uniform reference rate. |

Run the historical import steps against the same private artifact root to
keep the v3 Run visible alongside v4. Set `umask 077` for artifact writes.
Build the Research frontend, apply the existing migrations, then start
`private_client_graph.workbench.api:app` on `127.0.0.1` with
`--no-proxy-headers --no-access-log` for inspection. Open the Workbench directly
on loopback without signing in. **Benchmark v4** opens by default when custody
is configured. Select a Matter and, where applicable, an Environment Condition.
Inspect the frozen reference graph and Sources before running an experiment.

## Select an Agent Design

Choose **PCG Benchmark v4** as the input origin, then choose an **Agent Design**.
The Workbench shows the design's description, its reviewed execution plan and
the design responsible for each retained Run. See [Agent Designs](agent-designs.md)
for the catalog and [Extractor v2](extractor-v2.md) for its evaluation plan.

## Run and approve Benchmark v4

Use the execution Workbench with live mode, your provider key, and a provisioned
task ledger. Compose starts the execution app and applies migrations. When
running outside Docker, follow the [execution workflow](persistent-research-workspaces.md)
and start `private_client_graph.workbench.execution_api:app` on loopback with
the options above. Retain the artifact directory together with its task ledger.

1. Create or select an Experiment. Choose **PCG Benchmark v4** and an
   **Agent Design**. Canonical semantic evaluation is the default. Select
   **Exact-only diagnostic** explicitly for a graph run with zero judge calls.
2. **Review run** shows separate graph and semantic attempt and dollar ceilings.
   The default judge allowance is 192 attempts and can be lowered in the draft.
   Both ceilings use published peak rates and combined context and output limits.
   The local judge request envelope governs request admission. Inherited
   Discovery and reused judgments incur no new spend under this approval.
3. **Authorize and Run** approves both stages together. Workbench verifies the
   terminal graph roster, evaluates exact Evidence, reuses compatible sealed
   judgments and derives the complete novel pair inventory before reservations.
   Each novel request is verified against the frozen inputs and uses one
   reservation. Access failures and uncertain reservations retain their receipts
   and accounting. A short allowance holds the entire novel inventory and shows
   the required authority. Graphs and unresolved bounds remain inspectable.
4. **Compare with verified Run** shows the results of canonical assessment,
   including conservative ranges and evaluation status. Exact-only diagnostics
   have a visible label. Qualified metrics cover the same 34 Conditions and
   U8 remains a separate graph and citation diagnostic.

The CLI uses the same planner, approval and worker. Freeze the Experiment's
Benchmark draft with `python -m private_client_graph.research plan-benchmark ROOT EXPERIMENT --request-id REQUEST --expected-revision REVISION`.
Use `--agent-design DESIGN` to select a design from the CLI, with
`--retained-run-id RUN_ID` for a retained origin. Use `--exact-only` for the
diagnostic. Review the printed proposal and use its
exact digest with `python -m private_client_graph.research authorize-benchmark BUNDLE --approve-plan-sha256 DIGEST --invocation INVOCATION --task-used USED --task-cap CURRENT_CAP`.
The last two values come from the task accounting before approval. The frozen
proposal carries both new stage ceilings.

Set `PCG_BENCHMARK_V4_JUDGMENT_ROOTS` to an OS path-separated list of verified,
owner-only archive roots when a comparison needs judgments from another
campaign. Each new plan commits these roots, the evaluator versions, and its
judge prompt and settings. The default prompt matches the sealed architecture
leaderboard. A comparison against another compatible control can explicitly
select its registered commitment using `judge_prompt_sha256` in the draft or
`--judge-prompt-sha256` on the CLI. The exact request commitment governs
whether any specific pair can be reused.

For an inventory hold, an operator can freeze a semantic-only overflow
assessment using the existing Semantic Evidence CLI. Initialize its separate
task once with `semantic_evidence initialize-task ROOT`. Use
`semantic_evidence plan ROOT RUN_ID --overflow --peak-rates INPUT OUTPUT --usd-ceiling MAXIMUM --task-call-ceiling CAP`.
Use the printed plan digest with the normal explicit Semantic Evidence
`run` approval command. This scope is bound to the existing graphs and the
same held pair inventory. The canonical reader picks up the sealed supplemental
assessment. Review any integrity or uncertain-reservation hold before resuming.

The Resolver receives the same ordered Sources and the existing candidate
projection. Its endpoint edits are applied to the retained attributed
candidates before construction. References and adjudication stay scorer-side.
Both Runs use the same v4 scorer and private roster. Freeze A and B on this
revision to share the same scorer commitment.

Use `uv run python -m private_client_graph.research.semantic_evidence report ARTIFACT_ROOT --run-id RUN_ID`
to read the canonical evaluation. The `private_client_graph.research summarize`
command exports graph delivery, deterministic evidence diagnostics and usage.
Keep the parent Run, child Run and original task ledger in private custody so
the candidate lineage and receipts remain verifiable.

To verify the exact references and historical numbers offline, set
`PCG_V3_PRIVATE_BASELINE_CUSTODY` to the existing custody root, and set
`PCG_V4_RETAINED_EXTRACTOR` and `PCG_V4_RETAINED_RESOLVER` to the completed
paired Run directories. Run
`uv run pytest tests/research/test_benchmark_v4.py tests/research/test_v3_evaluation_protocol.py`.
CI uses synthetic fixtures and substituted provider responses.

## Inspect Graph F1 and cost

In the Experiment's **Run history & performance**, choose **Qualified** and
**Vs Cost**. Select or focus a point to read its Graph F1 and cost. Full pipeline
estimates use frozen rates and verified usage, including inherited execution and
semantic calls charged within the Run. The plots position only complete cost
estimates. **Incomplete cost estimates** shows the known subtotal,
the unpriced attempt count, and the count with missing or invalid usage.
A uniform input rate can price an attempt with an unknown cache split.
It identifies frozen or reference rates. Where an original verifier lacks a
full pipeline subtotal, a configured sealed comparison can supply a separately
labelled graph-stage estimate. A conservative upper bound is shown
when every unpriced attempt has a verified billing ceiling on that basis.
The bound includes the subtotal and is neither an observed cost nor a chart
coordinate. Historical study cost bounds remain in the canonical leaderboard.
Semantic findings and unresolved score bounds remain visible in the evaluation
and comparison views.

CI runs the same Workbench lifecycle with a substituted provider and uploads
`benchmark-v4-score-cost`. For a Benchmark run from the CLI, generate the same
metrics-only result after execution with
`uv run python -m private_client_graph.research benchmark-cost-result BUNDLE`.
Add `--substituted-provider` when the usage comes from a test substitute.

To inspect an exported result in Workbench, place it in `ci-benchmark-cost/`
under the private Research artifact root as `<run_id>.json`. Use mode `0700`
for the directory and `0600` for each file. Open **Architecture baseline** and
find **CI Benchmark results** below the canonical leaderboard. The export
contains aggregate scores, usage and missing-cost counts, and Run and scorer
commitments. Keep the original Run artifacts in private custody for
verification or replay.

## PCG Evaluation

The five headline metrics combine relationship correctness and approved evidence
recovery under the [Ground-Truth-Aligned Evidence Evaluation](semantic-evidence-diagnostic-v1.md).
Older exact-only Runs and unfinished evaluations retain a visible status.
Evidence-score comparisons require two completed compatible evaluations.

## Later retrieval experiment

Freeze a 35-input full-context Run and a matched retrieval Run from the same
manifest. Keep the model, extraction contract and settings fixed and record
the context strategy, ordered Source selection and receipts for each request.
Reuse the same pipeline, graph scorer and evidence contracts. Register the
retrieval configuration and authorize the call allowance before execution.
Compare pooled counts, construction outcomes, both reference slices, formal
proofs, U8 citation overlap and observed provider usage. Keep the v3 baseline
as historical context and establish the v4 baseline from newly measured
results.

For the CPU dense baseline, see [Dense Hybrid Reconciliation in the Research Workbench](dense-benchmark-v4.md).
