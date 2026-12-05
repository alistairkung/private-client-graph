# PCG methodology figures

| Figure | Editable | High-resolution previews |
| --- | --- | --- |
| Human-directed eval-driven development | [SVG](methodology-loop.svg) | [PNG](methodology-loop.png) · [WebP](methodology-loop.webp) |
| Autonomous architecture research (RSI) | [SVG](autonomous-architecture-research.svg) | [PNG](autonomous-architecture-research.png) · [WebP](autonomous-architecture-research.webp) |
| Goal-Driven Autonomous Benchmark Authoring (Benchmark v5) | [SVG](autonomous-benchmark-authoring.svg) | [PNG](autonomous-benchmark-authoring.png) · [WebP](autonomous-benchmark-authoring.webp) |
| Integrated future state | [SVG](integrated-future-state.svg) | [PNG](integrated-future-state.png) · [WebP](integrated-future-state.webp) |
| Joint documentary proof | [SVG](multi-source-proof.svg) | [PNG](multi-source-proof.png) · [WebP](multi-source-proof.webp) |
| Benchmark v4 population | [SVG](benchmark-population.svg) | [PNG](benchmark-population.png) · [WebP](benchmark-population.webp) |
| Poster Case generation, v5 five-seat profile | [SVG](multi-agent-case-generation.svg) | [PNG](multi-agent-case-generation.png) · [WebP](multi-agent-case-generation.webp) |
| Standalone agent key for the v5 diagram | [SVG](multi-agent-case-generation-key.svg) | [PNG](multi-agent-case-generation-key.png) · [WebP](multi-agent-case-generation-key.webp) |
| Historical qualification, v3 method inherited by v4 | [SVG](independent-qualification.svg) | [PNG](independent-qualification.png) · [WebP](independent-qualification.webp) |

Figure titles and subtitles are supplied by the poster layout. Use the **Benchmark v5 Case generation** diagram and its standalone **Agent key** on the poster. Place and resize the two transparent SVGs independently. The v3/v4 figure documents historical qualification.

## Captions

**Integrated future state.** [Proposed academic caption](integrated-future-state-caption.md)

