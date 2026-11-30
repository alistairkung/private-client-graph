# Hybrid Reconciliation

Hybrid Reconciliation (`hybrid-reconciliation`) uses the existing Workbench Run
flow and requires a verified, completed Parallel Discovery parent in the same
Experiment. Each eligible Condition uses its ordered frozen Sources and both
sealed worker outputs for one DeepSeek Flash reconciliation call. Worker
admission, attempt reservation, receipt recovery, canonical graph construction
and evaluation use the existing Run safeguards. The child reuses both worker
receipts. A failed worker admission makes the child observation unavailable.
Continuation replays sealed reconciliation receipts and leaves uncertain
reservations unissued.

```text
Verified Parallel Discovery parent
  → one reconciliation call per eligible Condition
  → final relationships and genuinely unresolved claims
  → deterministic validation and sourced candidate projection
  → Canonical Graph and unified evaluation
```

## Reconciliation contract

The model returns `relationships` and optionally `unresolved`. A final
relationship identifies one worker candidate or Documentary Finding as its
anchor and cites verified worker-recovered quotations. A correction requires
a shared endpoint with its anchor and documentary support for the changed
claim. The anchor establishes scope. The evidence must establish identity,
relationship type, direction and operative status.

Each sibling or spouse pair appears once, with its evidence pooled in that
row. An unresolved entry names only worker claims whose own exact triples
depend on a material documentary gap or conflict. The model omits a claim
when the Sources establish that a required trigger could not take effect by
the cutoff. A supported final triple cannot also appear as unresolved through
a different anchor. A corrected triple can use the original claim as its scope
anchor when the two triples are distinct.

The reconciler can read the full frozen Sources to interpret the recovered
evidence. Every material fact and decisive operative event must be supported
by worker-recovered quotations. The model can reassign a quotation when it
supports another raised claim. Deterministic projection resolves each reference
to its verbatim quotation and Source, derives candidate changes and passes the
result to the canonical graph builder. Duplicate final relationships,
supported–unresolved conflicts, unverified references and construction failures
block graph publication for that Condition.

The Workbench shows final relationships, unresolved issues, rationale and
worker evidence references in **Hybrid Reconciler**, and derived changes and
validation outcomes in **Deterministic Processing**. A new Run freezes the
Hybrid prompt, schema, model settings and retained packet provenance.
Historical receipts remain tied to their original commitments.

## Evaluation

Published graphs use the [unified PCG evaluator](../workflows/semantic-evidence-diagnostic-v1.md).
The evidence judge is a separate stage with its own frozen commitment. New
default plans share repeated Source context in the judge request while keeping
each permitted occurrence and span intact. Earlier plans keep their original
request format. The Workbench can compare Graph F1 across otherwise compatible
Runs. Formal evidence deltas require completed assessments under the same judge
commitment and without assessment warnings.

## Matched Benchmark v4 comparison

The original full experiment froze one Hybrid child for each of two retained
Parallel Discovery Runs and compared each with its parent and the original
Reasoned child. The eight authored pilot packets used during prompt development
are part of the frozen workload. That development panel published seven of
eight graphs with the first Hybrid prompt and eight with the refined prompt.
Each child keeps all 35 observations,
including inherited worker failures. Qualified Graph F1 pools counts across the
34 qualified Conditions.

Separate graph recovery and loss from correctness changes on shared published
graphs. Report exact Source and quotation attachment changes separately from
semantic evidence metrics. Use the existing unified evaluator for the five
metrics and multi-source proof completion counts. Only compare semantic evidence
deltas for completed, compatible assessments, and disclose invalid responses,
missing usage or other evaluation warnings. Report reconciliation and judge
attempts, latency, tokens and cost separately.

The reliability rerun compared one new Hybrid child per parent with its previous
Hybrid child. It held the retained worker outputs, ground truth, scoring and
original evidence-judge commitment fixed. The aggregate values below describe
these two pairs.

| Pair | Published graphs, previous → rerun | Qualified Graph F1, previous → rerun |
| --- | ---: | ---: |
| 1 | 28/35 → 30/35 | 90.38% → 91.08% |
| 2 | 27/35 → 27/35 | 80.63% → 81.44% |

The three previous decision-validation failures cleared. Graph recovery
accounted for most of the Graph F1 gain. False positives increased in both
pairs, including a contingent beneficiary claim and a superseded trusteeship.
One provider connection failure made a previously published graph unavailable.
Both rerun assessments carried warnings, so their published evidence scores
remain descriptive.
