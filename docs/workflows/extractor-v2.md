# Extractor v2

See the [Evidence-Focused Extraction architecture](../agent_architectures/evidence-focused-extraction.md)
for the prompt, contracts and pipeline. This workflow records the experimental
protocol and historical observations.

Extractor v2 tests whether stronger evidence-completeness instructions recover
more of the documentary proof for each relationship while preserving Graph F1.
Benchmark v4 uses the same 35 full-context inputs and the same DeepSeek Flash
settings in both extractor configurations. The primary comparison uses fresh
extraction and the Extractor-only pipeline.

## Diagnosis

The existing schema permits one Source ID and one verbatim quotation per
candidate row. Multiple rows can describe the same relationship. Construction
validates each quotation against its attributed Source, infers consistent
endpoint types, and pools distinct Source–quotation pairs on a single
relationship. Identical pairs deduplicate. Identical text from distinct Sources
remains distinct. There is no construction defect preventing this intervention.

Provider-free inspection of the two retained v1 Runs reproduced the reported
27 of 35 differing candidate payloads:

- In A0, both raw responses supplied one trustee candidate from one of the two
  Sources needed for the approved proof. The missing Source was absent from
  that edge's raw candidates. C0 similarly had one Source on the beneficiary
  candidate where the proof required three.
- In B1, the later Run omitted a required parent relationship. The earlier
  Run returned a self-relationship, which prevented graph construction.
  Historical B0 and later AZ000 had conflicting entity types. Later C1
  failed verbatim quotation validation.
- In X000, a recovered parent edge had an attached quotation from the
  right Source without an exact proof match. The existing semantic
  assessment is the appropriate way to test equivalence for such quotations.

## Specification

The v2 prompt asks the model to first establish supported operative
relationships and then scan the entire supplied Source set for materially
necessary corroboration. Each distinct, useful verbatim quotation is returned
on its own existing candidate row with its exact Source ID. The rows repeat
the same supported relationship type, direction and entity identities.
Complementary quotations can establish identity, direction, effective timing,
documentary authority or satisfaction of relevant conditions. A trustee
appointment and a separate record showing it has taken effect are one example.
Superseded, proposed, historical and unsatisfied conditional assertions do not
become current relationships merely because a document mentions them.

The extractor receives the ordered Sources and the existing response schema.
The approved proofs, frozen references and semantic assessor stay on the
evaluation side. The change is confined to the Source-aware Benchmark v4
prompt configuration and its selection and provenance. Candidate contracts,
graph construction, validation, model settings and scoring are shared.

A frozen Run commits to its extractor version, exact prompt text and SHA-256.
The legacy sourced prompt corresponds to v1. An extraction snapshot is bound
to the originating Run manifest and verified attempt, and a resolver Run
requires that origin's extractor version and model settings. A fresh v2 Run
starts with its own attempts and snapshots.

## Workbench operation

