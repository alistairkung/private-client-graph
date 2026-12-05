# Model-to-agent mapping for the A0 proof

The provider model IDs are the aliases bound by the retained Run plans and reported by the receipts where available. Endpoint pins and serving fingerprints document the observed route and serving state. They supply no immutable hosted weight revision. The local Dense encoder has a separately pinned artifact revision. This audit covers the publication populations reviewed on 5 December 2026 Hong Kong time.

| Population and role | Historical model identifier | Route and configuration | Retained basis |
| --- | --- | --- | --- |
| Benchmark v4 Hackathon Baseline, Evidence-Focused extraction and Name Resolution | `deepseek-flash` | Direct DeepSeek. Thinking disabled. Provider-default temperature, timeout 90 s, zero retries. The historical hackathon label refers to the Agent Design. These records concern its Benchmark v4 execution. | [V4](#record-locations) |
| Benchmark v4 Parallel Discovery relationship and Evidence workers | `deepseek-flash` | Same direct settings. Downstream comparisons reuse frozen Discovery outputs where required. | [V4](#record-locations) |
| Benchmark v4 Reasoned and full-context Hybrid Reconciliation, BM25, Dense RAG and Lexical–Dense RRF reconciliation | `deepseek-flash` | Same direct generative alias, with thinking disabled. Retrieval changes the supplied documentary context. BM25 is lexical. Dense and RRF add the local encoder below. | [V4](#record-locations), [RET](#record-locations) |
| Benchmark v4 Reflection interventions | `deepseek-flash` | Same direct generative alias. Exact-Edge Reflector, Reflector-led Evidence Recovery and Evidence Completeness use distinct prompts and stage limits. The pruning decision applies a deterministic rule to Reflector outputs. | [V4](#record-locations), [REF](#record-locations) |
| Dense and Lexical–Dense embedding computation | `BAAI/bge-small-en-v1.5` | Local CPU inference on publisher FP32 ONNX, 384 dimensions, 512-token input limit. Immutable revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` with verified model and tokenizer hashes. | [RET](#record-locations) |
| Benchmark v4 semantic Evidence equivalence | `deepseek-v4-pro` | Direct DeepSeek. Thinking disabled, temperature 0, timeout 90 s, zero retries. Exact scoring is deterministic. Incompletely adjudicated semantic comparisons retain their bounds or exact-only status. | [V4](#record-locations), [REF](#record-locations) |
| Live U8 successful Standard and Dense pair | `deepseek-flash` | Direct DeepSeek receipts for standard extraction and Dense relationship, Evidence and reconciliation stages match `deepseek-flash` and share a reported serving fingerprint. Dense adds the local BGE encoder. The displayed citation comparison uses exact matches. | [U8](#record-locations) |
| Benchmark v5 admitted-Cases Matter Designer and Source Authors | `deepseek/deepseek-v4-flash` | OpenRouter → DeepInfra. Both admitted Cases used this route for design and authorship. | [V5](#record-locations) |
| Benchmark v5 other design checkpoints | `openai/gpt-5.5`, `deepseek/deepseek-v4-pro` | Progress-study native design used GPT-5.5 via OpenRouter → OpenAI with high reasoning. The standalone DeepSeek batch used the V4 Pro DeepInfra FP8 design route and Flash for Source writing. Those DeepSeek-batch Cases stopped before the review panel. A later V4 Pro Reflection diagnostic tested a separate single-family checkpoint without qualifying a new Case. | [DEV](#record-locations) |
| Benchmark v5 blind seats 1–2 | `deepseek/deepseek-v4-flash` | OpenRouter → DeepInfra. Two independently tasked seats in the 2–2–1 profile. | [V5](#record-locations) |
| Benchmark v5 blind seats 3–4 | `openai/gpt-5-mini` | OpenRouter → OpenAI. Two independently tasked seats. | [V5](#record-locations) |
| Benchmark v5 blind seat 5 | `anthropic/claude-haiku-4.5` | OpenRouter → Anthropic. One independently tasked seat. | [V5](#record-locations) |
| Benchmark v5 Evidence Adjudicator | `google/gemini-3.8-flash` | OpenRouter → Google AI Studio. The adjudication route after the 3-of-5 vote in both retained admissions. | [V5](#record-locations) |
| Autonomous Benchmark Authoring research Coordinator | `openai/gpt-5.5` | OpenRouter → OpenAI. High reasoning for coordination. This is the first and progress live-study route. Standalone authoring cohorts contribute separately to the funnel. Local construction decisions in the completion-cost cohort used DeepSeek V4 Flash. | [DEV](#record-locations), [V5](#record-locations) |
| RSI Research Analyst, Intervention Designer and Coordinator | `deepseek-v4-pro` | Direct DeepSeek, profile `deepseek-v4-pro-direct`. Thinking enabled with high reasoning. This is the specialist-team checkpoint and the frozen route for the displayed R2 and R4 study records. | [RSI](#record-locations) |
| RSI OpenCode coding agent | `rsi/deepseek-v4-pro` → `deepseek-v4-pro` | OpenCode is the development tool. The trusted coding relay used the direct DeepSeek alias with thinking disabled. | [RSI](#record-locations) |
| RSI protected comparison | `deepseek-flash` extraction, `deepseek-v4-pro` semantic Evidence | Direct DeepSeek with separate protected execution and scoring. The high-reasoning research role has a different configuration from the semantic judge. | [RSI](#record-locations), [V4](#record-locations) |

The five-seat model key shows the v5 qualification profile used for the two admissions. Across the aggregate cohorts, some commissioned Cases did not reach the panel, and invalid reviews and reconsiderations can change the number of attempted calls. The benchmark v4 historical qualifications used independent documentary readings, and U8 used its separate ten-seat consensus. The retained public documentation for those historical qualifications establishes procedure and decisions. It does not establish a complete seat-by-seat inventory of hosted model versions.

Shared generative aliases support interpretation of the controlled architecture comparisons. They do not guarantee unchanged provider weights across execution dates. Interpret the plot within the retained matched populations, frozen upstream outputs, observed receipts and semantic limits. The verified model metadata applies to the experimental configurations, including the opt-in Dense pilot, independently of mutable application defaults.

## Record locations

The [claim-to-source manifest](scientific-verification.json) lists exact retained record paths and SHA-256 digests. The `runs/` records remain in research custody.

- **V4** · Frozen inventory and execution matrix and its semantic contract. [Evaluation methodology](../../../../docs/evaluation-methodology.md)
- **REF** · Frozen Reflector, Recovery and Completeness requests and verified semantic accounting. [Evidence Recovery design](../../../../docs/agent_architectures/reflector-led-evidence-recovery.md)
- **RET** · BM25 evaluated report and Dense/RRF commitments. [Pinned Dense encoder design](../../../../docs/agent_architectures/dense-vector-hybrid-reconciliation.md)
- **U8** · Verified application comparison and sanitized provider usage. [Public U8 projection](../../quantitative/live-u8/paired_comparison.md)
- **V5** · Both admitted Case submissions and completed review/adjudication records. [Completion-cost protocol](../../../protocols/benchmark-v5-feasibility/exploratory-completion-cost.yml)
- **DEV** · Coordinator turn requests and provider responses, targeted batch authorizations and later diagnostic. [Coordinator design](../../../../docs/workflows/benchmark-v5-research-coordinator.md)
- **RSI** · Frozen authorizations and live-study records, paired replay confirmations, protected phase models and the coding relay. [RSI result projection](../../sections/automate/outcomes.json)
