# Benchmark v5 retained Evidence continuation

This development diagnostic begins at Evidence adjudication. It verifies the original exploratory Case and its diagnostic continuation, reuses the five completed blind reviews and the exact verified Source search payload, and binds the resulting Evidence input to a new plan. No Matter, review, search request, portfolio admission or snapshot is created. The first two executions and their dispositions remain authoritative under their original contracts.

## Retained failure

All four requests used `google/gemini-3.8-flash` on `google-ai-studio`, with 32,768 input tokens, 4,096 maximum completion tokens and no explicit reasoning control. They returned normalized `length`, native `MAX_TOKENS` and incomplete JSON. The initial request put the `Adjudication` schema in the prompt under JSON object mode. The corrective calls used native JSON Schema for the agent-turn envelope, which asked for a reflection and a typed action. Those calls inherited the same output limit.

| Retained adjudication request | Response format | Completion tokens | Reasoning tokens | Other completion tokens |
| --- | --- | ---: | ---: | ---: |
| Initial | JSON object | 4,092 | 3,932 | 160 |
| Correction 1 | Native agent-turn schema | 4,082 | 3,929 | 153 |
| Correction 2 | Native agent-turn schema | 4,082 | 3,928 | 154 |
| Correction 3 | Native agent-turn schema | 4,082 | 3,931 | 151 |

## Versioned resource policy

`pcg-v5-evidence-resources-v1` keeps the original Google AI Studio route, requires supported parameters, disables fallback and response healing, and sends explicit OpenRouter reasoning effort `low`. Google lists low, medium and high for Gemini 3.8 Flash. OpenRouter maps effort to Google's thinking level. Low is a relative setting with no guaranteed token count. The standard endpoint advertises native structured output, a 65,536 completion limit and a 1,048,576 context limit. OpenRouter lists USD 0.75 per million input and USD 3.75 per million completion and internal reasoning tokens for this standard endpoint. The reservation keeps the existing higher price ceilings. These are catalog and request-contract checks. The new wire combination has provider-free coverage and awaits its first authorized live execution. [OpenRouter endpoint metadata](https://openrouter.ai/api/v1/models/google/gemini-3.8-flash/endpoints) · [OpenRouter reasoning mapping](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens#google-gemini-3-models-with-thinking-levels) · [Google thinking levels](https://aistudio.google.com/docs/thinking#supported-models) · [OpenRouter native structured output](https://openrouter.ai/docs/guides/features/structured-outputs)

The provider receives the direct native `Adjudication` or `Triage` schema. The portable wire schema advertises the response shape. The original local schema, quotation verification, proof sufficiency and dispute rules remain authoritative. The runner escalates each stage once, exclusively after a provider length stop. Both requests in a stage use identical documentary inputs and reasoning effort. A non-truncation failure or exhaustion terminates the affected stage. Truncated rulings and unresolved issues remain in their retained failure records.

| Stage | Initial completion limit | Escalated limit | Maximum stage reservation |
| --- | ---: | ---: | ---: |
| Independent adjudication | 32,768 | 65,536 | USD 0.835584 |
| Dispute triage if warranted | 16,384 | 32,768 | USD 0.466944 |

The plan bounds **4 attempts**, **131,072 input tokens**, **147,456 completion tokens**, and **USD 1.302528** of reservations, with a proposed authorization ceiling of **USD 1.31**. It uses the original route's 90-second network timeout and a 45-minute dispatch window. Triage retains independent documentary evaluation and receives neither reviewer identities nor vote counts. The Evidence packet contains the frozen Sources, cutoff, ontology, majority propositions, supporting candidate routes and the retained search findings. It excludes commissioning intent and expected answers.

## Passage contributions in new Case grants

A new native Benchmark v5 Case grant can set
`qualification.adjudication_contract: pcg-v5-passage-contributions-v1`.
Each alternative then contains a `members` array of objects with a required
`citation` and `contribution`. The citation identifies the exact passage by
Source ID and verbatim quote. The contribution describes that passage's
material role in the route.

The Case runner projects the pairs into the canonical reference and applies the
existing qualification checks for exact quotes, inspected Sources, distinct
routes and complete Multi-Source proof. Invalid pairs fail validation before
they can produce a reference. The existing length-based escalation and attempt
ceilings apply. The native adjudicator must be independent of the designer,
author and review seats. Legacy reviewer diagnostic continuations require
their original adjudication contract. Archived grants replay from their
original runtime and retain their original qualification decisions.

## Preflight and verification

Use `python -m private_client_graph.research.benchmark_v5.evidence_continuation --history HISTORY --assessment PRIOR_DIAGNOSTIC prepare DONOR_ID CATALOG.json` from the reviewed checkout. The catalog is the unauthenticated OpenRouter endpoints response for the committed model. Preflight verifies the sealed original Case and derivative, including both the search response and its contribution to the retained request. The new execution accepts only its own approved plan digest and attempt cap under separate owner-only custody.

After exact-head CI and specific authorization, use the same module with `run NEW_ROOT PLAN.json REQUEST_KEY --approved-digest DIGEST --approval-reference REFERENCE` and the existing separate task ledger. Verify with `verify NEW_ROOT EVIDENCE_ID` without provider credentials. Keep the adjudication and triage receipts, resource decisions, qualification results and accounting for the new derivative.
