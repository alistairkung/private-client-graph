# RSI Research Observatory

The PCG route is `/rsi-observatory`. Historical replay is available from the
application bundle. Its editorial summaries are grounded in native verification
and retained operator reports. The OpenCode autonomous replay uses the corrected
arm of the sequential native-v1 coding-harness comparison. The architectural
inquiry replay uses the matched collaborative OpenCode arm. The prompt-change
replay uses the settled 34-Condition Round 2 comparison. The two exact-scoring
pairs use the [feasibility closure record](../design/rsi-integration-readiness.md#standalone-feasibility-closure).

The completed advisory-readiness campaigns have stable replay links.
[OpenCode](https://rsi-observatory-production.up.railway.app/rsi-observatory#advisory-readiness-opencode) records a refuted paired
Evaluation and an independently rejected second implementation.
[Deep Agents](https://rsi-observatory-production.up.railway.app/rsi-observatory#advisory-readiness-deep-agents) records its own
refuted paired Evaluation and a wallet stop before the second commitment.
The archive presents each treatment against its own comparator.

The [OpenCode starter discovery archive](https://rsi-observatory-production.up.railway.app/rsi-observatory#starter-discovery-opencode)
records four commitments and two paired Evaluations. The second round compares
with the sealed starter. The third round compares with the second-round
candidate. The sealed starter remained incumbent.

The [7 December Opus starter replay](https://rsi-observatory-production.up.railway.app/rsi-observatory#opus-retained-measurement)
records four original commitments and six implementation attempts. Its separate
exploratory recovery compares those six sealed implementations with the same
34-Case baseline. The replay preserves the original fidelity verdicts and
untested dispositions alongside the recovered measurements.

The full campaign accounting archive and evaluation records remain local.
The Observatory displays conservative ledger charges, which include settlement
at authority bounds when applicable. Remaining execution authority accounts for
outstanding holds. A scientific result can be inconclusive after a comparison.
Operational closure without a comparison leaves the hypothesis untested.

## Publish a live snapshot

Select one previously authorized RSI study root. Run the observer from an
independent terminal using the Observatory checkout and a dedicated token of
at least 32 characters. Put the same token in the destination application's
`PCG_OBSERVATORY_PUBLISH_TOKEN` environment variable. On the host, inject the
token through the shell environment. The observer needs no provider credentials.

```sh
uv run python -m tools.publish_rsi_observatory /absolute/study/root https://your-pcg-origin
```

An optional `--receipt-summary` accepts a campaign-local report with
`receipt_estimate_total_usd`. Supply it only when the estimate belongs to that
study. The publisher reads sealed journal entries, native capacity rows and
canonical fixed Evaluation reports. Each poll reconstructs the accumulating
trajectory and recovers any missed publication. A canonical result becomes
visible as soon as its Evaluation report seals. The precommitted comparison
identifies the comparator. Recorded deltas and fidelity status follow as their
own records arrive.

The projection carries opaque benchmark and Evaluation identifiers, numeric
commitments and aggregate results. Application inference prices come from
retained graph execution receipts. The research cost axis uses conservative
Coordinator ledger settlements at the time each Evaluation sealed.

Use `uv run python -m tools.publish_rsi_observatory --snapshot /absolute/study/root`
to inspect the sanitized projection without publishing.

The publisher does not invoke the Coordinator status command, open a research checkpoint
database, take a campaign lock, write to the study, or retry supplier calls.
Event timestamps reflect sealed record publication. A missing or failed snapshot
can be retried by the observer independently. The Live view marks an open snapshot
stale after 60 seconds or on connection failure.

### Follow successive RSI campaigns

Run the same publisher with `--watch` and point it at the project's
`runs` directory:

```sh
uv run python -m tools.publish_rsi_observatory --watch /absolute/path/to/runs https://your-pcg-origin
```

The watcher looks for authorized RSI campaign grants under `runs/rsi-*/`.
It follows a campaign with a provider reservation written within the past
15 minutes and a current dispatch window. Once connected, it keeps that
campaign while it records recent work. The watcher can publish a terminal
snapshot even if closure was the first activity it observed, or if the
campaign had gone quiet. It sends only closures written since it started
unless a study was explicitly registered. Use a fixed, owner-selected
`--watch-from` timestamp with a time zone to recover all closures since the
publisher's initial start after a restart. It acknowledges each closure after
Railway accepts it.

To register a planned study before its grant exists, add
`--register-root /absolute/path/to/runs/rsi-campaign/opencode/study` to the
watch command. The watcher follows that registration until Railway accepts
its terminal snapshot, then resumes discovery. Explicit registration also
lets a restarted observer publish an already sealed closure for that study.
An explicitly registered campaign that has started can continue publishing
through quiet periods and beyond its dispatch deadline while final records
settle. A campaign with no reservation is eligible for terminal publication.
Historical replay opens by default.

On the demonstration service, mount a Railway volume at `/data` and set
`PCG_OBSERVATORY_DATA_DIR=/data/rsi-observatory`. Run one replica with one
Uvicorn worker. The service retains one atomically replaced JSON snapshot per
campaign. Exact retries are acknowledged, older updates and lost measurements
are rejected, and closed campaigns receive permanent replay links in the
historical catalogue. The dedicated publishing token stays in Railway and the
owner's publisher environment.

## Archive a completed campaign

With a registered study, pass `--terminal-archive` and the JSON file path
inside its existing owner-only `operator` directory. Once Railway accepts
the terminal snapshot, the watcher atomically retains that same sanitized
JSON with owner-only file permissions. It retries a local write failure
without uploading again in the same process. A restarted watcher can
republish a missing receipt from the sealed terminal journal. A receipt
already retained for the same closure is kept intact.

The stored public terminal snapshot is available at
`/rsi-observatory#archive-<public-campaign-id>` as soon as it is accepted.
The existing editorial catalogue can also carry curated, provider-free native
verification and the reconciled operator report. Keep case materials, case
references, provider replies, receipts and raw replay files in owner custody.
The GitHub research PR publisher remains independently gated by native replay
and its existing disclosure policy. A sealed untested round can publish its
eligible attempts while the rest of the campaign continues.

## Railway demonstration

The existing PCG app includes the Observatory route. A separate demonstration
service can build the same image while the application PR is under review. Set
`PCG_OBSERVATORY_PREVIEW=1` on the demonstration service and use
`private_client_graph.api.observatory_preview:app` as its Uvicorn entry point. That entry point serves the Observatory and its
assets without a database or provider configuration. Use the demonstration
service domain for QR sharing until the Observatory is available on the main
application domain.

Apply the Observatory-only Railway changes through the production deployment
review. Preserve the existing preview start command, health check and publish
token. After the deployment is healthy, start the updated publisher from its
own checkout or supervisor, using the existing dedicated token. Register the
current study root to backfill every retained Evaluation and continue observing
until terminal publication. Verify the public Live endpoint returns the expected
benchmark and evaluation count, and verify the permanent replay link after
closure.
