# RSI live feasibility readiness

The first pilot starts from the verified Hackathon Baseline in a separate
candidate checkout. The private feasibility artifact and its history stay
in owner custody. Use this pilot to verify implementation, protection and
accounting on three synthetic development Cases.

## Dispatch and authority

The owner approves the exact plan digest. The plan binds the baseline tree
through its verified commit, the pinned OpenCode image, an ordered Benchmark
v5 snapshot, the intervention, and the independent contract and runner code.

```text
owner plan
  reserve 12 coding slots and 9 evaluation slots
  OpenCode -> loopback relay -> trusted host -> DeepSeek V4 Pro
  seal candidate -> offline suite -> independent protocol checks
  baseline and candidate -> trusted host -> DeepSeek Flash
  validate and replay -> Benchmark v5 exact scoring
```

The host uses separate PCG ledger grants for coding, parent evaluation and
candidate evaluation. Phase grants share the same task ceiling. An unused
coding slot cannot enlarge any evaluation arm and coding cannot use the nine
slots reserved for paired evaluation. The relay serializes admission, reserves
the slot and its full peak-cost envelope before I/O, uses zero transport
retries, and retains uncertain and failed attempts. Dropped or mismatched
usage closes authority and remains subject to billing reconciliation.

The coding lane has a limit of 12 calls with 32,768 input and 4,096 output
tokens reserved per request. Parent evaluation reserves one Flash call for
each case. Candidate evaluation reserves two. Each evaluation call reserves
32,768 input and 2,048 output tokens. The union reserves 21 attempts and
US$0.82427904 using peak uncached rates, under the proposed US$1.00 task
ceiling. The gateway enforces a conservative JSON byte envelope with framing
allowance, validates returned usage and terminates on a variance. The
provider determines actual billable tokens. Before authorizing a live run,
confirm the active rate card, account spending authority and billing
reconciliation path. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/),
[DeepSeek token accounting](https://api-docs.deepseek.com/quick_start/token_usage/)

## Isolation and independent checks

The Docker worker receives a detached, read-only seed containing only the
authorized commit and its ancestry, with a writable ephemeral copy for coding.
Network isolation, the user and resource limits, and a read-only root are
configured by Docker. The DeepSeek credential stays with the trusted host
transport. OpenCode connects to loopback with a noncredential placeholder.
Native task delegation is disabled for the one-session pilot.

A sealed candidate is tested in a fresh container. The independent retry
contract runs from the owner process with substituted responses and checks
both Source order and exactly one retry of a valid empty result. The tests
and their expectations are outside the coding workspace. Authorized coding
scope contains just the candidate entry point. Protected evaluation gets
ordered documentary inputs through a bounded pipe and keeps reference and
scoring artifacts in the original PCG evaluator.

## Execute and report

Build `tools/rsi/Dockerfile` with the audited baseline's `pyproject.toml` and
`uv.lock` before creating the network-disabled worker. Use the pinned local
image, a detached baseline-only checkout and the owner evaluator at the
pinned Benchmark v5 revision. Place the trusted RSI package in that worktree.
The CLI without `--approval` verifies the frozen plan and emits a digest
without opening the credential file or creating call authority.

Supply `--approval` and `--credential-file` only after the owner authorizes
the printed digest and ceiling. The approval is an owner record containing
`plan_sha256` and `owner_reference`. The paid run is serial and claimed once.
Retain the complete owner receipts and use fresh authorization for any repeat.

Report exact Graph F1, exact Evidence scores and replay as the paired
feasibility result. Canonical semantic adjudication requires its own run
authority and budget. The three-case exercise supplies evidence about the
workflow.

## Authorized pilot result

The live session on 4 December 2026 used DeepSeek V4 Pro from the sealed
Hackathon Baseline. Four provider exchanges completed and OpenCode executed
native read tools. Its fifth request was denied before dispatch. The request
body reached 36,843 bytes before the framing allowance, above the frozen
32,768 input envelope. OpenCode stopped before editing. The retained candidate
has the baseline tree and the authorized parent.

The independent, provider-free post-stop diagnostic confirmed the original
single-call behavior for nonempty and invalid responses. It failed both
empty-response retry checks. Paired Evaluation stayed gated and used zero of
the nine reserved attempts. Neither arm produced exact scores or a scoring
replay. Provider receipt replay matched all four reservations to their
retained response hashes and usage records.

The returned usage totaled 24,440 input tokens, including 17,920 cached
tokens, and 314 output tokens. The published peak tariffs yield US$0.01063832
for those receipts. No failed or uncertain provider attempts were recorded.
The account invoice remains independently unverified. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)

For a separately authorized follow-up, size the selected tool schemas and
retained transcript before dispatch, including long tool results. Preserve
the fail-closed gate when a proposed request exceeds the approved envelope.
The result verifies live tool transport and enforcement and leaves live
implementation completion open.

## Native Research Coordinator tools

The existing Coordinator in [PR #275](https://github.com/alistairkung/private-client-graph/pull/275)
decodes typed actions in `coordinator/agent.py` and retains action receipts.
Its authority layer reserves capacity against the owner's study grant and
settles used capacity. Fit the RSI adapters to those boundaries.

| Tool | Protected request | Coordinator-visible result |
| --- | --- | --- |
| Implement candidate | Approved parent, `ImplementationRequest` digest, coding limits and owner-authorized scope | Sealed commit and tree, parent, testing disposition, runtime identity, receipt digest and settled use |
| Evaluate candidate | Admitted commit, frozen snapshot, scoring mode, evaluator revision and authorized arm limits | Completion and per-arm availability, permitted aggregate scores, replay disposition, receipt digest and settled use |

Use the Coordinator job key plus request digest for idempotency. Reserve both
arm capacities before launching coding, carry that reservation into the
evaluation adapter, and settle against the same study grant. Reuse the
standalone implementation and protected runner beneath the adapters. Return
partial dispositions and receipt commitments on failure. Reference
adjudications, credential handling and raw provider receipts stay with the
Evaluator. Binding these two adapters requires a change to the Coordinator
tool catalogue and action dispatch, plus deterministic grant and replay tests.

Exact scoring uses retained graph and quotation matches. Full canonical
Evaluation additionally needs an admitted graph result in the native
Benchmark v5 evidence workflow, a separately authorized semantic assessment,
its provider or replayed judgment receipts, and a qualified semantic comparison.
Preserve Evidence eligibility, lineage and scoring as defined by Benchmark v5.
Use separate result fields for exact feasibility and semantic qualification.
