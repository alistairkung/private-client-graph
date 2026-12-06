# RSI Research Observatory

The PCG route is `/rsi-observatory`. Historical replay is available from the
application bundle. Its editorial summaries are grounded in native verification
and retained operator reports. The OpenCode autonomous replay uses the corrected
arm of the sequential native-v1 coding-harness comparison. The architectural
inquiry replay uses the matched collaborative OpenCode arm. The prompt-change
replay uses the settled 34-Condition Round 2 comparison. The two exact-scoring
pairs use the [feasibility closure record](../design/rsi-integration-readiness.md#standalone-feasibility-closure).

The full campaign accounting archive and evaluation records remain local.
The receipt estimate values reported provider usage. Conservative ledger charges
include settlement at authority bounds when applicable. Remaining execution
authority accounts for outstanding holds. An unavailable estimate displays as
unavailable. A scientific result can be inconclusive after a comparison.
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
study. The publisher reads sealed journal entries and native capacity rows.
It does not invoke the Coordinator status command, open a research checkpoint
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
campaign while it records recent work. It publishes the terminal snapshot
before moving on, and waits when there is no eligible campaign. Old or
cancelled grants are skipped. The watcher reads the native records only.
Historical replay continues to open by default.

Railway stores the latest validated public snapshot in the serving process.
Use one replica and one worker for the Live view. A restart clears the snapshot
until the next publication. Replay is available across restarts. The service
rejects arbitrary event text, extra fields and uploads without its dedicated
token. Only event codes, timestamps and bounded aggregate measurements cross
the network.

## Railway demonstration

The existing PCG app includes the Observatory route. A separate demonstration
service can build the same image while the application PR is under review. Set
`PCG_OBSERVATORY_PREVIEW=1` on the demonstration service and use
`private_client_graph.api.observatory_preview:app` as its Uvicorn entry point. That entry point serves the Observatory and its
assets without a database or provider configuration. Use the demonstration
service domain for QR sharing until the Observatory is available on the main
application domain.
