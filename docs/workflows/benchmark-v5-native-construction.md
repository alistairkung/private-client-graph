# Benchmark v5 native construction continuation

## Findings from the retained run

The construction audit saw the frozen Sources and dated briefs before any prior utility or qualification outcomes. All six completed calls fit the base input tier. The failures were in the response contract and tool selection.

| Retained response | Observation and disposition |
| --- | --- |
| Construction audit | A `type`/`object` wrapper hid the required top-level keys. The inner chronology observation had 1,024 characters against a 600-character limit. The response independently described both realism defects and provided one exact-cited finding for the recital. It mentioned the unfinished fields in a check, without submitting a separate cited finding for them. |
| Coordinator 2 | Selected `inspect` with no Source ID or offset. Its rationale asked to inspect proof and dispute records, which is a different tool. |
| Coordinator 3 | Returned only `{"type":"json_object"}`, with no action or rationale. |
| Coordinator 4 | Repeated the type-only response after generic rejection feedback. |
| Coordinator 5 | Successfully selected a retained proof by its artifact type and zero-based index. |
| Coordinator 6 | Wrapped an otherwise parseable stop inside `type`/`response`. The authorized coordinator exhausted its decision slots without submitting a valid independent verification request. |

## Committed route and tool contract

Use **GPT-5.5 on OpenRouter's OpenAI route** at high reasoning effort and up to **24,576 completion tokens per call**, including reasoning. This is the frontier route for the Matter Designer, retained construction audit and coordinator. The Designer and audit produce native structured artifacts. Coordinator turns request one native function per dispatch. The endpoint advertises native structured outputs, tools, required tool selection, reasoning, a 1,050,000-token context window and a 128,000-token output maximum. The plan uses bounded input tiers through 65,536 and a 240-second timeout for this route. The provider-reported native capability and the provider-free tests establish the wire contract. They leave documentary reasoning quality for the live trial. [OpenAI model documentation](https://developers.openai.com/api/docs/models/gpt-5.5) · [OpenRouter endpoint metadata](https://openrouter.ai/api/v1/models/openai/gpt-5.5/endpoints) · [OpenRouter tool calling](https://openrouter.ai/blog/tutorials/tool-calling/)

The advertised standard rate at the planned context length is USD 5 per million input tokens and USD 30 per million output tokens. The reservation and routing caps are USD 6 and USD 36 respectively, with a zero request fee cap. Those ceilings admit the advertised standard and flex prices and exclude the advertised fast tier. Qualification stays on the existing author, five blind reviewer seats, Gemini Evidence and triage, and independent utility routes. Construction verification uses the existing independent Gemini assessor with a native structured contract and low reasoning effort.

| Native function | Required arguments in addition to rationale | Authority |
| --- | --- | --- |
| `inspect_source` | Source ID and character offset | One bounded passage from the current Source set. |
| `inspect_assessment` | Proof or dispute artifact and zero-based index | One complete retained entry. |
| `search_sources` | Nonempty literal terms | Bound Source search. |
| `verify_construction` | Findings with Source IDs and exact citations | Independent assessment. A proposal gives no repair permission. |
| `repair_sources` | Nonempty authorized Source IDs | Available after independent verification or the existing triage gate. |
| `repair_draft` | Target findings and an explicit brief array | Pre-freeze only, within the existing revision rules. |
| `reauthor`, `extend` | Explicit targets for reauthoring; rationale for extension | Offered only under the corresponding enabled gate. The proposed continuation enables neither. |
| `accept`, `stop` | Rationale | Accept requires the available independent gates. Stop records the model's reason. |

Native action validation reports exact paths, codes and the latest rejected submission. The existing journal retains every provider response and tool decision. The dispatcher accepts a single native call and never infers a tool call from JSON text. A defective action has no mutation effect.

A complete and unambiguous audit can be recovered from the explicit observed wrapper. The 600-character narrative limit is removed, with output controlled by the authorized model envelope. Each audit field and cited finding is validated separately. An invalid check leaves an explicit partial audit and precise diagnostics. An independently valid, verbatim documentary finding remains available for review. A partial or complete audit finding can request independent verification, which remains mandatory before a post-freeze repair.

## Provider-free acceptance and live proposal

