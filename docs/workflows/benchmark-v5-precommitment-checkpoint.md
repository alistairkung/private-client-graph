# Standalone Benchmark v5 precommitment checkpoint

The checkpoint tests whether the standalone Research Coordinator can form and
precommit a defensible contrast between Exact-Edge Reflector v2 and its own
sealed Parallel Discovery v1 parent. The Coordinator chooses the documentary
mechanism, hypothesis, rivals, controls, eligibility rules and outcomes.
The checkpoint authorizes reasoning only. Four cases and their eventual paired
Evaluation are hypothetical planning inputs.

## Single-action interface

The retained DeepSeek pilot included the instruction to choose one native tool
per turn once, on line six of its system prompt. All 17 serialized requests
used high reasoning, automatic tool choice and the same pinned OpenRouter
`deepinfra/fp8` endpoint. None included `parallel_tool_calls`. The old
standalone rejection returned a generic error without explaining how to recover.

The opt-in `state-aware-v1` policy leads with the single-action rule. It tells
the model to choose exactly one advertised tool and wait for its result,
including when it asks for documentary reads. Rejections carry the affected
field, currently offered tools and applicable retained reference identifiers.
Decision mode preserves recall of existing notebook observations. The progress
view explains when discretionary investigation ends and final decision turns
begin. The application rejects a multi-call response before any of its calls run.

OpenRouter's API accepts the `parallel_tool_calls` parameter. The exact pinned
endpoint's current metadata announces reasoning and tools, with automatic tool
choice supported. It does not list `parallel_tool_calls` or forced tool choice.
Adding an unadvertised parameter to this pinned, parameter-checked route risks
a routing rejection. The checkpoint keeps automatic tool choice and high
reasoning. Live endpoint behavior under `parallel_tool_calls: false` remains
unverified. [OpenRouter Chat API](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request?explorer=true) ·
[Endpoint catalogue](https://openrouter.ai/api/v1/models/deepseek/deepseek-v4-pro/endpoints)

State and progress jointly determine the menu. Before commissioning, a regular
standalone study must commit a native round. Case, Run and Evaluation tools
become available when their corresponding retained round, Case, cohort minima
or Run exist. The checkpoint exposes neither Case nor Evaluation actions.
Its grant also rejects such reservations at the ledger boundary. Existing
standalone studies without the opt-in and RSI studies retain their interface.

## Authorization and success criteria

The [checkpoint profile](../../research/protocols/benchmark-v5-deepseek-precommitment-checkpoint.yml)
allows 12 reasoning attempts, USD 3.391488 on OpenRouter and a one-hour dispatch
window. The last two reserved turns offer a commitment or reasoned decline.
There is no direct DeepSeek, Case Generation or Evaluation allowance.

The [expanded prospective profile](../../research/protocols/benchmark-v5-arh-prospective-precommitment.yml)
uses GPT-5.5 on LangGraph and allows 30 reasoning attempts, including five
protected final decision turns, with a 9,000-second relative dispatch window.
Its OpenRouter ceiling is $38.338560. It has no Case Generation, direct
DeepSeek or Evaluation authority. The native progress policy can settle a
valid decision early.

A native-valid plan freezes to `precommitment.json` with scientific review
pending and downstream dispatch disabled. The verifier reconstructs actions
from sealed reasoning responses, checks the plan and reconciles the native
ledger without provider dispatch. Native validation checks the design pair,
cohort counts, thresholds, guardrails and hypothetical envelope.

A separate scientific review must establish that the mechanism is falsifiable,
the controls offer comparable documentary opportunity, eligibility is determined
before seeing predictions, and the outcome and inconclusive rules can distinguish
the mechanism from its rivals. A reasoned decline closes the checkpoint as a
separate outcome. Any downstream experiment needs a new owner grant.

Use the ordinary Coordinator `preflight`, `authorize`, `run` and `verify`
commands with a separate owner-only root. Review the exact resulting digest and
required CI, recheck advertised route parameters and credit outside protected RSI
allocations, and obtain separate owner authorization before any paid calls.
