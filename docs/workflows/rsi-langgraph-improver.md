# RSI Improver Harness with LangGraph

An owner selects the runner in the study spec before preflight. Set
`rsi_runner: langgraph` for a new fixed-development grant. A missing field or
`rsi_runner: native` selects the reference implementation and preserves the
native grant serialization. A granted study keeps its original runner and code
revision. Historical studies retain their original journals, checkpoints, and
reviewed replay revisions.

## Architecture

```mermaid
flowchart TD
    Init[Initialize authorized study] --> Baseline[Canonical baseline Evaluation]
    Baseline --> Capacity{Protect a complete experiment}
    Capacity -->|Authority available| Research
    Capacity -->|Authorized retained contrast| Retained[Coordinator selects or declines]
    Capacity -->|Round or capacity limit| End[Native campaign closure]
    subgraph Research[Specialist research subgraph]
        Direction[Coordinator direction] --> Analyst[Research Analyst]
        Analyst --> Designer[Intervention Designer]
        Designer --> Select[Coordinator selection]
        Select -->|Bounded revision| Analyst
        Select -->|Bounded revision| Designer
    end
    Research --> Commit[Validate feasibility and commit the selected contrast]
    Retained --> Commit
    Commit -->|Declined or exhausted| End
    Commit -->|Committed| Code[OpenCode and independent test admission]
    Code --> Review[Independent Implementation Review]
    Review -->|Faithful and admitted| Pair[Canonical paired Evaluation]
    Review -->|Correctable failure| Correction[Bounded coding recovery in the same round]
    Correction --> Code
    Review -->|Recovery unavailable or spent| Untested[Close the round as untested]
    Pair --> Interpret[Scientific interpretation]
    Interpret --> Decide[Incumbent retains or provisionally moves]
    Decide --> Capacity
    Untested --> Capacity
    Baseline -->|Single-Coordinator grant| Solo[Progress-aware Coordinator turns or confirmed execution]
    Solo --> End
```

| Stage | Responsibility |
| --- | --- |
| Initialization and baseline | Bind the owner grant and canonical roster. Settle the independent baseline before research. |
| Research subgraph | Give each specialist its existing scoped packet. The Analyst records observations and rivals. The Designer produces falsifiable proposals. The Coordinator initiates inquiry, requests bounded revisions, and selects or declines. The journal retains the accepted handoffs and validation feedback. |
| Feasibility and commitment | Resolve candidate lineage and comparator. Validate thresholds against the verified comparator and seal the approved roster, thresholds, and guardrails before coding. |
| Coding, admission, review | Run OpenCode within the original context, relay, and Docker envelope. Reuse trusted tests and apply independent semantic review to the sealed candidate and committed contrast. A correction uses the original parent and a distinct, already-authorized operation. |
| Evaluation and decision | Run canonical paired Graph and Evidence Evaluation, protect interpretation capacity, and apply the existing promotion gates. Refutation becomes evidence for the next cycle. Operationally failed rounds remain untested. |
| Recovery and closure | Resume the pending graph node after an interruption. The native journals determine whether to replay a receipt, reconcile an unsettled attempt, or admit future work. The same deadline, ceilings, and owner cancellation apply. |

The StateGraphs replace the campaign scheduler and role handoff loop. The
native runner and historical verifier share the role contracts, progress
policy, and stage operations. Existing bounded completion procedures remain
inside review, interpretation, and retained-decision stages. The
single-Coordinator mode uses one scheduled turn at a time through the existing
progress-aware tool policy. The owner-confirmed lane retains its exact
experiment and operator diff-review gate.

## State, custody, and operation

A campaign-scoped SQLite saver uses the owner grant digest as its thread ID.
Synchronous checkpoints retain phase, cycle, turn, and routing metadata.
Those positions point to the authoritative notebook, selections, lineage,
implementation, and paired Evaluation artifacts. The existing native status
reports the current incumbent, candidates, and capacity. Budgets, scientific
commitments, provider responses, and role packets remain in native custody.
Benchmark v5 calls run outside the harness saver context.