The [native continuation limits](../../research/protocols/benchmark-v5-feasibility/native-construction-continuation.yml) bind one diagnostic continuation of the existing admitted but incomplete development Matter. No new Matter is commissioned. The fixture used the retained six response failure classes through the actual production adapter, replacing only HTTP. On the retained Matter it progressed through the malformed audit wrapper and invalid tool submissions to independent verification, a scoped rewrite, five fresh blind reviews, native Evidence, triage, utility, and replay. This exercise used 25 simulated requests and verified 112 continuation records. It does not establish that the live model will choose the same judgments or actions.

The protected maximum path covers **103 provider attempts, 6,750,208 input tokens, 1,089,536 output tokens and USD 38.203392 reserved over 240 minutes**. It gives the retained construction ten frontier turns including the initial audit, and up to ten frontier turns after a changed freeze. It protects one independently authorized revision and one fresh qualification round, including the existing author and reviewer corrections and bounded Evidence escalation. Completion requires adequate construction and utility, the mandatory commissioning criteria and full independent qualification. A diagnostic stops within the approved authority and retains the reasons, historical outcomes and original admission. Exact-head CI and distinct live approval are required before dispatch.


## Follow-up after the live native continuation

The committed native tool path reached independent verification and an authorized
rewrite. The first verification proposal repeated two affected Source IDs. Every
citation in the request was exact. The combined Source-or-citation diagnostic
did not identify the duplicate fields. The revised meeting minutes cleared their
unfinished fields. The revised deed replaced the original contradictory recital
with another first-person statement that the speaker's death had already
occurred. Five fresh blind reviewers agreed on 17 propositions, and independent
adjudication approved 17 formal proof targets. Independent utility assessment
and construction verification still identified the defect. The revision remains
diagnostic, and the original admission is retained.

The optional `pcg-v5-construction-handoff-v1` contract reports the exact native
argument path for each repeated or unknown Source ID, missing affected-Source
citation, and quotation mismatch. It returns the rejected tool call for
replanning. A rejected proposal uses no verifier slot and cannot authorize
rewriting. The per-Source verification and independent authorization gates are
unchanged. The audit still records valid, exact-cited findings when a checklist
field or the top-level findings allowance fails.

GPT-5.5 stays on the pinned OpenAI route at high reasoning for the coordinator
and audit. The same model is used with 8,192 completion tokens only for direct
documentary repairs. Those isolated calls receive the dated participant-local
brief, the affected document and the independently approved instruction. The
author is asked to compare voice, date and facts with the prior document and then
reread the proposed repair for an equivalent recurrence of the defect.
Dependency-only authoring and all independent assessor routes keep their
existing commitments. No comparative reliability estimate can be inferred from
these sequential runs. The retained live run establishes that GPT-5.5 could use
the native tool path and recover from the initial action rejection in this Matter.

The [follow-up protocol](../../research/protocols/benchmark-v5-feasibility/construction-handoff-continuation.yml)
binds one new development-only continuation from the same original immutable
admission. It authorizes no new Matter, Source extension or broader reauthoring.
It protects one independently authorized revision, one full fresh qualification
round and ten construction decisions per revision. The ceiling is 103 provider
attempts, USD 43.948032 reserved, 6,750,208 input tokens, 1,150,976 completion
tokens and 240 minutes. It reserves each author slot against both the direct
repair and dependency-only paths, including their different corrective-turn
allowances. Each dispatch still charges its own committed route reservation.
Completion requires an adequate independent utility assessment, all
qualification gates and both original measurable criteria. The prior live
outcome is immutable. Dispatch requires new owner authorization and passing
exact-head CI.

## Frontier route selection for fresh Cases

The standard GPT-5.5 configuration remains available. A fresh Case can select
DeepSeek V4 Pro by setting `qualification.designer` to this native construction
route. The route then covers design, draft reflection, construction coordination
and authoring of directly verified repairs.

```yaml
qualification:
  designer:
    model: deepseek/deepseek-v4-pro
    provider: deepinfra/fp8
    family: deepseek
    output_limit: 24576
    timeout_seconds: 240
```

Keep the existing native construction profile and a five-seat panel whose
majority requires at least two families. Ordinary authors and authors of
dependent rewrites use the configured author route. Independent Gemini
construction verification, Evidence adjudication and utility assessment retain
their existing contracts.

For a Research Coordinator study, `reasoning_profile: deepseek-v4-pro` selects
the same frontier transport for Coordinator reasoning. The study binds both
route choices and their conservative ceilings at preflight. Omit the field for
the existing GPT-5.5 reasoning configuration.

