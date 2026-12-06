# RSI coding model profiles

The owner pins the treatment coding model in the study specification. Existing
grants without a model field resolve to DeepSeek V4 Pro and retain their
original serialization. New grants can name `deepseek-v4-pro` explicitly or
select `anthropic/claude-opus-5.5` for a collaborative OpenCode native-v1
campaign with rolling funding. OpenCode uses the provider SDK already bundled
in the pinned worker image. The owner-side relay supplies the credential and
validates complete provider receipts before delivering the response to
OpenCode. Both profiles use the same isolated workspace, independent
Implementation Review, acceptance tests and Evaluation.

OpenRouter requests use the standard Anthropic route with adaptive thinking
at high effort. The relay preserves signed reasoning blocks for tool
continuations. The relay selects the model, route, price ceilings and
supported client-tool request. It disables provider fallback, the priority
route and gateway web and response-healing plugins. Research team turns,
architecture inquiries, independent Implementation Review, extraction and
Evidence judging use their existing DeepSeek profiles.

The profile keeps OpenCode's 32,768-token working input and the relay's
192,000-byte conservative input envelope with framing headroom. Each dispatch
has a 12,288-token output ceiling, including reasoning. Opus compaction can
use the output ceiling to finish a summary. The provider's larger window is
available outside these frozen experimental bounds. A local size rejection is
eligible for existing same-session compaction and consumes no request
authority.

The Anthropic route advertises USD 4 per million input tokens, USD 20 per
million output tokens, USD 0.20 per million cache reads, USD 5 per million
default cache writes and USD 8 per million one-hour cache writes. The
conservative per-request reservation is USD 1.78176 at the maximum allowed
input and output, using the highest cache-write tariff. This value reserves
one dispatch. The owner sets separate hard OpenRouter and DeepSeek study
limits and a treatment coding allocation. The existing rolling wallet
protects independent Evaluation reserves and open exposure. A fully
verified gateway charge settles both the study and wallet records.
Incomplete, mismatched or unusable receipts retain their full exposure.

Verify current model routing, pricing and account-specific access before
authorizing live research. The serving workspace must have no eligible
Anthropic BYOK key so all eligible charges come from the approved wallet. The [OpenRouter endpoint catalogue](https://openrouter.ai/api/v1/models/anthropic/claude-opus-5.5/endpoints)
shows current tags and capability flags. The
[reasoning and continuation contract](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens)
and [usage contract](https://openrouter.ai/docs/cookbook/administration/usage-accounting)
describe the protocol used by the relay.
