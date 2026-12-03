# Benchmark v4 consolidated architecture evaluation

The approved private matrix binds 14 retained Runs, two per selectable Agent
Design. Every Run uses the same 34 qualified Conditions, 71 formal proof
targets and 30 Multi-Source targets, with U8 reported separately. The matrix
selects an already registered judge prompt for which the earlier supplementary
campaign has compatible sealed pair receipts.

Use the verified Benchmark v4 private custody, and run these commands from the
repository root. The first command disables networking and uses a substituted
transport. It verifies scope, request allowlists and donor seals, exercises
isolated and systemic failures and verifies the Workbench report reader. The
second command requires the exact offline certificate and the explicitly
approved frozen matrix. The third command verifies the canonical report against
the original sealed outcomes with networking disabled.

```sh
PYTHONPATH="$PWD" uv run python research/results/benchmark-v4-architecture-baseline/dispatch.py verify-offline
PYTHONPATH="$PWD" uv run python research/results/benchmark-v4-architecture-baseline/dispatch.py run-approved
PYTHONPATH="$PWD" uv run python research/results/benchmark-v4-architecture-baseline/dispatch.py replay
```

The campaign uses its own ledger under
`runs/benchmark-v4-architecture-baseline/execution-v1`. Its ceiling is 232 new
judge reservations and US$7.34976. There is one comparison per call. The
dispatcher accepts compatible archived responses or warnings before creating
new requests. It never runs extraction and cannot resume an existing campaign
or retry a spent slot. A hard stop leaves the original reservations and
receipts in custody. [DeepSeek peak rates](https://api-docs.deepseek.com/quick_start/pricing/)

Set `PCG_BENCHMARK_V4_ARCHITECTURE_BASELINE` to the absolute path of the sealed
campaign directory when starting the private Research Workbench. The
architecture baseline view uses the same canonical score bounds and
comparisons as the consolidated report. It shows Qualified Graph F1 and
publication, separate U8 diagnostics, semantic warnings, and retained graph
operation costs and judge accounting. Per-Run architecture costs include
inherited stages. The separate campaign judge cost counts each paid comparison
once, including unknown-usage slots at their full allowance.

## BM25 characterization in the leaderboard

Set `PCG_BENCHMARK_V4_BM25_CHARACTERIZATION` to the absolute, private
directory containing `projection.json` and `projection-sha256.json`.
The projection binds the verified baseline digest and the retained BM25
graph report. It supplies the two matched BM25 rows and their full-context
Hybrid controls. One table shows equal-weight arm means, sorted by
Qualified Graph F1. The arm rows retain U8 and per-Matter detail.

The sealed baseline and its original campaign accounting remain the
historical source. A completed characterization may supply narrowed
semantic bounds for affected baseline Runs, along with matching refreshed
comparisons. Graph results keep their original Run identities.
Characterization status distinguishes pending judgments, settled bounds,
and complete headline scores. It preserves the original failed Q8 verdict.
