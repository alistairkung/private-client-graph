# Benchmark v5 Research Coordinator

Design draft. Sections record decisions agreed during the design grill.

## Q1 · Research objective and success criteria

Objective-led hypothesis testing defines Research Coordinator v1 success. The
Coordinator aims to produce scientifically defensible evidence that can inform
a decision about a registered Agent Design.

### Research mandate

The human specifies the research objective, desired benchmark size and resource
envelope. The Coordinator formulates hypotheses, designs experimental controls
and allocates Benchmark Cases across hypotheses and controls. It independently
discovers and justifies novel adversarial axes through exploratory research. The
choice of axes is open-ended and follows the research objective and available
evidence.

### Evidence standard

Before observing the relevant experimental results, the Coordinator commits
each tested hypothesis, its primary outcome, predicted observations and what
would disconfirm the hypothesis. It may formulate new hypotheses in response to
historical or exploratory findings. The study record identifies exploratory
discoveries and the controlled tests that can support or refute a precommitted
hypothesis.

A credible refutation is a successful scientific outcome. The study record
keeps inconclusive results, commissioning shortfalls and their implications
visible. Benchmark coverage and Agent Design rankings are secondary outputs.

### Rationale

The matched Benchmark v4 Hybrid study illustrates why the primary outcome
depends on the hypothesis. Pruning reduced Qualified Graph F1 and introduced
unavailable graphs. Evidence Completeness preserved graph delivery and added
materially complementary Evidence, while the lower bound on improvement in
Proof Completion stayed at zero in both arms. The distinct outcomes informed
both progression decisions.
[Completed Hybrid study](../agent_architectures/hybrid-child-experiments.md#completed-full-cohort-study)

The case-first Benchmark v5 specification places research planning with the
caller of Case Generation and Evaluation. This design specifies that caller's
research responsibilities.
[Benchmark v5 specification](https://github.com/alistairkung/private-client-graph/blob/505e878752c01751f2a376f4d9ea246c114a930a/docs/design/benchmark-v5.md)

## Q2 · Research context and information boundaries

The Coordinator starts with a versioned research brief and has bounded,
read-only drill-down into approved development artifacts. Build the brief from
authoritative PCG resources at the pinned revision. Use direct repository reads
and existing artifact views as the v1 knowledge base. The thin read layer
resolves follow-up reads from those same sources.

### Research context

The brief brings together the human research mandate, existing PCG application
documentation, GLOSSARY.md, Agent Design specifications,
relevant implementation code and prompts, registered design eligibility,
evaluation methodology, historical benchmark results and per-Condition
diagnostics. Use brief summaries and references for larger artifacts so the
Coordinator can retrieve the relevant detail on demand. Bind the context to
exact repository revisions, snapshot commitments and Run identities where they
apply. [PCG glossary](../../GLOSSARY.md)

The Coordinator decides which architecture mechanisms, historical failures and
documentary Cases warrant investigation. Historical findings carry any
compatibility limits from different populations, scoring or lineage. A failed
delivery informs operational reliability. A measured performance deficiency
under a compatible evaluation can motivate a scientific hypothesis.

### Access boundaries

Untouched populations stay under the existing owner custody and release rules.
The Coordinator receives only the projections the owner approves for
disclosure. Candidate execution receives ordered Sources and permitted upstream
artifacts through the existing Evaluation projection. Hypotheses and answer
keys stay with the research and evaluation roles authorized to use them.

Expose the relevant controlled results to the Coordinator only after Q1
precommitment. Apply the same custody, projection and precommitment checks to
partial status responses, which may contain scores and per-Case diagnostics.

### Rationale

The v3 Research Architect established a precedent for staged development
findings. The v4 Workbench inspection and v5 Case and Evaluation result
interfaces provide existing views for drill-down. These sources retain the
lineage needed to judge whether a historical experiment informs the current
question.
[V3 commissioning](../workflows/benchmark-v3-packets.md#research-architect-commissioning) ·
[V4 inspection workflow](../workflows/benchmark-v4.md) ·
[V5 workflow](https://github.com/alistairkung/private-client-graph/blob/505e878752c01751f2a376f4d9ea246c114a930a/docs/workflows/benchmark-v5.md) ·
[V5 evaluation status](https://github.com/alistairkung/private-client-graph/blob/505e878752c01751f2a376f4d9ea246c114a930a/private_client_graph/research/benchmark_v5/evaluation.py#L310-L321)

## Q3 · Hypothesis generation and prioritization

One capable frontier reasoning model generates, critically challenges and
qualitatively prioritizes hypotheses. It derives adversarial axes from the
research objective, the available evidence and its reasoning about Agent
Design mechanisms.

### Hypothesis record

Each viable hypothesis records:

- The architectural mechanism and its supporting observations.
- The predicted outcome and primary metric.
- Plausible rival explanations and the experimental contrast that could
  distinguish them.
- The observations that would disconfirm the hypothesis.

Check feasibility against registered Agent Design eligibility, Case Generation,
Evaluation and the available resource envelope. Retain the shortlist and the
reasons for selecting, deferring or rejecting proposals. An empty shortlist is
valid when no scientifically meaningful experiment is currently feasible.

### Prioritization

Rank proposals by expected decision value and marginal information gain. Judge
what the plausible outcomes would resolve, including what a refutation would
teach, and what each test adds to the other proposals. Explain the ranking
qualitatively from the evidence and trade-offs for this study.

### Rationale

The v3 Research Architect ranked proposals by marginal scientific value and
looked for shortcuts. In Family B, a first-contact heuristic reproduced the
expected graph change. An explicit rival explanation helps the Coordinator
choose a contrast that can distinguish documentary reasoning from such a
shortcut. Case Generation already accepts a compact hypothesis for
commissioning. The study record retains the additional reasoning and ranking.
[V3 Research Architect prompt](../../benchmark_v3/instructions/research-architect-v1.md) ·
[Family B findings](../../benchmark_v3/planning/INITIAL-DEVELOPMENT-FINDINGS.md) ·
[V5 hypothesis contract](https://github.com/alistairkung/private-client-graph/blob/5231a699eadcb94acc02a68538e2f1949635646a/private_client_graph/research/benchmark_v5/contracts.py#L30-L34)
