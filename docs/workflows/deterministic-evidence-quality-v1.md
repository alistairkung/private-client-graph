# Deterministic Evidence Quality v1

The report version `deterministic_evidence_quality_v1` projects graph delivery
and exact evidence diagnostics from a verified Run and its frozen reference.
The [PCG evaluation methodology](../evaluation-methodology.md) defines the
headline metrics, including semantic credit in the unified Workbench report.
The exact-only report also includes Multi-Source Proof Completion, the count
of whole multi-source proofs divided by the 30 planned targets.

The independent methodology audit
rejected the [combined Evidence-Grounded F1 proposal](https://github.com/alistairkung/private-client-graph/pull/224)
because 42 of the 113 qualified relationships had no formal route and could
never earn grounded credit under that proposal.

For a provisional exact-only report, the denominator remains the planned
roster and the report also shows observed counts. A slice with no observations
or proof targets shows the corresponding value as unavailable. A valid empty
graph counts as a delivery. A measured zero remains a valid plot value.

## Replay and export

Set `PCG_BENCHMARK_V4_CUSTODY` to the verified private custody root. For
Benchmark v4, both commands print the same report to stdout:

```sh
uv run python -m private_client_graph.research inspect RUN_DIRECTORY
uv run python -m private_client_graph.research summarize RUN_DIRECTORY
```

The `quality` object carries the metric version, benchmark and scorer
commitments, reference and observation origin, graph counts, rates, and
planned and observed denominators. `benchmark_v4` retains the U8 diagnostic
and `qualified_protocol` retains the historical proof outcome breakdown.
`inspect RUN_DIRECTORY --include-proof-members` adds per-target alternatives
and exact reference quotations to a **private** report. Keep that output in
private custody. The default summary omits those quotations.

For the frozen v3 baseline, use the inventory-verified historical adapter:

```sh
uv run python -m private_client_graph.research inspect-v3-baseline ARCHIVE_DIRECTORY ADMISSIONS.json
```

The same optional `--include-proof-members` flag applies. Retained v3 and v4
replays require no provider calls and print without writing to Run custody.

| Retained Run | Mixed Graph F1 | Qualified Graph F1 | Complete proofs | Multi-Source Proof Completion | Multi-Source Evidence Coverage |
| --- | ---: | ---: | ---: | ---: | ---: |
| Benchmark v3 first live baseline | — | 85.05% | 18/71 (25.35%) | 0/30 | 4.33% |
| Benchmark v4 Extractor v1 | 92.50% | 92.11% | 11/71 (15.49%) | 0/30 | 4.33% |
| Benchmark v4 Extractor v1 + Generative Resolver | 91.74% | 91.30% | 11/71 (15.49%) | 0/30 | 4.33% |

Both v4 Runs have five Multi-Source targets with nonzero coverage, one at
one-half and four at one-fifth. The two Runs have identical coverage on each
of the 30 targets. These diagnostic figures are derived from retained
attachments and frozen alternatives.
