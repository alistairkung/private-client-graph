# Benchmark v5 output reliability investigation

This investigation and seven-attempt probe describe Case protocol v3. Use revision `45839cb7` to verify the original stage probe. The [versioned reviewer canonicalisation contract](benchmark-v5-reviewer-canonicalisation.md) records the subsequent feasibility retest investigation and its follow-up.

## Findings from the original feasibility pilot

The seven failed responses were checked against their exact retained request, route, prompt and schema. Input and completion counts below are the serving provider's native usage, including reasoning where applicable. Finish reasons and reasoning counts were independently retrieved by generation ID through OpenRouter's read-only metadata endpoint. The original adapter sent JSON object mode for every call and placed the full Pydantic schema in the user message. The two author requests expected top-level `title` and `text` strings. All five reviewer requests used the same frozen four Sources, cutoff and ontology. The two DeepSeek seats sent identical requests to one another, as did the two GPT-5 Mini seats. [OpenRouter generation metadata](https://openrouter.ai/docs/api/api-reference/generations/get-generation)

| Original slot | Model and serving provider | Input / completion / reasoning tokens | Finish reason (native) | Observed failure |
| --- | --- | ---: | --- | --- |
| `r0-author-DURANT_1915_LOG` | DeepSeek V4 Flash / DeepInfra | 315 / 168 / 0 | `stop` (`stop`) | Root has `type`, `properties`, `required`. The response puts documentary content inside a property of the schema it emitted. |
| `r0-author-THOMPSON_1989_CONSIGN` | DeepSeek V4 Flash / DeepInfra | 311 / 175 / 0 | `stop` (`stop`) | Root has `type` and `json_object`. The nested object contains the two strings. |
| `r0-review-r1` | DeepSeek V4 Flash / DeepInfra | 1,229 / 1,604 / 0 | `stop` (`stop`) | Three entries for one `trustee_of` proposition, in the same direction. The two supportive entries differ in rationale and routes. The third is uncertain. |
| `r0-review-r2` | DeepSeek V4 Flash / DeepInfra | 1,229 / 1,001 / 0 | `stop` (`stop`) | Support and uncertainty for the same `trustee_of` proposition, in the same direction, with different rationales. |
| `r0-review-r3` | GPT-5 Mini / OpenAI | 1,184 / 4,096 / 3,584 | `length` (`max_output_tokens`) | Truncated mid-key at line 28. Reasoning left 512 completion tokens for all remaining output. |
| `r0-review-r4` | GPT-5 Mini / OpenAI | 1,184 / 4,096 / 3,264 | `length` (`max_output_tokens`) | Truncated mid-key at line 65. Reasoning left 832 completion tokens for all remaining output. |
| `r0-review-r5` | Claude Haiku 4.5 / Anthropic | 1,297 / 1,076 / 0 | `stop` (`end_turn`) | The response opens with a Markdown fence, closes it after the JSON, and appends a prose report. |

The author failures are consistent with confusing the inline schema or JSON object mode with the requested instance. The receipts establish the shape errors and normal completion. Both DeepSeek reviews contain genuine differences in stance. Selecting the first opinion, keeping just support, or folding their entries together would change the reference inputs.

Original commissions replayed under `921d797393297e462f985e0c7496227ac5833e31` with credentials removed. The exploratory commission retained its failed disposition, 5 attempts and USD 0.00056070. The hypothesis-driven commission retained its failed disposition, 10 attempts and USD 0.02455723. The replay outputs matched the retained results, including their receipt digests.

## Structured outputs and operating limits

OpenRouter's endpoint catalog lists both `structured_outputs` and `response_format` on the committed DeepInfra DeepSeek V4 Flash, OpenAI GPT-5 Mini, Anthropic Claude Haiku 4.5 and Google AI Studio Gemini 3.8 Flash routes. The catalog lists completion ceilings of 393,216, 128,000, 64,000 and 65,536 respectively. This is advertised compatibility. The follow-up verifies live behavior for the three routes used by authors and reviewers. Gemini stays on the existing Evidence adjudication request path. [Structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs) · [Endpoint metadata](https://openrouter.ai/docs/api/api-reference/endpoints/list-endpoints)

Case protocol v3 sends a strict provider-native JSON Schema for author and reviewer requests, with the same pinned routes, required parameters and disabled provider fallback. The provider receives a structural schema. Requests explicitly disable OpenRouter Response Healing and web search. Local validation retains every original field constraint and canonical proposition rule. The prompts include generic valid examples, explicit directional and symmetric edge instructions, and exactly one opinion per canonical relationship. Each opinion can retain distinct Evidence routes and document contrary Evidence. [OpenRouter plugin settings](https://openrouter.ai/docs/guides/features/plugins/overview)

Preflight defaults author output to 2,048 tokens and reviewer output to 8,192 tokens, with explicit route settings taking precedence. The reviewer allowance adds headroom for reasoning plus the visible response. Its adequacy on substantially larger Matters remains unmeasured. The input ceiling remains 32,768 tokens for the pilot. The Designer and Evidence steps retain their 4,096-token output ceiling. Receipts retain raw content, normalized and native finish reasons, and the reasoning count when the provider returns it. A reported length stop fails the stage even if the visible content parses. A malformed response, including duplicate JSON object keys, remains unaltered in its receipt.

The proposed experiments use zero retries. With separate preauthorization, `limits.output_retries: 1` allows at most one extra attempt per author document or reviewer seat for a definitive structural failure, reported length stop or failure to connect. The case readiness check budgets every authorized retry in the initial qualification path. Each retry gets a new reservation and receipt for the original packet under the same model and settings. The seat still contributes at most one valid response. A well-formed opinion that is unwelcome, repeated canonical propositions, duplicate JSON keys, a timeout after dispatch, an uncertain reservation and a route or authorization violation are ineligible for retry. Evidence adjudication, voting and admission rules keep their existing contracts.

## Stage-only follow-up

Use the exact participant-local briefs for the two failed author slots and the exact frozen review packet for each of the five original blind seats. The author outputs stay outside the reviewer input. The probe stops at output validation. It does no voting, qualification, Evidence adjudication, admission, snapshot publication or candidate evaluation.

Require two valid top-level author documents and five individually valid reviews on the first attempt, including canonical proposition uniqueness and no length stop. Preserve any valid disagreements and all failed receipts. Require provider-free verification to reproduce all seven dispositions, identity, commitments and cost accounting. The probe succeeds as an output-contract check. It does not measure the correctness of the reference assessments or isolate the individual effect of each changed transport, prompt or allowance.

| Stage | Maximum attempts | Reservation per attempt | Maximum reservation |
| --- | ---: | ---: | ---: |
| Author | 2 | USD 0.064512 | USD 0.129024 |
| Blind reviewer | 5 | USD 0.110592 | USD 0.552960 |
| Total | 7 | | **USD 0.681984** |

Reservations use the existing rate ceilings of USD 1.50 input and USD 7.50 output per million tokens. The dispatch ceiling derives directly from the seven committed packets. Use an owner-only directory and a new task ledger. Prepare is provider-free. The execution command requires a new digest-bound authorization.

```sh
uv run --locked --offline --no-sync python -m private_client_graph.research.benchmark_v5.output_probe \
  prepare /path/to/original/private-pilot /path/to/new/private-probe-root/plan.json
```

After explicit authorization for this new plan:

```sh
uv run --locked python -m private_client_graph.workbench.approval /path/to/new/private-probe-root \
  --label 'V5 output contract stage probe'
uv run --locked python -m private_client_graph.research.benchmark_v5.output_probe \
  run /path/to/new/private-probe-root /path/to/new/private-probe-root/plan.json NEW_REQUEST_KEY \
  --approved-digest APPROVED_DIGEST --approval-reference OWNER_APPROVAL_REFERENCE
uv run --locked --offline --no-sync python -m private_client_graph.research.benchmark_v5.output_probe \
  verify /path/to/new/private-probe-root PROBE_ID
```

## Conditional fresh feasibility retest

After a successful stage probe, separately preflight and seek authorization for [one new exploratory Matter](../../research/protocols/benchmark-v5-feasibility/retest-exploratory.yml) and [one new hypothesis-driven Matter](../../research/protocols/benchmark-v5-feasibility/retest-hypothesis-driven.yml). Start fresh plans, commitments and execution identities. Retain the original 2–2–1 panel, threshold of three, independent Evidence adjudicator, four-to-six Source goal, search follow-up, and zero repair and retry allowances. Use the [original feasibility procedure](benchmark-v5-feasibility.md) for task-ledger provisioning and the existing generation CLI, with the new configurations and approvals.

The maximum is 15 attempts per Matter. One Designer, up to six Author calls, five blind reviewers, and up to three Evidence, search or triage calls reserve at most USD 1.259520 per Matter and USD 2.519040 combined. The proposed spending authorization is **USD 2.52 and 30 attempts**. Success requires both fresh commissions to reach Evidence adjudication with valid full panels, produce a deterministic retained qualification disposition, and reproduce that disposition and accounting offline. Report actual admissions, qualified proof targets, failed criteria and costs separately. A scientifically justified exclusion or missed commissioning criterion stays visible and does not trigger a repeat under this protocol.