The native worker lock serializes study execution. Existing dispatch locks,
operation identifiers, capacity records, receipt verification, and baseline
authority transfers still control effects. A consumed request without a
verified response remains charged under the existing policy. Re-entry settles
or verifies the same operation. It can take another already-authorized role
turn or correction only through the ordinary native rules. Graph supersteps
and `recursion_limit` measure scheduler work. The locked version's
`RemainingSteps` is a scheduler counter, so the harness uses it for neither
spending nor completion policy. Provider requests and protected downstream
capacity come from the native ledger.

For new campaigns, select the enforced OpenCode `progress-v2` profile. The
coding relay and native permissions enforce the active phase before tool
execution. Read-only diff inspection stays in the coding worker, and tests run
in fresh custody after the relay exits. [Coding progress and retained regressions](rsi-coding-progress.md)

Use the same private root, exact clean revision, and original owner grant for
every invocation:

```text
python -m private_client_graph.research.coordinator --root ROOT preflight SPEC
python -m private_client_graph.research.coordinator --root ROOT authorize SPEC --approve-digest DIGEST --approval-reference REFERENCE
python -m private_client_graph.research.coordinator --root ROOT run --env-file CREDENTIAL_FILE
python -m private_client_graph.research.coordinator --root ROOT status
python -m private_client_graph.research.coordinator --root ROOT resume --env-file CREDENTIAL_FILE
python -m private_client_graph.research.coordinator --root ROOT verify
```

After an abrupt process exit, `run` or `resume` continues with the latest
checkpoint and sealed evidence. If the harness records an operator interrupt
for transient local I/O, `run` reports the pause and `resume` acknowledges it.
`cancel` uses the existing owner control. Status shows the pending node,
the completed nodes, the checkpoint ID and timestamp, and the dispatch
deadline. During coding, it reports the approved, reserved, completed,
failed, uncertain, and remaining requests alongside the latest observed
coding phase. The study budget includes outstanding commitments. The
coding counters describe the individual provider reservations.
Integrity stops require custody investigation. Extending the time, scientific scope, or budget requires a new
owner commitment. `verify` replays the native journals with the reviewed
revision and works independently of the orchestration checkpoint.

LangGraph 1.2.25 and the SQLite checkpointer 3.1.3 were already locked. This
follows Benchmark v5's local SQLite pattern. The scheduler uses a nested
StateGraph for the research team, conditional edges for progress, and
`Command` and `interrupt` for operator-authorized re-entry. A campaign root stays
with one owner-side executor. The SQLite database is operational state and is
unsuitable for promotion or scoring claims. [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence) · [Subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs) · [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)

## Proposed live commitment

After reviewing the provider-free comparison, propose one fresh owner-only
LangGraph campaign. Pre-register six admitted synthetic development Cases, the
ordered snapshot, acceptance manifest, runner revision, provider profiles,
and deterministic guardrails. Start from Hackathon Baseline
`718b66243a584b9af931bc4846e289cab2a708ae`. Admit campaign-local findings only.
Keep donor notebooks, transferred baselines, human intervention backlogs and
untouched Evidence out of the campaign inputs. A future live native control
would use the same terms in a separate owner-approved root.

| Proposed term | Value |
| --- | --- |
| Experimental ceiling | Two complete fixed-development rounds and one already-authorized coding correction across the campaign. |
| Specialist requests | Direction 2, Analyst 3, Designer 3, selection 3, shared correction 2 per round. Independent review 2 per implementation and interpretation 2 per paired result. |
| Coding and Evaluation | `progress-v2`, 24 coding requests and 600 seconds per attempt. Four graph requests per Case, 48 semantic judge requests and 900 seconds per architecture. Retain the sealed runtime image and existing score and regression gates. |
| Grant ceiling | 324 requests and US$27.81 through DeepSeek, US$0 through OpenRouter. The existing reservation functions give a maximum US$27.80614656 before cent rounding for one baseline, two treatments, three coding attempts, and 36 reasoning requests. |
| Dispatch window | 28,800 seconds from each authorization. Confirm the actual manifest's trusted test timeout fits the protected paths during preflight. |
| Comparison and closure | Compare provider counts and settled USD by stage, time to checkpoint and recover, completed rounds, refused dispatches, replay, and promotion eligibility. Treat paired scores and promotion as provisional development findings. |

The names and digests of the six Cases, acceptance scenario checksums,
baseline tree, OCI image identity, checkout paths, and reviewed execution
revision belong in the private preflight package. The final preflight digest
remains an owner approval gate. This proposal carries zero paid
execution authority.
