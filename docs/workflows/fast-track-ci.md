# Temporary fast-track CI

GitHub's existing `tests` check and strict up-to-date requirement protect the default branch. The check runs on every PR and verifies the results of the exact set of jobs selected for that run. The workflow summary records the reason and both browser selections.

| PR change | Blocking verification | Advisory verification |
| --- | --- | --- |
| Allowlisted poster and presentation prose | Classification | — |
| Allowlisted practitioner application | General Python shards, mypy, both web tests and builds, browser security and practitioner contracts. Backend changes also require Docker and Compose smoke. | Other application browser cases |
| Benchmark packages or RSI | Both Python suites, mypy, both web tests and builds, research admission and benchmark browser lifecycle, Docker and Compose smoke | Application, research history and broader research execution browser suites |
| Shared, mixed or unclassified | Full matrix | — |

Selection uses the actual checkout SHA and its first parent. An unavailable or inconsistent diff selects the full matrix. A rename is classified from both paths. Changes to fixture data, scientific result and verification files, lockfiles, CI, and shared review or runtime code fall back to full verification. For a stacked PR, the immediate base determines the selection. After retargeting or updating a stack, verify the check for the new test merge revision. Update the branch to trigger a fresh PR run if needed.

Advisory jobs keep their original failure status and reports. Check advisory failures that are already visible before merging. Record the diagnosis and either fix the regression or link the evidence and follow-up for an unrelated failure. A failed full run blocks release, scientific qualification and submission until resolved. Re-run failed jobs for retries. Reserve a separate manual dispatch for explicit full verification.

## Shards and browser artifacts

Python sharding uses the per-test timing tails from Actions runs [47553528792](https://github.com/alistairkung/private-client-graph/actions/runs/47553528792) and [47613238644](https://github.com/alistairkung/private-client-graph/actions/runs/47613238644). The largest observed duration for each recorded test takes precedence over a suite-wide estimate for unreported tests. Every shard starts from the original collection and logs its collection digest and selected count. The union contains every original node once. Each full CI run executes six general and seven RSI shards with isolated PostgreSQL services. Each successful shard verifies that pytest reported every assigned test. The required gate compares all selected shards and fails if collections disagree, a report is missing, or any collected test is assigned other than exactly once.

The frontend job executes both test/build pairs once. Each browser runner downloads the artifact from its own workflow run, checks the SHA-256 from the build job, and unpacks both outputs. Browser services, temporary state, result reports and the benchmark score/cost artifact use their own jobs. Interim web archives are retained for 30 days for browser reruns.

## Timing the rollout

Measure from the workflow's `created_at` to completion of the `tests` job. This includes runner queueing, setup, dependencies and transitions. Sum `completed_at - started_at` for all jobs separately to report aggregate runner occupancy, including advisory work. Use completed first attempts and report PR category and runner availability. Keep samples split by full-gate and fast-track runs.

The baseline of 18 full-gate runs on 5–6 December 2026 had a median required-check wall time of **20m 26s**, a P90 of **25m 12s**, and a median aggregate job time of **59m 16s**. Capture the first fully sharded run with the existing gate, then measure a routine practitioner PR and a benchmark or RSI PR after rollout. Five minutes is a target for routine PRs. Full verification has a longer budget.

## Restore full blocking CI and verify submission

1. Change [the CI mode file](../../tools/ci/mode) to `full` in a PR. The configuration change itself requires the full matrix. Main pushes, merge-group runs and manual verification always run the full matrix.
2. Dispatch the `Tests` workflow against the protected branch or release ref that names the final submission revision. Verify the Actions run's head SHA equals the exact submission SHA, the summary selects full verification, and every job and `tests` succeeds.
3. Record the submission SHA, workflow URL and relevant artifact digests with the submission evidence. Retain the benchmark score/cost and reproducibility artifacts in their durable project location before Actions expires them. Leave authoritative research artifacts and ledgers together under the existing custody policy.

GitHub CI verifies deterministic fixtures and substitutes paid provider boundaries. RSI's independent candidate acceptance, sealed runtime, protected Evaluation, and the separate owner authorization for live experiments remain required by their existing procedures.

## Revert an optimisation

Restore full mode first if the selection policy needs to be suspended. Revert the policy PR before reverting either parent so the original full gate and browser job layout can be restored cleanly. With the policy reverted, the shared build can be reverted independently by restoring per-browser builds. To revert sharding, restore the original unsharded Python jobs and remove the shard coverage step from the required gate. Run the complete protected matrix after each rollback.
