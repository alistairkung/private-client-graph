# Agent instructions

Read this file before making changes in this repository.

## Required guidance

Always read:

- `docs/CODE_STYLE.md`

Also read, when relevant:

- `docs/WEB_APP_GUIDELINES.md` for API or frontend work;
- `docs/workflows/synthetic-case-authoring.md` for benchmark-case changes.

## Core architecture

Keep these responsibilities separate:

1. probabilistic semantic extraction;
2. deterministic validation and graph construction;
3. deterministic evaluation;
4. application/API orchestration;
5. presentation/UI.

Do not move domain semantics into API handlers or frontend code.

## Protected semantics

Do not change the following without explicit instruction:

- extraction contracts;
- supported relationship semantics;
- deterministic validation rules;
- graph canonicalisation and identity semantics;
- evaluation metrics;
- provenance-scoring rules;
- benchmark ground truth.

If a requested feature appears to require one of these changes, explain why before changing it.

## Durable application guardrails

### Non-synthetic Matter data

Do not add capabilities that accept, store, mutate, or process user-supplied or
non-synthetic Matter information until authentication, Matter authorization,
tenancy/data ownership, and appropriate data-handling requirements have been
explicitly designed. This includes Matter creation, source upload or ingestion,
source editing, non-synthetic Matter data, graph mutation, and persisted
practitioner review-state mutation.

The practitioner application remains strictly synthetic. Matter and Matter
Proposal reads are public; creation, upload, analysis and every shared-state
mutation require a currently allowlisted identity, with origin and CSRF checks.
Public reading does not authorize real client data. See ADR 0011.

### Database migrations

Represent every database schema change with an explicit Alembic migration and
ship and review it with the feature that requires it; a migration does not need
a separate pull request. Treat merged or applied migrations as immutable. Make
later schema changes in new migrations rather than editing history, and never
bypass Alembic by mutating the production schema directly.

## Engineering principles

- Prefer composition over large functions, modules, pages, or components.
- Keep public/high-level code readable top-down; move mechanics into focused private helpers or components.
- Keep domain models focused and in appropriate files.
- Keep API handlers thin: parse input, call application/domain code, serialize output.
- Keep frontend pages compositional; extract meaningful reusable components.
- Prefer deterministic code whenever behaviour is mechanically checkable.
- Follow existing project patterns before introducing new abstractions.
- Do not add infrastructure for hypothetical future requirements.

## Tests

Every deterministic behavioural change requires tests.

Implementation work is not complete until the mandatory self-review gate in
`docs/CODE_STYLE.md` has been performed. Implementation PR descriptions must
include its brief `Code Quality Review` section; a clean review should say so
rather than manufacture refactors.

Before completing implementation work, run:

```bash
uv run pytest
```

For web-app work, follow the testing strategy in `docs/WEB_APP_GUIDELINES.md`.

Do not weaken or delete tests merely to make a change pass.

## Paid provider calls and experiment control

- Each development task has a default allowance of up to five paid provider
  calls for useful integration checks, smoke tests or small diagnostic experiments.
  The agent may use this allowance autonomously without per-call approval.
- Count every attempted paid invocation, including failures and retries. Record
  usage against the task so the allowance is shared across agents, sessions,
  resumptions and test cases; none of these resets the allowance.
- Do not make unnecessary calls to exhaust the allowance. Once it is exhausted,
  obtain explicit user approval before making another paid call.
- CI and automated tests must remain deterministic and must not depend on live
  provider calls. Keep optional live development checks separate from those tests.
- Larger evaluation experiments are separately scoped tasks with explicitly
  approved call budgets. An explicit task budget replaces the default allowance;
  it does not receive an extra five calls.
- Budget live research with rolling provider reservations. Review the owner ceiling,
  next-request exposure, verified charges, uncertain holds and protected funds
  separately. The full-path theoretical maximum is a planning figure. Keep the
  approved scientific scope and stage allowances when wallet credit is below it.
  Read [Research provider funding](docs/workflows/research-provider-funding.md)
  before preparing or dispatching paid Benchmark v5, ARH, or RSI research.
- The user controls the build → evaluate → interpret → rebuild loop. Completing
  one task does not authorize starting the next experimental iteration or changing
  architecture in response to results. Respect separate execution gates on tasks.

## Git

- For each new implementation task, fast-forward local `main` from `origin/main`
  and create a fresh feature branch from that updated `main`, unless the user
  explicitly requests a different base or an existing branch.
- Work on a feature branch.
- Never commit directly to `main`.
- Keep changes scoped to the requested task.
- Respect required CI checks.
- Do not merge automatically.

### CI handoff

After local validation and opening a PR, hand the work back even if GitHub Actions
checks are still running. Do not repeatedly poll or wait solely for CI to finish.

The handoff must report the PR URL, local validation results, any known CI failures,
and required checks that are still pending. Do not describe a PR with pending checks
as merge-ready.

If a CI failure is already known, investigate and fix it before declaring the
implementation ready. Required checks must pass before merge; this handoff rule
does not waive any quality gate or authorize automatic merging.

## Agent skills

### Issue tracker

Issues and specs are tracked in GitHub Issues using the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Domain docs

This is a single-context repository with a root glossary and system-wide ADRs. See `docs/agents/domain.md`.

### Agent teams

For team discovery, creation, or delegated work, read `docs/agents/teams.md`.
