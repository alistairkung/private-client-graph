# Dense Hybrid Reconciliation in the Research Workbench

The [agreed design](https://github.com/alistairkung/private-client-graph/pull/272) adds one retained-Discovery Agent Design for synthetic Benchmark v4. Each dense Run uses the existing canonical semantic assessment, combined graph and judge grant, and immutable task ledger. The recorded BM25 contracts and the original Q8 verdict remain authoritative for the sealed BM25 Runs.

## Prepare the local CPU runtime

In a checkout using Python 3.11, install the separately locked research dependencies without refreshing the original Workbench lock. Keep the verified model directory outside Git and mount it read-only for the Workbench process where possible.

```sh
uv sync --locked
uv pip install --require-hashes --no-deps -r research/dense-runtime-requirements.txt
uv run --no-sync python -m tools.acquire_dense_model /absolute/private/bge-model
export PCG_DENSE_MODEL_DIR=/absolute/private/bge-model
```

For the Docker Workbench, put `PCG_DENSE_RUNTIME=1` and
`PCG_DENSE_MODEL_DIR=/artifacts/dense-model` in your ignored `.env` before
building the service and downloading the encoder.

```sh
docker compose up --build -d research
docker compose exec research python -m tools.acquire_dense_model /artifacts/dense-model
```

Acquisition verifies SHA-256 at the publisher's pinned revision. Inference reads
the verified local bytes. Use `uv run --no-sync` for the optional native runtime
so a standard environment sync does not remove the overlay. The exact binding
includes the CPU profile and runtime artifacts. Historical graph and retrieval
replay uses the matching original BM25 environment when its installed
distribution records differ.

## Prepare each frozen Run

Select **Dense Hybrid Reconciliation** over the agreed retained Discovery origin in the existing Benchmark v4 Experiment. The Workbench defaults to 192 new semantic judgment attempts. Review or edit that allowance, freeze the Run, and inspect the exact plan before choosing **Authorize and Run** on the frozen Run. Complete Arm A first so Arm B can reuse compatible sealed judgments. The Workbench's combined grant independently bounds graph and semantic stages and consumes authority through the shared task ledger.

Use the approved sealed baseline directory and BM25 characterization projection to produce the provider-free review. Inspect the exact plan and request commitments, complete offline replay, reservation ceilings and historical-usage expenditure scenarios before any live authorization. The review command invokes local inference and reads existing receipts. It cannot grant authority or send an inference or judge request to a provider.

```sh
uv run --no-sync python -m private_client_graph.workbench.dense_experiment \
  --baseline /absolute/private/sealed-baseline \
  --bm25 /absolute/private/bm25-characterization \
  review /absolute/private/workbench/frozen-run
```

If novel semantic requests exceed the approved ceiling, the evaluator holds the entire payable inventory and exposes unresolved bounds. Open **Review additional judging** on the Run page to review the exact outstanding assessment and approve it against the retained graphs. Keep the original Run, assessment task ledgers, verified model assets and runtime together for exact replay.

## Characterize the paired Runs

After settlement, invoke the same module with `characterize`, passing the frozen Run directories in order A, B. The report uses the original same-arm comparators and Q8. It shows canonical metric bounds, availability transitions, context compression, receipt-based reconciliation and pipeline costs, and separate local timing observations.

Use the bound local replay environment to export the settled results to the private architecture leaderboard. The export checks the paired report against fresh canonical replay, recomputes evaluator-only proof coverage from the replayed Source spans and registered worker quotations, and seals a new projection bound to the original comparator capsules.

```sh
uv run --no-sync python -m private_client_graph.workbench.dense_closeout \
  --baseline "$BASELINE_CAPSULE" --bm25 "$BM25_CAPSULE" \
  --report "$PAIRED_REPORT" --destination "$DENSE_CAPSULE" \
  -- "$ARM_A_RUN" "$ARM_B_RUN"
```

Set `PCG_BENCHMARK_V4_ARCHITECTURE_BASELINE`, `PCG_BENCHMARK_V4_BM25_CHARACTERIZATION` and `PCG_BENCHMARK_V4_DENSE_CHARACTERIZATION` to the three owner-only capsules on the local Workbench. The leaderboard links to each retained Run in the configured Research workspace. Keep the capsules with their checksum manifests outside Git. Use the original bound BM25 environment for independent historical retrieval replay where the installed distributions differ.

Use `private_client_graph.research.retrieval_diagnostics` for evaluator-only proof and selection diagnostics. Its dense report includes relationship coverage from actual assembly admissions, selected rank depths and byte-budget occupancy. The existing receipt and replay checks preserve published Evidence authority.
