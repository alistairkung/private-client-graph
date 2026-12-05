# FTEC5660 quantitative asset pack

[Contact sheet](contact-sheet.png) · [Proposed captions and shortlist](CAPTIONS.md) · [Provenance, coverage and gaps](COVERAGE.md) · [Canonical chart inputs](data/quantitative.json)

The individual assets use editable SVG text in DejaVu Sans. Each figure has a PNG preview. Each rendered table also has an editable Markdown version with matching values. Axes, legends and table column headings travel with the assets. Overall titles and captions live in the companion document.

## Asset index

| Research question | Figures and tables |
| --- | --- |
| Architecture-wide quality, cost and timing | [Paired quality bars](architecture/quality_grouped.svg), [wide quality variant](architecture/quality_wide.svg), [Graph F1 vs cost](architecture/graph_f1_vs_cost.svg), [Evidence-Adjusted F1 vs cost](architecture/evidence_adjusted_f1_vs_cost.svg), [Graph F1 vs duration](architecture/graph_f1_vs_latency.svg), [Evidence-Adjusted F1 vs duration](architecture/evidence_adjusted_f1_vs_latency.svg), [compact results table](architecture/results.md), [complete individual-arm results](data/architecture_arms.csv) |
| Parallelization and Multi-Agent Collaboration | [Decomposition and Reconciliation](collaboration/decomposition.svg) |
| Reflection | [Paired deltas](reflection/paired_deltas.svg), [matched results table](reflection/matched_results.md), [individual pairs](data/reflection_pairs.csv) |
| Knowledge Retrieval | [Comparative table](retrieval/comparison.md), [whole-provider savings](retrieval/whole_provider_savings.md), [quality deltas](retrieval/quality_deltas.svg), [reconciliation savings](retrieval/reconciliation_savings.svg), [local and pipeline duration](retrieval/local_and_pipeline_clock.svg), [individual pairs](data/retrieval_pairs.csv) |
| Live U8 application integration | [Paired table](live-u8/paired_comparison.md), [citations and elapsed time](live-u8/citation_and_elapsed.svg), [stage breakdown](live-u8/stage_breakdown.svg) |
| Goal-Driven Autonomous Benchmark Authoring | [Owner objective attempts](authoring/objective_trials.md), [cohort dispositions](authoring/cohort_outcomes.md), [qualification counts](authoring/qualification_counts.svg), [Case records](data/authoring_attempts.csv) |
| Recursive Self-Improvement | [Fixed development trajectory](rsi/fixed_roster_trajectory.svg), [hypotheses and findings](rsi/hypotheses_and_findings.md), [operational checkpoints](rsi/decision_checkpoints.md), [sealed trajectory projection](data/rsi_trajectory.csv) |

## Reproduce

Run from the repository root. The data projection starts from the verified M1/M2 JSON and reads only the additional local artifacts needed for the focused comparisons. Use `--runs`, `--m1` and `--output` to relocate inputs and output. The rendering step uses the projected JSON alone.

```sh
uv run --locked python research/poster/quantitative_data.py
uv run --locked --with matplotlib==3.10.8 python research/poster/render_quantitative.py
uv run --locked --with matplotlib==3.10.8 pytest research/poster/test_poster.py research/poster/test_quantitative.py
```

The [poster workspace](../README.md#canonical-extracts) retains the M1/M2 datasets and first-pass figures. M1/M2 extraction can be rerun separately with the private Benchmark v4 input custody.

## Benchmark v4 targeted replication

The separate series adds full-roster observations for Hybrid Reconciliation, BM25 Hybrid and Hybrid + Evidence Completeness. The 54-call semantic assessment left three judgments unresolved. The charts preserve their score bounds and the results table identifies each series. Pruning failed its canary and remains outside the full-roster replication. The historical timing recovery is scoped to its matching outcomes. Reflector + Recovery retains exact-only Evidence. [Replication closeout](../../protocols/benchmark-v4-targeted-replication-execution.md) · [Aggregate data](data/v4-replication.json) · [Architecture results](architecture/results.md)

Recreate the aggregate overlay from the private sealed graph and semantic summaries with `uv run python research/poster/replication_data.py runs/benchmark-v4-targeted-replication-2026-12-05`. The figure renderer reads the committed aggregate overlay and makes no provider calls.

The main poster selects one paired observation per design from the same sources. Rebuild its [selected-observation dataset](data/v4-selected-observations.json) with `uv run python research/poster/selected_observations.py`. The supplementary charts and table retain both series.
