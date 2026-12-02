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

`submit` returns a durable execution ID by default. Use `status`, `result`, `continue`, `cancel` and `verify` with that ID. Supply `--recorded responses.json` to submission and continuation for a provider-free transport fixture. This file maps each generation stage to a typed provider response. Waiting is optional. The root must be owner-only for all operations that retain case material.

## Snapshot and evaluation

Use `snapshots` to discover visible commitments and `pin-portfolio` to capture available admissions and `publish selection.yml` to commit an explicit selection by case IDs or a pinned portfolio and eligibility criteria. No candidate execution is used to select membership.

Use `designs` to discover registered IDs, versions, supported settings, and v5 eligibility. Then use `evaluation-preflight` and `evaluation-submit` with a YAML evaluation request containing the exact snapshot commitment and configuration. Use `evaluation-continue --recorded` for fixture evaluation. `verify --kind evaluation` reconstructs the native scores without a provider. `comparison-plan` commits a treatment before candidate submission and `compare` reads two retained Runs. The current v5 binding covers registered fresh-input designs. For v4, submit a request with `benchmark: v4` and its native `configuration`, including the exact frozen v4 commitment. Continue the resulting v4 Run with native Workbench authority. For v5, the current binding supports fresh-input registered designs. Designs requiring retained extractor or discovery origins continue to use their existing v4 Workbench path.

For live generation or evaluation, review the resolved digest and limits and provision the existing research task ledger. Live submission requires an explicit digest-bound approval and applicable credentials, with generation and evaluation separately authorized. The design's proposed pilot has a separate approval gate. Do not put credentials or approval records in request YAML.
