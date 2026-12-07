# RSI GitHub research publication

Run the owner-side observer alongside the Observatory. It follows the original study directory, verifies decisions through the exact pinned execution revision, and publishes after the applicable sealed measurement/admission boundary. Model-provider credentials are excluded from replay and publication. The owner's GitHub CLI and Git authentication stay on the owner host. Never run this publisher from a candidate checkout or expose the publication repository to a coding sandbox.

The observer reconciles every retained implementation attempt with a sealed candidate commit and meaningful application-code or application-test changes. Each attempt gets its own stable draft branch and PR, including correction attempts. The PR reports that exact attempt's disposition and review where retained; it attaches evaluation metrics only when replay binds the paired comparison to that exact candidate. An untested or unfaithful attempt is not presented as a successful scientific result. For legacy campaigns, faithful admission metadata remains present only when its original sealed admission verifies. Evaluation-first measurements are labelled `awaiting fidelity review`, `exploratory`, or `faithful`; measurement admission is never described as semantic approval. The publisher emits a terminal reconciliation status for each attempt and quarantines any attempt whose lineage, Git objects, disclosure scan, or privacy checks are uncertain.

```sh
uv run python -m tools.publish_rsi_research /absolute/study \
  --execution /absolute/trusted-execution \
  --observatory 'https://rsi-observatory-production.up.railway.app/rsi-observatory#campaign-id' \
  --watch
```

The observer can start before the grant is recorded. It exits after successful terminal publication. A network failure or an inconsistent live journal read defers publication until the next poll and leaves the scientific runner alone. A subsequent invocation can finish a stopped watcher. Run once without `--watch` for a completed campaign or add `--preview` to check replay, lineage and disclosure without GitHub access.

Routing derives from the explicit authorized starting commit and tree. The private starter and Hackathon forks are the only recognized publication destinations. The publisher also verifies that the destination is private and contains the starting commit. It checks changed regular text files against the qualified Source and reference custody, redacts case identifiers and protected names in selected research prose, and leaves raw records and receipts in owner custody. A disclosure-gate rejection leaves the campaign eligible for publication after owner investigation. The checker is a literal/provenance safeguard with conservative matching. It has no semantic declassification capability.

Heads and comparator refs are immutable and use the native grant and round identifiers. A pre-existing mismatched ref or unrelated draft is an error. GitHub can show a merge-base file view when a scientific comparator diverges from the parent. In that case the PR body supplies the exact local comparison command. Published candidates stay in draft, and scientific promotion follows native results without a GitHub merge.

The publisher prints each successful PR URL. These are the URLs to attach to the relevant round in the curated Observatory archive. Drafts link back to the Observatory campaign. Do not expose the private PR URLs in a public archive without the owner's audience approval.

The watcher can automatically publish clean commitments. If the sealed coding brief contained protected references, review both the exact code and the redacted publication before releasing it. Preview reports the disclosure digest, which binds the exact candidate commit and the exported scientific commitment. Pass an owner-only JSON mapping of candidate commits to the approved disclosure digests with `--reviewed-disclosures`. A retry can then resume. The destination must not contain registered GitHub workflows, and candidate trees cannot add them. This keeps automated publication from executing the candidate using repository-level permissions.
