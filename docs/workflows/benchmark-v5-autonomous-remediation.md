# Benchmark v5 autonomous remediation

## Audit

Case Generation already checkpoints the Matter graph. Its provider boundary previously delivered a single artifact per role invocation. Authors and readers could preauthorize one delivery or syntax retry with the same packet. The retry shared the normal ledger but did not explain why the first artifact failed. A validation exception then unwound the current graph node. Initial attempt receipts survived, but there was no stage-level corrective decision or accepted derivative. The evidence and triage checks ran separately after output parsing. A documentary repair could only begin after triangulated defect evidence and a valid triage artifact.

The [original feasibility campaign](benchmark-v5-output-reliability.md) exposed schema echoes, wrapped author responses, Markdown with additional prose, truncated reviewer replies, and substantive duplicate positions. The seven-attempt stage probe validated all seven artifacts under its then-current output contract. The [fresh feasibility retest](benchmark-v5-reviewer-canonicalisation.md) stopped after 22 calls across two Matters. Each panel had four usable reviews under that contract. Compatible repeats can now be projected losslessly, while Source identifiers used as entities and incompatible positions still require separate handling. Modern output modes reduce formatting failures. They do not establish relationship identities or documentary sufficiency.

The retained Family E and F Codex authoring scripts used participant-local revision tickets, included the role's own prior draft and regenerated only affected material. Some tickets protected answer-key wording explicitly. That technique belongs to authorized documentary construction and cannot be exposed to blind reference readers. The useful precedents for V5 are narrow scope, retaining the original, exact Source commitments, budget preauthorization, and independent qualification after a documentary revision. [Historical construction and scope verification](benchmark-v3-batches.md#autonomous-documentary-repair)

## Versioned policy

Case protocol `pcg-v5-case-v5` can commit `pcg-v5-remediation-v1` in `limits.remediation`. Select stages explicitly, and separately enable `reviewer_reconsideration` if authorized. The policy allows one corrective provider attempt per selected slot per Source revision. An exact representation fix uses no provider attempt. Legacy output retries and the remediation policy are mutually exclusive.

| Failure or result | Permitted action |
| --- | --- |
| Exact JSON fence or exact object-mode wrapper | Unwrap deterministically when the entire result fits the known representation and the original artifact validator accepts the extracted object. Trailing prose, duplicate JSON keys and length stops are never silently stripped or healed. |
| Invalid schema or reported length stop | The same role may explain the defect and resubmit once under the committed schema and original input. Format changes must preserve independently parseable review opinions, rulings and dispositions where present. Pre-freeze design schema defects, including invalid planning constraints, may be replanned within the original brief. |
| Invalid quotation against a frozen Source | The same role may supply an exact citation. Code allows edits only at the diagnosed citation locations and keeps known Source IDs fixed. The full validator rechecks the result. Under this opt-in policy invalid proposed reviewer citations enter remediation before the vote. |
| Compatible repeated opinions | Apply the normal V5 reviewer canonicalisation, retaining the complete raw response and independent routes. This is a successful initial artifact and does not trigger paid remediation. |
| Invalid Source ID at an endpoint or conflicting position or timing | Only a preauthorized reviewer reconsideration can address this. The same seat explains its new assessment over the original frozen Sources. Unrelated opinions and existing concerns must survive. A replacement for a Source ID must be named in a frozen Source body, keep the known counterpart and predicate, and stay within the affected observation scope. One correction can address several diagnosed groups in the same seat. A faulty identity that cannot be restored can be recorded as an explicit unresolved observation. Two missing entity identities or inconsistent entity-type assignments remain diagnostic exclusions. |
| Valid uncertainty, objections, or insufficient Evidence | Preserve the valid artifact. Existing adjudication and triage decide whether the outcome is diagnostic or admissible. These findings do not initiate remediation. |
| Definitive connection failure | A selected stage can reconnect once with the same committed packet and a new reservation. An uncertain or sealed attempt is never reissued. Other provider failures are terminal for the attempt. |
| Integrity, provider authority, cancellation, prohibited action or exhausted limits | Stop new work at the boundary. An unauthorized change cannot pass as a corrected artifact. |

## Operation and custody

Each selected slot uses a bounded LangGraph task with initial validation, an authorization decision, and an optional corrective validation node. It uses the original role and route for a single response containing reflection, proposed action and corrected artifact. No dedicated model role is required. The correction input includes only the original packet, the role's own response, and structured validator diagnostics. The action-specific scope checks and original validators are authoritative.

The outer Case Graph retains its durable checkpoints. The task graph reconstructs its route from the immutable journal. A crash after a reservation can reuse a sealed observation, and an unresolved reservation causes explicit termination. The journal retains original and corrective requests, raw responses, policy decisions, artifact derivatives, and terminal dispositions. Deterministic replay verifies the same decisions, artifact contents and accounting. Selected stages run in an ordered Case execution so a detected hard stop prevents another slot from starting. Independent cases remain concurrent. A scientific failure in one reviewer seat can still leave diagnostics from the remaining seats, but no incomplete panel enters adjudication.

Initial readiness reserves the worst-case correction path for selected stages and any permitted documentary revision. Every corrective provider attempt uses the existing receipt, budget and authorization ledger. The original token ceiling is unchanged. If the corrective packet cannot fit its committed input envelope, execution stops before a provider attempt is reserved. The preexisting independently cited defect gate is the only way to change frozen Sources.

## Provider-free validation and live design

Provider-free tests exercise the complete Case Graph and replay through admission and diagnostic termination. They cover a missing author body, exact unwrapping, duplicate and conflicting opinions, invalid endpoints, length stops, bad quotations, scope violations, an interrupted corrective call and valid uncertainty. The reviewer-only probe isolates the costly remaining risk without generating another Matter.

A routing-only replay of the ten retained fresh reviews yielded six initially valid artifacts, two objective quotation defects, and two sets of Source-ID endpoint defects eligible for reconsideration. No new reviewer judgments were simulated.

The live plan uses two complete fresh blind panels over the existing frozen feasibility Matters. Each of the five original route commitments is reused in each panel. Preauthorize reviewer reconsideration and at most one corrective attempt per seat. The probe reports initial validity, successful corrections, action counts, incremental reservations, reported spend and provider latency, reviewer-task completion and offline replay. Retain any unresolved disagreements and invalid artifacts for scientific diagnosis. The stage probe ends at reviewer validation. Full Case completion and admission are exercised by the provider-free workflow tests. A subsequent adjudication or admission experiment would require a separate commitment.

The maximum is **20 attempts and USD 2.211840**. Ten original reviewer slots plus up to ten authorized corrections each reserve USD 0.110592. There is no design, authoring, Evidence adjudication, triage, or documentary repair in this live plan. Provision a new owner-only ledger only after separate authorization.

```sh
uv run --locked --offline --no-sync python -m private_client_graph.research.benchmark_v5.output_probe \
  prepare /path/to/frozen-feasibility-retest /path/to/new/private-probe-root/remediation-plan.json \
  --study reviewer-remediation
```

Use the retained-plan [stage probe execution and replay interface](benchmark-v5-output-reliability.md#stage-only-follow-up) after approval of the exact digest. Report successful reviewer-task remediation separately from panel agreement and from scientific qualification.
