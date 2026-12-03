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
