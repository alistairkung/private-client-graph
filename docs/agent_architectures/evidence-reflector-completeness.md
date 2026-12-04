# Parallel Discovery + Reflector + Evidence Completeness

## Experimental status

Evidence Completeness remains a selectable experimental Agent Design. The full matched Benchmark v4 comparison preserved all 49 published parent graphs, 342 original Evidence attachments and seven flags. It published 112 additions and completed zero new exact-only formal proofs. The blinded review found 81 materially complementary additions (72.3%, below the 90% threshold) and two materially misleading excerpts. The original progression verdict was **failed** and still applies.

The [canonical supplementary semantic evaluation](../../research/results/benchmark-v4-semantic-reliability/supplementary-results.md) found positive proof and coverage effects on the same retained Runs. The fresh judge replication again found one additional scored proof in each arm at the lower endpoint, with the conservative arm 2 proof delta including zero. These scores and the documentary quality verdict measure different outcomes.

## Implementation specification

The runnable control is **Parallel Discovery + Reflector**, Exact-Edge v2. The treatment uses a verified, published Reflector Run. It replays the parent through its original contracts and binds its plan, ordered Sources, canonical states, reflected decisions and child request hashes. Evidence Recovery is a separate experiment. Its retained assessment showed working search and two justified flag clearings with zero additive Evidence and zero change to graph scores. The full matched comparison retained 49 published graphs and 342 original attachments. All five proposed additions duplicated existing attachments. Rhea Alder and T000 show why retrieval and the subsequent decision to attach Evidence need separate measurements. These development diagnostics motivate the coverage and selection hypotheses.

### Evidence context

The default **Shared Source search** configuration makes one JSON-mode planning call per selected published nonempty Condition. The planner sees every retained relationship, its existing Evidence, relevant unresolved decisions, and the ordered Source IDs. Source bodies are available to the shared scanner. The planner can nominate up to eight distinct existing relationships per Condition, with one specific missing material fact and up to eight typed, literal hints each. This prioritisation limit is separate from eligibility. Unflagged and already well-supported relationships are eligible.

Reuse the scanner from Evidence Recovery exactly as implemented. Its deterministic rankings, partial document-reference matches, ordered Source hashes, exact spans, context, coverage and omission counts are retained. It returns at most 12 passages per relationship, at most three per Source and at most 960 characters per passage. Run one conditional selection call when a valid plan returns any passages across its queries. A valid empty plan or zero-match search preserves the parent without selection. The selector sees the original scoped graph and Evidence, missing facts, hints, exact returned passages and coverage. Each proposed addition must match a passage retrieved for the exact relationship and Source as well as the full frozen Source. There is no second search cycle.

The separately configurable **Full frozen Sources** mode retains the full-context implementation. A single JSON-mode call receives the complete ordered Source collection, directed relationships, graph-local IDs, entities, existing Evidence and unresolved Reflector decisions for one eligible Condition. The model may select any valid exact quotation from a frozen Source. It uses the same additive validator and publication boundary. The pilot and proposed full comparison use Shared Source search. A matched comparison of context modes would require its own approval.

Both modes receive applicable ontology and interpretation guidance. The model packets exclude benchmark answers, proof alternatives, reference quotations, evaluation labels, prior diagnostic reports and panel selection rationale. Unavailable and empty graphs pass through. A predeclared optional subset bounds the pilot while retaining all 35 observations in each Run.

The versioned response contains at most 48 additions with relationship ID, Source ID, verbatim quotation and a concise material-fact explanation. A valid empty response publishes the parent. Suppress and record exact duplicate relationship–Source–quotation triples. After response schema validation, the current [publication policy](evidence-completeness-publication-refinement.md) rejects independently invalid proposals and records the reasons. Publish the remaining additions atomically. Malformed responses, provider failures, uncertain reservations, exceeded envelopes and construction failures preserve the parent. Mechanical verification establishes attribution and exactness. Documentary relevance and qualification remain model responsibilities subject to independent review. Reuse the canonical constructor and verify unchanged entities, directed relationship identities, original Evidence and exact unresolved Reflector decisions. Additions can support an unresolved flagged edge while the flag remains intact.

The shared Workbench Run planner and receipt ledger bind up to two attempts per selected published nonempty graph with Shared Source search and one with Full frozen Sources. Retain distinct planning and selection requests, verified receipts, conditional request hashes, exact search records, dispositions and publication diagnostics. Use 65,536 input and 6,144 output tokens as initial ceilings, DeepSeek Flash with thinking disabled, and the existing peak-rate methodology. The planner and full-context requests are checked before freezing. Conditional selection is checked before dispatch and retains the parent on envelope overflow. No additional Discovery, Reflector, Recovery or semantic evidence calls are included.