The OpenRouter standard DeepInfra FP8 endpoint advertises native tools,
structured output and reasoning. Requests pin its exact routing slug with
fallbacks disabled and require the requested parameters. The request pins the
gateway route and model slug. The serving receipt reports the model and
provider label. Reasoning token counts are retained when reported. Client
verification uses substituted HTTP and replay. Live structured-output and tool
behavior on that endpoint remain unverified. The native DeepSeek API would
need its own contract for strict tools, thinking history and structured
artifacts. [OpenRouter endpoint metadata](https://openrouter.ai/api/v1/models/deepseek/deepseek-v4-pro/endpoints) · [OpenRouter provider routing](https://openrouter.ai/docs/guides/routing/provider-selection) · [DeepSeek thinking mode](https://api-docs.deepseek.com/guides/thinking_mode)

## DeepSeek reflection transport diagnostic

The standalone development batch completed plan correction and authoring for
both Cases. Both initial reflection tool requests returned HTTP 404 before
independent qualification. The archived requests used the same model,
pinned `deepinfra/fp8` endpoint, rate caps and high reasoning as the successful
design requests. Design used strict JSON Schema. Reflection sent five strict
native tools with `tool_choice: required` and no response format. The 404
receipts contain the status without the provider body or a generation ID.

DeepSeek's Chat Completions contract excludes forced and named tool choices
in thinking mode. OpenRouter lists reasoning, tools and tool selection
separately for the standard FP8 endpoint. Those entries leave the exact
combination unverified. The DeepSeek frontier profile now sends
`tool_choice: auto` while retaining high reasoning, the endpoint pin and the
existing validation of exactly one legal typed action. Other frontier profiles
keep their existing tool selection. [DeepSeek Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/) · [OpenRouter endpoint catalogue](https://openrouter.ai/api/v1/models/deepseek/deepseek-v4-pro/endpoints) · [OpenRouter routing](https://openrouter.ai/docs/guides/routing/provider-selection)

New HTTP failure receipts retain a bounded projection of the provider error
body, recognized error categories, request identifiers and available routing
counts. Raw provider text, prompts, headers and credentials stay outside that
projection. Unknown costs remain unknown and each attempt keeps its original
reservation. Old failures still replay with their original records.
[OpenRouter error handling](https://openrouter.ai/docs/api/reference/errors-and-debugging)

The stage-only output probe supports `--study deepseek-reflection --parent-case
<failed-case-id>`. It commits the retained packet and runs at most two calls.
A minimal call must return one valid tool and priced reasoning usage before
the probe sends the unchanged reflection packet through the updated adapter.
The probe validates the returned action without executing it. Execution
requires separate exact-plan authorization and a dedicated task ledger.
It leaves both original Cases and their outcomes in their historical custody.
Their drafts were never frozen. Existing Case, construction and reviewer
continuation paths do not support a pre-freeze import.

## Completing the retained repaired revision

The live handoff preserved one repaired four-Source revision and five completed
blind reviews. Seventeen propositions reached the majority threshold. The
independent adjudicator marked every one supported and supplied a deed-only
alternative for each, with an exact quotation and an explicit contribution.
The proposal reasons and alternatives agreed about sufficiency. The redundant
`complete_no_alternative` label conflicted with all 17 routes.

The retained qualification path derives single-Source existence from the
validated, approved alternatives. It records the normalized adjudication as a
separate projection bound to the exact original packet and receipt. Validation
still checks the vote threshold, support, exact quotations, distinct routes and
contributions. A claim of a single-Source proof without an approved route
requires independent clarification. A joint-only target still requires the
adjudicator's completed no-alternative assessment and inspection of all frozen
Sources. The archived contract may be replayed on its original revision with
its original failure.

The continuation verifies the prior execution under its archived contract,
checks the repaired freeze, completed panel and original adjudication and search
commitments, then runs at most one retained-dispute triage and one independent
utility assessment. Both use the existing Gemini 3.8 Flash route. Triage uses
native structured output, low reasoning and 16,384 completion tokens with no
escalation. Utility uses 8,192 completion tokens. The objective is evaluated
deterministically using the existing commissioning and utility rules. The
continuation has no authority to change Sources or publish a separate admission.

The maximum reservation is USD 0.282624 for two calls within ten minutes,
with 65,536 input tokens and 24,576 completion tokens in total. Using the
historical Matter and an HTTP-only fixture, both a qualifying completion and
an unresolved-dispute outcome replayed from the same 17 normalized approvals.
Live triage and utility judgments are still required before declaring the
objective complete.
