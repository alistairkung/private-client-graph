# Ground-Truth-Aligned Evidence Evaluation

The [PCG evaluation methodology](../evaluation-methodology.md) defines
the five metrics, the matcher and its limits, and the rules for Run
publication and comparison. This workflow covers the retained report commands
and historical standalone assessments.

## Run approval and retained reports

New [Benchmark v4 Workbench Runs](benchmark-v4.md) freeze the evidence
scorer, prompt, benchmark and model commitments alongside the Agent Design.
The Run approval includes the judge's share of the call and token budget.
Once the final graphs are retained, the worker builds the eligible comparison
packets and automatically reuses validated judgments with identical request,
Source attribution and benchmark commitments. Exact matching runs first.
Judge receipts and reservations use the Run's approved ledger. Continuation
uses the original approval and skips every already reserved item.

The CLI `report` and `compare` commands read retained Workbench evaluations
without provider access. The separate CLI `plan` and `run` commands apply only
to older retained Runs with no integrated evidence stage.

Use the existing private Workbench artifact root and set
`PCG_BENCHMARK_V4_CUSTODY` to the verified frozen workload. This stage reads
completed Runs and runs no extraction or resolution. It freezes the expected
proof routes, original Source attribution, bounded context, exact packets,
model, prompt, and request digests. Prepare a fresh plan for this matching contract. A plan from an
earlier contract can be retained outside the active assessment path.
Exact-only baselines are computed from the original Run.

```sh
uv run python -m private_client_graph.research.semantic_evidence initialize-task ARTIFACT_ROOT
uv run python -m private_client_graph.research.semantic_evidence plan \
  ARTIFACT_ROOT RUN_ID --peak-rates INPUT OUTPUT \
  --usd-ceiling APPROVAL_CEILING --task-call-ceiling APPROVAL_ATTEMPTS
uv run python -m private_client_graph.research.semantic_evidence report ARTIFACT_ROOT --run-id RUN_ID
uv run python -m private_client_graph.research.semantic_evidence compare ARTIFACT_ROOT LEFT_RUN_ID RIGHT_RUN_ID
```

The plan prints its digest, maximum attempts and conservative peak estimate.
Verify the [DeepSeek peak rates](https://api-docs.deepseek.com/quick_start/pricing/)
before approving the exact plan. The shared ledger starts with zero authority.
Execute only with explicit approval and the verified rates.

```sh
uv run python -m private_client_graph.research.semantic_evidence run ASSESSMENT_DIRECTORY \
  --approve-plan-sha256 APPROVED_DIGEST --approval-reference OWNER_APPROVAL \
  --verified-peak-rates INPUT OUTPUT
```

The shared task ceiling, per-plan USD ceiling, no-retry policy, sealed
receipts and provider token accounting apply. Explicit `--reuse-from RUN_ID`
can reuse valid decisions with the same target, request digest and original
Source attribution under the same frozen benchmark and judge contract.
Reporting and comparison use retained data without calling the provider.

## Provider-free verification

Exercise the frozen plan, mocked DeepSeek transport, report and comparison
output, and Workbench display. Cover exact-only, paraphrase, missing facts,
wrong Source, relationship direction, date and authority changes, multiple
routes, malformed results, fixed denominators, and retained execution controls.