Use the [local Benchmark v4 Workbench](benchmark-v4.md#open-the-private-workbench)
and its [existing authorization workflow](persistent-research-workspaces.md).
In **New run** or an existing Experiment's **Next run** draft, select
**PCG Benchmark v4** as the input origin. Choose **Extractor v1** or
**Extractor v2** under **Agent Design**. The review shows the design,
35 frozen inputs, 35 extraction attempts and zero resolver attempts.
Set the cumulative task cap for the approved stage in the draft's
**Run settings and invocation limits**. Freeze each Run separately. Review
its exact plan digest before authorizing and starting the invocation.

The Run heading shows the Agent Design. The *Accounting and verified
provenance* section shows the exact prompt and its SHA-256. Historical Run
previews default to v1 and their stored prompt commitment is checked during
replay. The manifest retains the exact scoring and verification code digest.
The Workbench and semantic assessor recognize the reviewed historical and
current digests as one scoring identity for comparisons. The CLI can verify
and report this configuration offline with
`uv run python -m private_client_graph.research summarize RUN_DIRECTORY`.
Keep the two version selections in one Experiment for comparison, each as a
separate fresh Run with its own manifest and receipts.

## Evaluation design

Use the graph and evidence scopes in the
[PCG evaluation methodology](../evaluation-methodology.md). Keep the frozen
ordered roster, benchmark and qualified reference digests, evaluation protocol,
scoring rules, and Source contents fixed. Batch the two fresh v2 Runs in a short window. If the
matched controls are approved together, alternate v1/v2 order by block. Use
`deepseek-flash`, provider-default temperature, thinking disabled, 90-second
timeout, no retries, the existing structured-output schema, and one attempt
per planned input. Preserve unavailable outcomes in their original slots.

The two historical observations were replayed from their original receipts.
Both returned `deepseek-flash` with the same reported provider fingerprint.

| Run | Combined Graph F1 (TP/FP/FN) | Qualified Graph F1 (TP/FP/FN) | Exact-only Evidence-Adjusted F1 | Evidence Support | Complete / incomplete recovered proofs | Multi-Source Evidence Coverage | Construction failures | Raw candidates |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ee1defcdc6f85a3ba12efcfc78b70da2` | 92.50% (111/10/8) | 92.11% (105/10/8) | 79.79% | 16/71 | 11 / 56 | 4.33% | 3 | 136 |
| `c2a0440b496c5f3186b87f6ae1275ea8` | 83.12% (96/16/23) | 82.19% (90/16/23) | 72.61% | 15/71 | 14 / 46 | 1.67% | 2 | 139 |

The incomplete recovered proof count is `U`. The historical Runs have 4 and 11
unrecovered formal targets respectively. Report all three proof outcomes in each
new Run so a decrease in `U` can be interpreted alongside graph recall.
Report the five measures by Run and as descriptive ranges by configuration.
Track condition-level changes, TP/FP/FN, graph construction failures by cause,
raw candidate counts per input, and distinct Source–quotation attachments per
constructed relationship. Count candidates from the verified parse receipts and
attachments from canonical relationship evidence IDs with their Source
attribution. Record zero-row responses separately from unavailable responses.
Retain uncached, cached and output tokens, provider and pipeline time, and
estimated cost. Use the same reference pricing for comparisons when historical
frozen accounting was unpriced.

Look for repeated gains in Proof Completion and Multi-Source Evidence Coverage,
with Evidence Support and Evidence-Adjusted F1 as further checks. For the
optional matched stage, predeclare a proposed material-loss threshold of
2 absolute percentage points in mean qualified Graph F1, and inspect the
combined score and individual TP, FP, FN and construction changes. With two
historical v1 observations and two new v2 observations, findings remain
descriptive. A small set of matched Runs also cannot establish statistical
significance or isolate provider drift. Record the returned model and available
fingerprints and disclose any changes.

## Historical proposed authorization

These ceilings describe the original experiment proposal. Current unified Run
approval includes the evidence stage and uses the
[Workbench's frozen execution limits](benchmark-v4.md#run-and-approve-benchmark-v4).

| Stage | Fresh Runs or assessments | Maximum attempts | Input / output token ceilings | Proposed USD ceiling |
| --- | --- | ---: | ---: | ---: |
| Primary extraction | 2 v2 Runs | 70 | 70M / 26.88M | $54 |
| Optional matched controls | 2 additional v1 Runs | 70 additional | 70M / 26.88M additional | $54 additional |
| Separate semantic assessment | Up to 4 Runs, including the 2 retained v1 references and 2 new v2 Runs | 284 | 3.408M / 1.136M | $9 |
| Optional semantic assessment of matched controls | Up to 2 additional v1 Runs | 142 additional | 1.704M / 0.568M additional | $4.50 additional |

Extraction ceilings use the provider's published 1M context and 384k maximum
output per request, charged at peak uncached Flash rates of $0.30 input and
$1.20 output per million tokens. The Workbench enforces the attempt cap.
The USD figures are conservative planning ceilings under those provider
limits and rates. The historical Runs each used 98,297 input tokens (91,648
cached) and about 11,000 output tokens, far below the planning ceilings.
Reconfirm published model limits and pricing at approval. Freeze the verified
pricing file with the Run. [DeepSeek models and peak pricing](https://api-docs.deepseek.com/quick_start/pricing/)

Report exact-only results immediately after offline verification of the sealed
Runs. For the optional stage, use the existing
[ground-truth-aligned assessment](semantic-evidence-diagnostic-v1.md). It gives
automatic exact credit and can add credit for accepted Source-aligned
equivalents. Freeze one plan per Run only after extraction. Review all actual
dispatchable counts and digests for a separate approval. The historical Runs
currently have 54 and 48 dispatchable targets, respectively. Each Run has at
most 71 attempts under the existing judge contract. Use `deepseek-v4-pro`,
temperature 0, thinking disabled, 90-second timeout, no retries, and the
12,000-input/4,000-output token envelope per attempt. At $1.32 input and $3.96
output per million tokens, a full plan's upper estimate is $2.24928. Cap each
plan at $2.25 and use the semantic task ledger's cumulative attempt ceiling.
Compare exact-only with exact-only and completed semantic-augmented results
with results from the same completed, failure-free judge contract.

Retain each Run's manifest and checksum, ordered Source and reference
commitments, full prompt and hash, Git and dependency snapshots, frozen
pricing, execution binding, authorization reference, task reservations,
responses and usage receipts, candidate snapshots, canonical graphs, and
per-Run reports in private custody. Retain semantic plan and request digests,
receipts, and coverage state with the reports. Keep the extraction and
semantic ledgers with their original artifacts.

Both paid stages require explicit owner approval before dispatch.
