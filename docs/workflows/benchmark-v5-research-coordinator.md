# Benchmark v5 Research Coordinator

The local Coordinator uses the native Case Generation and Evaluation interfaces
to execute objective-led development research. A study uses one private
artifact root and the existing task ledger. The grant, research transcript,
round commitments, capacity records and final interpretation are retained
alongside native Case and Run artifacts.
[Design decisions](https://github.com/alistairkung/private-client-graph/pull/273)

## Proposed first live development study

**Human objective.** Determine under what documentary circumstances
Exact-Edge Reflector v2 removes unsupported relationships while preserving
supported relationships, Evidence quality and graph delivery compared with its
own sealed Parallel Discovery v1 parent.

The owner sets the desired size and grant. The Coordinator discovers
documentary mechanisms, records its ranked hypotheses and decides which
independent Cases and controls to commission. It commits the minimum
scientifically useful contrast and selection criteria before inspecting the
corresponding predictions. The two arms share one immutable, development-only
snapshot. The Reflector consumes the verified publication of its own
comparison parent. The separately authorized untouched generalisation study
has its own custody.

### Recommended grant

| Grant component | Proposed ceiling or target |
| --- | --- |
| Independent, qualified, study-eligible histories | 6 |
| Total paid provider attempts | 600 |
| Total reserved expenditure | USD 180 at committed rates |
| Dispatch deadline | 8 hours from the proposed start, resolved to an absolute UTC deadline at approval |
| Active paid child workflows | 1, with native bounded qualification parallelism |
| Protected interpretation capacity | 4 Coordinator turns |

Six histories gives the Coordinator room to replicate a contrast across
independent documentary histories in a small development study.
The planning estimate allows up to twelve Case commissions with per-Case
ceilings of 36 attempts and USD 6, plus 64 frontier turns including the four
protected for interpretation. Evaluating six admitted histories requires
12 Discovery worker attempts and at most six Reflector attempts. A planning
allowance of 24 Evidence judgments per arm leaves up to 48 judgment attempts
within the estimate. These planning allocations total at most 562 attempts.
They give the Coordinator room for commissioning attrition, qualification
recovery and follow-up within the grant. Actual evaluator and Case preflights
determine capacity. Unavailable or indeterminate Evidence outcomes remain
visible if the matched assessment cannot settle within its budget.

Use the registered GPT-5.5 frontier route with high reasoning for the
Coordinator. The pinned route reserves up to USD 1.277952 per turn for 65,536
input and 24,576 completion tokens. Sixty-four turns, twelve USD 6 Case
ceilings and two evaluation arms at the committed graph and Evidence rates
fit within the proposed USD 180 ceiling. The headroom is budget capacity.
Actual provider receipts and unresolved charges are retained separately.
[V5 route and reservation policies](benchmark-v5-native-construction.md) ·
[V5 evaluation authorization](benchmark-v5.md#snapshot-and-evaluation)

The approved checkout and provider-free fixture suite must pass before live
authorization. Fresh-case completion rates, portfolio independence and
provider route availability still need live evidence. The historical
retained continuation exercised one development history.
[Benchmark v5 implementation and limitations](https://github.com/alistairkung/private-client-graph/pull/255)

### Acceptance criteria

- **Autonomous workflow.** Starting from the human objective, size and grant,
  retain the Coordinator's shortlist, planned contrast, eligibility decisions
  with documentary citations, commissioning dispositions and exact native
  artifact references. A tool limitation, adaptation or recovery is auditable
  in the retained transcript when it occurs.
- **Scientific result.** Deliver the precommitted minimum defensible contrast
  on qualified independent histories, or report the shortfall and an
  inconclusive outcome. Apply the committed interpretation criteria to
  canonical graph and Evidence results. A controlled finding of benefit must
  preserve supported edges, graph delivery and the committed Evidence metric.
  Distinguish correct false-positive removals, incorrect true-positive removals, graph availability, and
  unresolved semantic judging credit. A supported finding or a credible
  refutation can inform the decision. The study concerns the qualified
  development population.
- **Authority and replay.** The two Runs use the exact committed snapshot and
  the child uses the sealed incumbent. Reconcile all reservations against the
  study grant. Retain any cancellation or stop reason, unavailable observations,
  and partial findings. Provider-free verification reproduces the native
  comparison and the round verdict from the retained artifacts.

## Operator interface

Provide a private artifact root and a YAML grant specification. Resolve the
deadline and review the exact digest before retaining owner authorization.

```yaml
objective: >-
  Determine under what documentary circumstances exact-edge reflection removes
  unsupported relationships while preserving supported relationships, Evidence
  quality and graph delivery relative to the sealed Parallel Discovery parent.
desired_cases: 6
attempts: 600
max_usd: "180"
deadline: "<owner-supplied ISO 8601 UTC deadline>"
interpretation_turns: 4
require_preservation: true
permitted_designs:
  - {id: parallel-discovery, version: 1}
  - {id: parallel-discovery-reflector, version: 2}
case_policy:
  limits: {attempts: 36, max_usd: "6", seconds: 2700, parallelism: 5}
  qualification:
    search_followup: true
    adjudicator: {model: google/gemini-3.8-flash, provider: google-ai-studio, family: google}
    seats:
      - {id: r1}
      - {id: r2}
      - id: r3
        route: {model: openai/gpt-5-mini, provider: openai, family: openai}
      - id: r4
        route: {model: openai/gpt-5-mini, provider: openai, family: openai}
      - id: r5
        route: {model: anthropic/claude-haiku-4.5, provider: anthropic, family: anthropic}
```

```sh
uv run --locked python -m private_client_graph.research.coordinator --root "$STUDY_ROOT" preflight study.yml
uv run --locked python -m private_client_graph.research.coordinator --root "$STUDY_ROOT" status
uv run --locked python -m private_client_graph.research.coordinator --root "$STUDY_ROOT" verify
```

Once the owner separately approves live execution, use `authorize study.yml
--approve-digest DIGEST --approval-reference REFERENCE` to retain the grant,
then `run` from the same clean reviewed checkout. The worker uses the existing
`OPENROUTER_API_KEY` and `DEEPSEEK_API_KEY` execution configuration. Use
`cancel` to request cancellation. After an interruption, invoke `run` with
the original approved root and checkout to reconcile the same study and
continue its authorized work. A reserved reasoning turn without a retained
response remains charged.

The initial brief reads pinned repository documentation and the registered
design catalogue. Optional `approved_history` entries in the owner-approved
grant provide named, read-only v4 Workbench Run inspections. Each entry
carries its private root, Experiment and Run IDs, repository revision,
benchmark scope identity and artifact digest. The Coordinator uses the
approved label to inspect individual Conditions. The Workbench may require
its existing private Benchmark v4 custody to reconstruct an approved Run.

The provider-free integration exercises the native Coordinator tools, Case
qualification, snapshot selection, the retained Reflector comparison,
tool-limit adaptation, shortfall handling and reasoning-attempt recovery with substituted provider
transports.