**Goal-Driven Autonomous Benchmark Authoring.** [Separate academic caption and experimental scope](autonomous-benchmark-authoring-caption.md) · [FTEC pattern mapping](FTEC-PATTERN-MAPPING.md#autonomous-benchmark-authoring)

**Methodology loop.** PCG applies the eval-driven development approach described by LangChain to evidence-grounded graph research. Researchers define success, independently qualify the documentary Cases, freeze the benchmark and run a baseline before changing the architecture. They compare the candidate with its control on the same frozen benchmark and use quality, cost and latency to decide which intervention to try next. In Reflection, researchers hypothesize how the system could fail. Adversarial testing turns those hypotheses into targeted documentary Cases and negative controls for later benchmark versions. This human-directed loop provided the basis for later automation experiments. Independent generalization requires a separate held-out population. [LangChain’s description of eval-driven development](https://www.langchain.com/blog/what-is-eval-driven-development) · [Controlled comparisons and sealed evaluation](../../../../benchmark_v3/EVALUATION-PROTOCOL-v1.md#4-controlled-comparisons-and-sealed-evaluation) · [Matched research closeout](../../../../docs/agent_architectures/retrieval-benchmark-v4-closeout.md) · [Adversarial audit and masked checks](../../../../docs/workflows/benchmark-v3-packets.md#lock-annotate-and-revise) · [FTEC pattern mapping](FTEC-PATTERN-MAPPING.md)

**Autonomous architecture research.** The owner-configured research mandate binds the grant limits, access policy and standing scientific requirements. Agents can propose round-level success criteria within that mandate. Trusted infrastructure enforces the owner and round commitments. The Improver harness groups the trusted research team. Its Research Analyst and Intervention Designer provide advisory findings and proposals. The Coordinator owns the research direction and experimental commitment. OpenCode edits a candidate checkout in Development Docker. Independent admission checks the sealed candidate before protected execution. The Evaluation harness groups protected execution and Canonical Evaluation. The incumbent and candidate run in separate Docker environments. Canonical Evaluation compares their outputs against the same frozen benchmark outside those containers and returns empirical results to the team. A verified incumbent run can be reused when its commitments match. Progress-aware execution, bounded recovery and trusted validation support the workflow throughout. [Owner grant](../../../../private_client_graph/research/coordinator/authority.py) · [File and edit scope](../../../../private_client_graph/rsi/scope.py) · [Authorized evidence](../../../../private_client_graph/research/coordinator/rsi_team_evidence.py) · [Permitted tools](../../../../private_client_graph/research/coordinator/rsi_team.py) · [Outcome and guardrail commitments](../../../../private_client_graph/research/coordinator/contracts.py) · [Promotion rules](../../../../private_client_graph/research/coordinator/rsi_rounds.py) · [Role authority](../../../../docs/workflows/rsi-specialized-research-checkpoint.md#role-authority) · [Editable Docker checkout](../../../../private_client_graph/rsi/implementation.py) · [Trusted admission](../../../../private_client_graph/research/coordinator/rsi_implementation.py) · [Protected execution](../../../../private_client_graph/rsi/execution.py) · [Canonical comparison](../../../../private_client_graph/research/coordinator/rsi_live_fixed.py)

**Retained RSI outcomes.** The diagram shows the implemented components and their intended iterative handoff. Round 2 independently refuted the bundled treatment in a matched development evaluation. The later live team recovered an analytical handoff and selected an evidence-informed follow-on proposal. A threshold mismatch left that proposal advisory. A further evaluated iteration and demonstrated architectural improvement remain outstanding. [Protected Round 2 trajectory](../../data/v5_rsi_trajectory.csv) · Live handoff recovery and selection (`runs/rsi-team-handoff-recovery/79cb1d49d886939743a8f77510119d5ac4e45542/live-handoff-recovery-report.md`, owner custody)

**Multi-Source proof.** In B1, the relayed family statement gives the parentage claim and the attendance record identifies its speaker by the same conversation reference, DP-7316. The displayed excerpts show parts of the two full approved quotations. The three attachment states are illustrative. All recover the correct edge. Only the complete route clears the incomplete-proof penalty. [Case B research catalogue](../../../../benchmark_v3/RESEARCH-CATALOGUE.md#b--attribution-of-a-relayed-family-statement) · [Full approved quotations and commitments](reference.json) · [Evidence-Adjusted F1](../../../../docs/evaluation-methodology.md#evidence-adjusted-f1)

**Benchmark population.** The 30 Multi-Source targets are part of the 71 formal proof targets within the 113 expected relationship instances. Matched architecture comparisons reuse the same qualified population. The separate 65-Source U8 challenge supplies a graph and citation-overlap diagnostic outside formal proof scoring. [Admission register](../../../../benchmark_v3/admissions/2026-11-24.md) · [Evaluation methodology](../../../../docs/evaluation-methodology.md#benchmark-population-and-execution)

**Independent qualification (v3 method inherited by v4).** The Matter Designer, Source Authors and Realism Reviewer prepare the documentary case. For each Condition, two blind readers independently derive relationship claims and Evidence from identical locked Sources. One Adjudicator reconciles their readings against the documents, an Adversarial Auditor checks the proof and controls, and the owner admits the audited reference. [Role boundaries](../../../../docs/workflows/benchmark-v3-packets.md#role-boundaries) · [Lock, annotate and revise](../../../../docs/workflows/benchmark-v3-packets.md#lock-annotate-and-revise) · [Owner admission record](../../../../benchmark_v3/admissions/2026-11-24.md)

**Multi-agent Case generation (v5 five-seat development profile).** The Matter Designer and Source Authors produce a frozen bundle for five blind reviewers. The 2–2–1 panel spans three model families. At least three affirmative reviewer votes make a relationship proposition eligible for independent Evidence adjudication. The figure shows a single Evidence Adjudicator role after the vote. That role evaluates documentary support and sufficient proof routes. Enabled profiles also plan a targeted Source search, and a Dispute Reviewer triages remaining issues when needed. Deterministic admission checks precede publication of the qualified ground truth. Cases with unresolved material disputes stay diagnostic. [V5 role and vote design](../../../../docs/design/benchmark-v5.md#2-workflow-topology-and-responsibilities) · [Vote and adjudication code](../../../../private_client_graph/research/benchmark_v5/qualification.py) · [Search, adjudication and triage implementation](../../../../private_client_graph/research/benchmark_v5/workflow.py)

## Reviewer counts and voting

| Research scope | Blind readings and decision rule |
| --- | --- |
| Original v3 cohort inherited by v4 | Two blind readers and one condition-local adjudicator. The B/C record's five adjudications covered five Conditions across two histories. The provisional key came from documentary reconciliation of both readings. [Role budget](../../../../docs/workflows/benchmark-v3-batches.md#plan-and-commission) · [B/C record](../../../../benchmark_v3/families_b_c_isolation.md) · [Condition roster](../../../../benchmark_v3/admissions/2026-11-24.md) |
| Separate Benchmark v4 U8 challenge | Ten blind AI readers voted on propositions. At least six affirmative votes were required, followed by separate Source-body evidence review. U8 has zero formal proof targets. [U8 method](../../../../docs/workflows/benchmark-v4.md#reference-methodology) |
| Later v5 five-seat development profile | At least three of five blind reviewer votes screen propositions before separate adjudication of claims and proof. The retained tool-execution pilot logged five accepted review slots, one search plan, one Evidence adjudication and one dispute review for its admitted exploratory Matter. That Matter had zero qualified edges and proof targets. A later retained completion-cost Case with the same panel split reached 17 formal targets. Tool-execution pilot report (`runs/v5-tool-execution-feasibility-2026-12-03/scientific-report.md`, owner custody) · Later retained development report (`runs/v5-exploratory-completion-cost-proposal/verified-experiment-report.json`, owner custody) |

## Lecture alignment and abstraction

The local FTEC5660 *Introduction* slides establish **Planning**, **Tool Use (Function Calling)**, **Knowledge Retrieval**, **Multi-Agent Collaboration**, **Reflection** and **Evaluation and Monitoring** on PDF page 5. Pages 6–9 illustrate outcome feedback, distinguish RAG from model-directed action and show coordinated role specialization. *Prompt Chaining* names **evaluator–optimizer** specifically for repeated generation and critique on PDF page 12, shows role-specific handoffs on pages 4 and 10, and pairs quality with latency and cost on page 15. *Routing*, PDF pages 2–3, treats next-step selection as distinct from a predefined sequence. The figures use the lecture's selective roles, legible handoffs and explicit return arrows in an original shared visual language.

| Figure | Lecture connection | Detail moved out of the artwork |
| --- | --- | --- |
| Methodology | **Evaluator–optimizer**, **Reflection**, **Planning**, and **Evaluation and Monitoring**. Researchers use adversarial testing to probe suspected failure modes. | Run plans, upstream replays, endpoint matching, evidence-judging mechanics and receipt accounting. |
| Multi-Source proof | **Evaluation and Monitoring** applied to documentary sufficiency. Joint support is a reasoning problem that the benchmark measures. | Internal Source IDs, administrative metadata, full quotation spans and per-target metric breakdowns. |
| Population | The measurement scope for **Evaluation and Monitoring**. The cohort and its proof subsets are research design. | Arm-by-arm repetition, combined-roster totals and historical diagnostic details. |
| Case generation and qualification | **Multi-Agent Collaboration** through separate design, authoring, blind reading and adjudication. The v5 vote gate screens propositions before Evidence adjudication. | Technical preflight, remediation loops and the separate U8 voting flow. |

Keep **Tool Use (Function Calling)** for implemented model-selected tools in the automation diagrams and **Knowledge Retrieval** for actual RAG or search components in the architecture figures. The documentary proof inset shows what constitutes support. The population inset shows what is measured. [Poster-wide FTEC pattern mapping](FTEC-PATTERN-MAPPING.md)

## Verified population

| Scope | Histories or Matters | Conditions or inputs per arm | Expected relationships | Formal proof targets | Multi-Source targets |
| --- | ---: | ---: | ---: | ---: | ---: |
| Originally qualified development cohort | 19 | 34 | 113 | 71 | 30 |
| U8 challenge with 65 Sources | 1 | 1 | 6 | 0 | 0 |
| Combined roster | 20 | 35 | 119 | 71, qualified scope | 30, qualified scope |

A relationship can recur in several Conditions of one history. Each occurrence counts within its Condition. Arm A and Arm B reuse the same roster, and a downstream treatment is compared with its own arm's control. The consolidated baseline matrix has two Runs per Agent Design. For retained-stage comparisons such as reconciliation, the control and treatment within each arm can share that arm's verified upstream outputs. [Frozen workload loader](../../../../private_client_graph/research/benchmark_v4.py) · [Paired retrieval design](../../../../docs/agent_architectures/dense-vector-hybrid-reconciliation.md)

U8 tests one large Matter. Its original qualification stopped on an unresolved title-dependent proof issue. The later panel unanimously supported six propositions and a separate Source-body review confirmed all six. Four rejected propositions supply no true-negative denominator. The panel's agreement can reflect shared model biases, and the consensus reference carries lower assurance than the originally qualified cohort. The single U8 observation cannot identify a Source-count effect or establish performance on large Matters generally. [U8 reference method](../../../../docs/workflows/benchmark-v4.md#reference-methodology)

## Canonical metrics

Within each Condition, exact edge matching uses canonical endpoint names and the relationship type. Directed relationships preserve their direction. Symmetric relationships use canonical endpoint order. A true positive (TP) is a recovered expected edge. A false positive (FP) is an extra predicted edge. A false negative (FN) is an expected edge missing from the prediction. The scorer pools the counts across planned Conditions before dividing. An unavailable graph contributes all its expected edges as false negatives. A zero graph-score denominator yields zero. [Relationship scorer](../../../../private_client_graph/evaluation.py) · [Benchmark v4 graph scoring](../../../../private_client_graph/research/benchmark_v4_scoring.py) · [Metric definitions](../../../../docs/evaluation-methodology.md#metric-definitions)

| Metric | Definition for the qualified cohort |
| --- | --- |
| Graph F1 | $2TP/(2TP+FP+FN)$, pooled over 34 Conditions. Precision is $TP/(TP+FP)$ and recall is $TP/(TP+FN)$. |
| Evidence-Adjusted F1 | Qualified Graph F1 with $\alpha U$ added to its denominator. |
| Evidence Support | Count of formal targets with at least one credited proof member, divided by 71. |
| Proof Completion | Count of formal targets with all required members of at least one approved route credited, divided by 71. |
| Multi-Source Evidence Coverage | Mean of the best approved route's credited-member fraction across the 30 targets for which every approved route requires multiple Sources. Missing targets contribute zero. |

$$
\mathrm{Evidence\text{-}Adjusted\ F1}
  = \frac{2TP}{2TP+FP+FN+\alpha U},
\qquad
\alpha = \frac{71}{113}.
$$

$U$ counts recovered formal targets with no complete approved route under the reported evidence state. A recovered target with zero credited members and a recovered target with an incomplete route each add one to $U$. Missing relationships already contribute false negatives. The 42 edges without formal routes enter graph scoring only. The weight is a fixed convention reflecting annotation coverage. [Canonical evidence aggregation and weight](../../../../private_client_graph/research/semantic_evidence/reporting.py) · [Evidence-Adjusted F1 methodology](../../../../docs/evaluation-methodology.md#evidence-adjusted-f1)

A proof member is a verified Source–quotation pair attributed to the correct edge. Exact credit requires the same Source ID and quotation text. The model judge can grant equivalent credit to eligible same-Source attachments using bounded context. Credit is binary per member, and each approved route is checked independently. A partially equivalent quotation earns zero for that member. Partial *route* coverage remains possible when some other members earn credit. [Exact and semantic matching](../../../../docs/evaluation-methodology.md#how-the-evidence-matcher-works) · [Evidence matcher implementation](../../../../private_client_graph/research/semantic_evidence/judging.py)

## Interpretation

These are development-driven Cases with independent reference review. Claims about generalisation require a separate, independently held-out population. The frozen key defines the supported relationship vocabulary, documentary scope and approved routes. A materially relevant quotation outside the matching scope can remain uncredited. B1 tests attribution under one fictional desk convention, and documentary completeness can cue the contrast. The displayed B1 variants are hypothetical attachment states scored against the verified reference. [Evaluation Protocol v1](../../../../benchmark_v3/EVALUATION-PROTOCOL-v1.md) · [Case B research catalogue](../../../../benchmark_v3/RESEARCH-CATALOGUE.md#b--attribution-of-a-relayed-family-statement)

Semantic equivalence is model-assessed. Independent human validation would be required to establish judge accuracy. A failed or unresolved eligible judgment retains existing exact credit. Where the study reports conservative bounds, the upper endpoint credits unresolved eligible members that could still affect proof outcomes. These bounds describe unresolved score credit on the fixed roster. Use compatible evaluation contracts for evidence comparisons and retain warning and availability states. Report receipt-based provider economics separately from elapsed-time measurements and distinguish inherited effects, incremental stages and unknown usage. [Evaluation interpretation limits](../../../../docs/evaluation-methodology.md#interpretation-limits) · [Bounds implementation](../../../../private_client_graph/research/semantic_evidence/reporting.py) · [Operational accounting and timing](../../../../docs/agent_architectures/dense-vector-hybrid-reconciliation.md#q5--local-overhead-index-reuse-and-provider-cost)

## Reproduce and audit

From this directory, generate the SVGs with Python 3.11 or newer. Install CairoSVG 2.8.2 and system Cairo to render 3× previews at each figure’s native proportions. WebP export also uses Pillow. On macOS with Homebrew Cairo, add `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` if the dynamic loader cannot locate it. Text, arrows and shapes remain native SVG elements. Use the SVGs for poster layout and choose the diagram and key widths independently.

```sh
python3 draw_methodology.py
python3 draw_methodology.py --png --webp
```

The generator reads [reference.json](reference.json), which records the verified population and two full approved B1 quotations. The artwork selects short verbatim lines from those quotations. To compare the figure inputs with the original frozen Source array, documentary key and sealed architecture matrix, run from the repository root with existing custody available.

```sh
PYTHONPATH=. uv run python research/poster/diagrams/methodology/verify_reference.py \
  --custody "$PCG_BENCHMARK_V4_CUSTODY" \
  --matrix runs/benchmark-v4-architecture-baseline/preapproval-v1
```
