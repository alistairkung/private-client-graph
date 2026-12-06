# Research provider funding

## Preflight

Freeze the scientific scope, stage allowances, prices, provider routes, attempt
and token limits, elapsed-time limits, and owner USD ceilings in the native
study grant. Report the full-path maximum and expected expenditure from
retained usage separately. Accept a shorter run when the approved funds can no
longer cover a request. A provider wallet may hold less than the full-path
maximum. Preserve explicitly assigned funds for other research, particularly
RSI development and independent final Evaluation.

For new Coordinator studies, bind `rolling_funding` in the frozen study request.
On native Benchmark v5 commands, use `--rolling-funding` with the same account
policy file before the subcommand. Use a canonical, private account directory
shared by every participating study on the persistent execution host. Keep it
outside study artifacts and candidate repositories. Bind one policy per account
and preserve its journal across worker restart. Use exact selected credentials.
The policy only constrains existing native dispatch authority.

```yaml
rolling_funding:
  version: pcg-rolling-provider-funding-v1
  directory: /absolute/private/account-custody
  openrouter_protected_usd: "35.00"
  deepseek_protected_usd: "77.25"
```

Use separately verified values for the illustrative protected amounts. Confirm
that every independently funded concurrent activity either uses the same wallet
custody or has its exposure covered by the protected amounts. The protected
numbers and the credential are pinned when the wallet is first used. An operator
change must carry the outstanding commitments forward before switching custody.

## Dispatch and reconciliation

The native task and operation ledgers verify attempt, token, deadline and USD
authority before provider dispatch. The shared funding journal verifies the
current wallet balance and any reported API key headroom, deducts protected
funds and outstanding requests under one lock, then reserves the conservative
cost of the next native request. It also accounts for verified usage since the
opening balance so delayed provider balance updates cannot make spent credit
available again. The lock is released before calling the model.

A successful routed OpenRouter receipt can settle at its verified charge.
Direct DeepSeek uses applicable committed rates and verified token usage.
Unreconciled requests retain the full hold. Each attempt still has its separate
native record. Cancellation, incomplete attempts and run resumption follow the
native custody contracts. Use Coordinator `status` to inspect the additional
wallet charges, pending exposure and protected amounts without provider calls.

Paused or closed runs keep every native artifact and the exact financial
reason. Unavailable wallet metadata stops funded dispatch. Research approval
and account funding are separate. Approve the exact owner digest before live
work. Use provider-free replay for historical authorities. Existing replay
requires neither wallet metadata nor credentials.

The scope uses a single account and credential per provider directory. Account
metadata reads require a key that can see the relevant balances. DeepSeek
publishes available balance. A separately managed key limit must be enforced
at the provider wherever applicable. Keep all unverified commitments in custody
before refreshing an opening balance. [OpenRouter credits](https://openrouter.ai/docs/api/api-reference/credits/get-credits) · [OpenRouter key limits](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-key) · [DeepSeek balance](https://api-docs.deepseek.com/api/get-user-balance/)
