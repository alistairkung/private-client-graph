# RSI coding harnesses

OpenCode is the default. A fixed LangGraph RSI study can opt in to Deep Agents
with `coding_harness: deep-agents` and `coding_profile: native-v1`. Install the
locked optional dependency with `uv sync --locked --extra rsi-sdk`. The Python
SDK runs inside the candidate implementation step and owns its tool loop,
planning and conversation compaction. Its direct DeepSeek chat and summary
requests both pass through the existing implementation authorization and relay.

Both harnesses use the `native-v1` request envelope for a matched comparison.
They receive the frozen brief and remaining request count. Each retains its
native planning and context handling, with no edit schedule or repeated-read
policy. Deep Agents exposes file tools inside `/workspace/` and a read-only
workspace verification tool. OpenCode uses its path permissions and two fixed
read-only Git checks. Docker gives each arm an immutable seed, an isolated
writable checkout and no external network, credentials or Docker socket. The
sealed Git diff and the independently held regression and acceptance checks
remain authoritative for candidate admission.

The parent Improver graph and the existing dispatch records own recovery. Model
history and the writable Docker workspace last for one attempt. An interrupted
implementation reconciles its existing receipts. A graph checkpoint cannot
repeat an uncertain paid request or open a replacement attempt.

## Coding-only comparison

Each arm is a separate Coordinator spec with one `rsi_implementation`, a unique
absolute `coding_only_root` outside the candidate, and the candidate's frozen
parent, tree, image and `test_authority`. Use `native-v1` on both arms. Set
`request.harness` to `opencode` or `deep-agents`. The grant funds exactly the
request envelope on direct DeepSeek, with a maximum of 150 requests and 45
minutes of coding. These expanded limits apply only to coding-only grants. The
spec carries no reasoning, Case generation or Evaluation authority.

Use `python -m private_client_graph.research.coordinator --root PATH preflight
SPEC` from the frozen checkout to verify the parent, tests, image and digest.
The same root supports `status` and `verify` once authorized. `run` reconciles an
interrupted coding-only arm against its retained operation before returning.
The SDK receives the frozen intervention and acceptance criteria. Retained
comparison implementations and acceptance fixtures stay in owner custody.
