# Research Workbench

Private Client Graph's primary research interface is the local, synthetic-only
**Research Workbench**. It uses the Shared Analysis Pipeline and existing
deterministic evaluators; it does not change the practitioner application.

## Start the workbench

From the repository root, with Docker installed:

```bash
docker compose up --build -d
```

Open **http://127.0.0.1:8080**. Anyone with a checkout can use the local
Workbench without signing in and run architecture ablations with the bundled
[synthetic Benchmark v4 workload](../docs/workflows/benchmark-v4.md#open-the-workbench-from-a-checkout).
The `research` service builds the React
frontend, waits for its PostgreSQL service, applies Alembic migrations, indexes
retained artifacts and starts the research API. Inspect startup with:

```bash
docker compose ps
docker compose logs -f research
```

Local Compose defaults to `PCG_RESEARCH_LIVE_ENABLED=1`. Provision a
[zero-allowance task](../docs/workflows/benchmark-v4.md#open-the-workbench-from-a-checkout)
once per new artifact directory to expose the Benchmark v4 Agent Design
selector. Paid runs still require a provider key and explicit per-Run approval.
Set `PCG_RESEARCH_LIVE_ENABLED=0` to disable live mode. The deterministic
fixture replay works in either mode.

Compose persists the authoritative research artifacts under
`./runs/research` on the host and the rebuildable PostgreSQL index in a named
volume. Stop without deleting either:

```bash
docker compose down
```

Do not delete `./runs/research` or its task ledgers to reset an experiment
budget. Never treat a restored archive or rebuilt database as execution authority.

## Research workflow

1. Create a **named Experiment**, optionally recording its hypothesis.
2. Configure the **next Run** in the horizontal pipeline editor. Available
   capabilities currently include no resolution or generative alias resolution;
   the execution topology is not freely editable.
3. Select benchmark inputs (all authored cases by default), saved extraction
   or fresh extraction, and the supported execution settings.
4. Review and freeze the Run plan. For paid work, explicitly authorize the
   bounded invocation before starting; freezing alone does not authorize calls.
5. Execute the Run. Its configuration, inputs, results, provenance and available
   costs remain immutable. Interrupted Runs require explicit continuation.
6. Inspect F1, per-case coverage, provider cost and individual relationships
   with exact Evidence. Edit the next-Run draft and run again within the same
   Experiment; selecting historical Runs does not overwrite the draft.

A **Run** can contain several scored observations. The backend computes pooled
observation micro-F1 from TP/FP/FN. Partial results are provisional; unscored
observations do not become zeros. Cost means estimated provider spend incurred
by that Run, not historical extraction spending. Unpriced attempts make a
cost point unavailable. Runs with differing benchmark scopes remain visible but
must not be presented as directly matched comparisons.

For the authoritative v2 API sequence, idempotency, recovery, budget handling,
legacy history and migration requirements, see
[Persistent Research Experiments and Runs](../docs/workflows/persistent-research-workspaces.md).

## Optional Langfuse tracing

For local synthetic Workbench Runs, set `LANGFUSE_PUBLIC_KEY`,
`LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` in your ignored `.env` or process
environment. Set `PCG_RESEARCH_LANGFUSE_ENABLED=1` and recreate the Compose
`research` service. This setting is independent of paid execution authority.

The worker checks each frozen input against the repository's authored
synthetic fixtures. By default, traces contain execution metadata, counters
and timings. Set `PCG_RESEARCH_LANGFUSE_DETAILS=1` to also send the rendered
model messages and the provider's sanitized response for eligible inputs.
Saved-extraction replay has no model generation. Imported or retained inputs
outside the authored fixture catalog are excluded.

Read `langfuse_trace_ids` from this Workbench endpoint.

```text
GET /api/research/v2/experiments/{experiment}/runs/{run}/observations/{observation}
```

Use an ID in the configured Langfuse project's tracing view. The same ID is retained in
`<run-directory>/langfuse/<observation-id>.json`. When resolver observations
share a fresh extraction, its trace is linked from each affected observation
and stored under the extraction attempt ID in the same directory. The frozen
input ID can be joined to an external benchmark's condition manifest.

Set `PCG_RESEARCH_LANGFUSE_ENABLED=0` and recreate the service to disable
tracing. Export is best effort. During an outage, a recorded ID may have no
corresponding Langfuse trace. The Workbench manifests, attempts, results and
task ledgers remain authoritative for reproducibility, evaluation and
provider-call accounting. See the
[Langfuse Python SDK documentation](https://langfuse.com/docs/observability/sdk/overview)
for the trace viewer and API.

## Historical alias-resolution pilot

The original [#91](https://github.com/alistairkung/private-client-graph/issues/91)
research runner and [#92](https://github.com/alistairkung/private-client-graph/issues/92)
pilot preceded the persistent Experiment/Run model. Their schema 1–3 bundles
remain available as **legacy studies**, not automatically converted into new
single-configuration Runs. Keep their original manifests, observations, checksums
and attempt ledgers intact.

The historical CLI is implemented in `private_client_graph.research`.
It can still inspect a retained bundle without making provider calls:

```bash
uv run python -m private_client_graph.research inspect runs/research/EXISTING_BUNDLE
```

The original study's planning and paid-call budget instructions are historical,
not the recommended way to start new experiments. Do not repeat the paid #92
pilot simply to populate the new UI. The obsolete standalone HTML report has
been removed; the legacy CLI now uses `summarize` to generate `summary.json`
before a portable ZIP export. For an existing, unmodified legacy bundle:

```bash
uv run python -m private_client_graph.research summarize runs/research/EXISTING_BUNDLE
uv run python -m private_client_graph.research export runs/research/EXISTING_BUNDLE runs/research/legacy-export.zip
```

The export retains the original observations and checksum verification; no live
provider calls are made. Choose an export destination that does not already exist.

## Verification

```bash
uv run pytest tests/research tests/workbench
uv run pytest
```

The tests use deterministic provider substitutes; they must not invoke live
models. For the Research Workbench's end-to-end and frontend checks, follow
[Web application guidelines](../docs/WEB_APP_GUIDELINES.md).

Research and practitioner deployments are separate: the default Compose stack
starts the research workbench, while the practitioner demonstration uses the
explicit `practitioner` profile described in the
[repository README](../README.md).