## Evaluation plan

Predeclare a six-Condition feasibility panel across the two retained Exact-Edge v2 arms. Include sparse and substantial existing Evidence, complementary Multi-Source material, unresolved flags, and a no-addition case. Keep the panel rationale in evaluation custody. Require all engineering invariants, at least five schema-valid plans out of six, at least 80% schema-valid attempted selections, and at least one published addition a reviewer finds materially useful. A valid empty plan counts toward planner conformance. A zero-match plan remains visible in the retrieval denominator. Review all published additions against the exact relationship, existing attachments and full frozen Sources, including applicable qualifications.

For the full run, select every available nonempty parent Condition. Retain all 35 observations in each arm and score all 34 originally qualified Conditions, with U8 reported separately. The five existing metrics use exact-only Evidence first. Any compatible semantic assessment requires separate authorization. Keep Qualified Graph F1, graph confusion counts and availability identical. Predeclare a practical improvement of at least two additional completed formal proof targets across both arms (at least one per arm), with ≥90% materially relevant published additions in a blinded full-Source review and zero material misleading omissions. Two proof completions exceed a single quotation or Condition anecdote at this workload and cost. Report per-Condition proof gains and remaining gaps, duplicates, rejected proposals, publication outcomes, exact original Evidence and flags, model usage and cost. The benchmark remains a development diagnostic on the retained population.

### Approval and review

Freeze the selected parent commitments, model configuration, request digests, conditional derivation, worst-case cost and approval state offline before dispatch. At the verified DeepSeek Flash peak rates of US$0.30 per million uncached input tokens and US$1.20 per million output tokens, each bounded attempt reserves an estimated US$0.0270336. Six eligible pilot Conditions allow up to 12 attempts at US$0.3244032. The available matched roster has 49 eligible Conditions out of 70, including U8 where available. With Shared Source search this yields up to 98 attempts at a planning estimate of US$2.6492928. Both ceilings assume every conditional attempt is used and all input is uncached.

For each published proposal, give an independent reviewer the exact retained relationship, pre-treatment Evidence, attributed quotation, and complete frozen Sources. Hide the model's explanation and benchmark reference while the reviewer records whether the quotation adds a material fact, repeats existing support, is unrelated, or is misleading through omitted qualifications. Record the Source offsets and a short rationale. Then reveal the model explanation and compare it with the fixed review. Compute approved proof-route completion separately with the existing evaluator. Keep reviews outside application and model inputs. Review all published additions in both phases. For rejected proposals, audit the causes and sample the retained raw responses during feasibility. The feasibility pilot and full matched comparison have separate approval gates.

## Selector-only refinement

The first feasibility pilot published 30 exact additions. The blinded review
classified eight as materially complementary, 18 as redundant, three as
irrelevant and one as misleading. The version 2 Shared Source search selector
requires the explanation to identify what the existing attachments collectively
leave out. It also requires the quotation itself to preserve context needed for
an accurate standalone reading. The worked examples cover abstention and a
qualified addition. The version 1 prompt remains available for historical replay.

### Matched feasibility comparison

Reuse the five sealed selector inputs from the original pilot in retained order.
The original selection receipts supply the control. The revised selector uses the
same user messages, settings and response schema, with the revised system message.
The condition with an empty search plan has no selector input. Use zero planner,
search, upstream or evidence-judge executions and zero retries. Provider-free
verification may replay the existing scanner to verify the sealed passages.
The benchmark scorer is outside the selection experiment.

Compare each response against its original Exact-Edge parent through the existing
quotation and additive-publishing checks. Retain response, receipt, publication
outcome, suppression and failures in the experiment artifacts. Review every
published attachment from both variants in a mixed order. Hide variant labels
and model explanations until the reviewer fixes the verdicts. Use the same four
documentary categories, full frozen Sources, exact relationship and original
Evidence as the feasibility pilot. Count both raw proposals and published
attachments. Match useful additions across variants by relationship and the
material fact or qualification they supply, allowing equivalent exact excerpts
and avoiding multiple counts of the same fact.

Progression requires all of the following:

- All five responses pass the existing schema and publication checks. Preserve
  every original relationship, Evidence attachment and flag.
- Zero misleading published additions across the five selector inputs.
- Retain at least seven of the eight useful baseline relationship and fact or
  qualification pairs. Newly recovered facts are reported separately.
- At most nine redundant and one irrelevant published additions. Materially useful
  additions must account for at least half of published additions.

The comparison is a development diagnostic on the retained inputs. Execution
requires explicit approval of its frozen packet. A full Benchmark v4 Run
requires a passing comparison and separate authorization.
