# Benchmark v5 reviewer canonicalisation

The frozen reviewer contract continues in Case protocol v5. See the [autonomous remediation policy](benchmark-v5-autonomous-remediation.md) for the optional correction path.

## Contract and replay

Case protocol `pcg-v5-case-v4` commits `pcg-v5-reviewer-v1` in its qualification profile. Raw reviewer observations remain in their provider receipts. The canonical review is a deterministic projection for the V5 vote, Evidence and dispute stages. Historical profiles without a reviewer commitment retain their serialized shape. Replay each historical execution using its retained revision. The U8 review contract and its strict one-opinion validator retain their existing behavior.

- Group by exact canonical endpoints and predicate. Reverse-order sibling and spouse opinions share a proposition. Directional predicates keep their existing orientation. Each valid reviewer contributes one position per canonical proposition.
- Repeated positions are compatible only when their timing assertions match exactly. Preserve every distinct rationale in order and use the lowest reported confidence when confidence varies. Keep complete Evidence routes separate, including the original citations and completeness claims. Repeated member sets with the same completeness claim collapse regardless of citation order.
- Reject a seat on conflicting positions or differing timing assertions for a canonical proposition. This is a conservative rule for free-text timing. It can exclude equivalent wording that deterministic validation cannot establish as equivalent.
- Relationship `source` and `target` are exact documentary entity labels. A frozen Source ID is reserved for a citation's `source_id`, including when the endpoint uses different casing. A label placed in inconsistent entity types within a single review is invalid. The validator assigns no aliases, strips no punctuation from names and infers no replacement entity. Reviewers disclose uncertain mappings in their unresolved observations. Contradictions that require interpreting narrative rationale remain a documentary qualification question.
- The full panel, threshold, blindness, exact quotation checks, proof sufficiency and admission gate continue to apply. Canonical review results are retained as part of new admitted references. The original ordered observations remain available independently in the request and response receipts.

## Counterfactual replay of retained replies

The following results apply the new reviewer contract to the original receipts without replaying downstream qualification. The historical feasibility dispositions, provider charges and receipts replayed unchanged from `45839cb7`.

| Population | Usable seats before | Usable seats under the new rule | Explanation |
| --- | ---: | ---: | --- |
| Fresh exploratory | 4/5 | 4/5 | The two compatible spouse observations from r1 produce one vote with both reasons and routes. The formerly accepted r5 used Source IDs as endpoints in all five observations. |
| Fresh hypothesis-driven | 4/5 | 4/5 | The r5 reply uses a trust deed ID where two different people are described in the rationales. The apparent duplicate also has differing timing. Recovering two intended edges would require an identity judgment. |
| Original hypothesis-driven | 0/5 | 0/5 | The two repeated trustee propositions include conflicting positions. The other three replies failed JSON validation. |
| Seven-attempt stage probe, review slots | 5/5 | 4/5 | The original format and uniqueness test passed. Under the additional namespace rule, r5 used a Source ID as an entity. |

No counterfactual recovers a full panel. The exploratory counterfactual has three exact-label propositions at the three-vote level among its four usable seats, compared with zero in the historical partial panel. Neither matrix is an admitted reference.

## Exploratory agreement diagnosis

The five documentary Sources address business valuation, a property transfer, a distribution proposal, a share-sale tax letter and cash-flow planning. The planning record describes a broader estate file. The frozen bundle supplies no operative trust deed or corporate appointment, and several letters refer to documents and transactions whose details were never supplied.

| Factor | Evidence from the retained Matter |
| --- | --- |
| Usable reference readings | Losing the r1 reply removed affirmative votes across several relationships. Retaining its compatible observations and excluding the Source-ID reply produces three exact parentage majorities in the partial counterfactual. Parentage still needs independent proof assessment. |
| Naming fragmentation | The provider replies split the same printed trust label on straight and curly apostrophes. With exact labels, the partial counterfactual has three propositions at the three-vote level. A diagnostic-only apostrophe normalization yields eight. Four affirmative votes for the unnamed spouse are split across three labels “Spouse”, “my spouse” and “Principal’s spouse”. Grouping those labels for sensitivity analysis yields nine threshold-level hypotheses. The production vote uses neither normalization. |
| Genuine documentary uncertainty | The corporate signature on a distribution memo suggests involvement without expressly recording appointment. The tax letter identifies a share purchaser without establishing who settled the employee trust or who benefits. The distribution memo names adult children as beneficiaries, while some exact family links and competing settlor inferences depend on context. A projected drawdown is a financial assumption, so it cannot establish entitlement by itself. |
| Documentary construction quality | Pronouns and role labels lack stable names in key places. The Source presented as a registered deed reads as an informal message about it and omits identifying signatures. The estate review leans on alleged amendments and transactional premises without supplying the operative records. These are plausible gaps in some real files, but the density of weak or generic identity anchors makes this bundle a poor diagnostic of agreement alone. |

Inspect the two independent blinded packets before inspecting the counterfactual vote details. They contain the original ordered frozen Sources, cutoff and relationship vocabulary. Human documentary inspection can distinguish realistic incompleteness from a construction defect. The new validation policy does not change the retained exclusions.

## Bounded correction and follow-up

Retain the existing opt-in ceiling of one extra attempt per author or reviewer slot for definitive output syntax, schema or pre-dispatch connection failures. The canonicalisation validator runs after that retry boundary. A Source-ID endpoint, incompatible timing or contested identity is therefore ineligible. A prospective formatting-only correction would need a committed representation with an independently checkable mapping that preserves all endpoint, timing, position and citation assertions. The observed Source-ID mistake provides no such mapping. Neither a correction pass nor a repeat solicitation is included in the following probe.

The follow-up sends new blind packets for both retained Matters to all five original model seats. Every request preserves its frozen Sources, cutoff, ontology and committed route. The updated reviewer prompt clarifies endpoint namespaces and consistent documentary labels. Keep earlier replies outside the new reviewers' context. The stage-only workflow retains all ten first attempts and their usage. It dispatches no authoring, Evidence adjudication, triage, admission or generation. Report valid full panels, duplicate-route consolidation, endpoint errors, raw vote agreement and provider-free replay. Full panels are required to compare agreement under the new execution contract. No qualification decision is inferred from the probe.

The ceiling is **10 attempts, zero retries and USD 1.105920**. Each reviewer attempt reserves USD 0.110592 under the committed 32,768 input and 8,192 output token limits. Use a new owner-only root, task ledger, execution key and fresh digest-bound approval.

```sh
uv run --locked --offline --no-sync python -m private_client_graph.research.benchmark_v5.output_probe \
  prepare /path/to/frozen-feasibility-retest /path/to/new/private-probe-root/plan.json \
  --study reviewer-canonicalisation
```

After separate authorization, follow the [stage-only execution and offline verification procedure](benchmark-v5-output-reliability.md#stage-only-follow-up) with the new root, plan digest and request key. The new stage probe derives its shared attempt cap from the approved ten-trial commitment.
