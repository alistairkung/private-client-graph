# RSI Evaluation before fidelity review

For new LangGraph campaigns, set `rsi_study.live.campaign.evaluation_order`
to `evaluation-first-v2` before preflight and authorize the resulting digest.
Existing grants retain their frozen policy and replay semantics, including
`evaluation-first-v1` grants that require passing independent tests before
measurement. The policy supports up to 12 authorized reviewer requests.

1. Commit the hypothesis, intervention, constraints, roster, and comparator.
2. Build and seal the exact candidate from the authorized parent. Check the
   permitted change scope and isolated runtime. Retain the protected
   regression and behavioural acceptance outcomes as diagnostics.
3. Bind the candidate and trusted-test seal to the round. Execute the
   existing canonical paired Evaluation on the frozen development roster
   even when behavioural checks fail. Count failed deliveries on the roster.
   Retain the measurements with the scientific disposition pending.
4. Review fidelity using the sealed parent-to-candidate diff and commitment.
   The reviewer receives neither Evaluation results nor candidate-supplied
   performance claims from the research journal. Large diffs can be read in
   numbered parts. A faithful verdict requires reading each part. Under v2
   the reviewer also receives an integrity-verified summary of the diagnostics.
5. Interpret the canonical measurement in light of the sealed fidelity
   verdict. A formal test requires independent fidelity and a usable paired
   comparison. Other measurements remain exploratory and can guide a
   subsequent commitment. The Coordinator can recommend a correction as
   ensuing research. A correction for a failed deterministic check can
   still use the current round's existing bounded coding opportunity.
6. Decide whether to retain or provisionally promote. Existing paired
   thresholds, incumbent comparisons, delivery guardrails, passing protected
   checks and independent promotion requirements apply. Exploratory implementations have no
   authority as parents, comparators, or promotion targets.

The numerical record, semantic review and incumbent decision are independently
replayable. If an operational stop occurs before review, the measurements are
still readable and their scientific disposition remains untested.

The owner-side GitHub observer runs independently of the campaign.
It reconciles sealed attempts after terminal replay and applies its separate
information-disclosure and Git custody controls. Draft publication has no
admission, Evaluation or promotion authority.

## Measure a retained implementation inventory

Use a separate owner-only study and a new matching authorization digest.
Bind the original campaign grant and terminal record, its zero-paid comparator
and development snapshot, and every exact retained implementation, parent,
scientific commitment, and trusted-test receipt. Acceptance recovery can
instead pin the sealed closure of a single untested round, with both original
attempts and their separate recheck receipts. This leaves the source campaign
under its existing authority. Stage each candidate in its own
local Git store without remotes. Keep the original study and acceptance material
in their existing private custody.

Run the Coordinator's `preflight` against the destination and the retained
measurement study specification. After separate owner approval, use
`authorize` with the exact digest, then `run` from the same reviewed revision.
Use `run` again to continue from retained native records. The grant permits
DeepSeek Graph and Evidence Evaluation and bounded, performance-blind fidelity
review. The rolling wallet protects the independent final Evaluation reserves
and unresolved charges. It does not reserve the entire campaign ceiling upfront.

Run `verify` against the destination for the separate measurement and review
report. The source campaign keeps its historical dispositions. Recovered scores
provide development evidence and carry no promotion authority. The owner-side
GitHub observer accepts `--recovery-root` and `--recovery-execution` to append
verified aggregate results to the matching private draft PRs. Send only
replay-verified aggregate results and final dispositions to the Observatory.
