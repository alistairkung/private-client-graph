# RSI GitHub research publication

Run the GitHub watcher on the owner host alongside the Observatory. It reads the
original study and uses the exact pinned execution revision to verify native
results. The watcher itself can run from a newer trusted checkout, including
while the original campaign is running. Keep the owner's GitHub credentials on
the host and outside the scientific runner and coding sandbox.

```sh
uv run python -m tools.publish_rsi_research /absolute/study \
  --execution /absolute/trusted-execution \
  --observatory 'https://rsi-observatory-production.up.railway.app/rsi-observatory#campaign-id' \
  --watch
```

The atomic round `result.json` written by canonical Evaluation is the durable
publication request. In Evaluation-first campaigns it is written before
independent fidelity review. The watcher discovers it independently, verifies
the sealed candidate and paired result, and opens a draft against the exact
scientific comparator. The campaign can begin review as soon as the result is
recorded, even if the watcher is offline or GitHub is unavailable. An observer
that first sees a result after review publishes the latest verified status.

Later review, scientific interpretation and incumbent decisions update the
same draft. Aggregate metrics and verified cost figures come from native
custody. Application inference, evidence judging, and coding settlement have
separate labels. Unavailable measurements stay unavailable. Research PRs
remain drafts. Scientific promotion is recorded in the campaign and never
merges a GitHub PR.

At closure the watcher reconciles every retained implementation attempt with
meaningful application code or test changes, including rejected and untested
attempts. Initial and correction commits get separate drafts. Each skipped,
quarantined or deferred attempt has a reason. A stopped watcher can resume
from the same journal at any time. GitHub head and comparator refs are
immutable. The watcher recovers a draft whose create response was lost by
looking up the same head and checking its identity. It exits after terminal
reconciliation once transient publication errors have cleared.

The starting commit, starting tree and grant determine the owner-authorized
private application repository. The destination must have zero registered
GitHub workflows and candidate trees cannot add them. GitHub objects are
transferred through a disposable bare repository. The scientific runner and
the performance-blind reviewer receive no GitHub links, credentials or
publication metadata. Candidate sandboxes stage only the sealed application
commit and its ancestors and have no GitHub network access.

The watcher checks changed paths, Git blobs and commit messages against
credential patterns and protected benchmark material. The PR replaces
benchmark identifiers and protected names in prose and scans for copied
source passages. A redacted case reference alone does not require an owner
approval. When verified research used protected case-level observations or
continued from protected evidence, a private owner review of the exact
candidate and redacted scientific commitment is still required. The digest
stays stable as verified review and decision statuses change. For attempts
requiring approval, later updates include structured statuses and aggregate
measurements. Additional review and interpretation prose stays in owner custody.
Descendants that would expose the commit require the same approval. A credential,
copied source passage or workflow in the sealed code fails the scan.

Use `--preview` to check current replay, exact lineage and disclosure without
contacting GitHub or taking the publishing watcher lock. An owner who has
reviewed the exact candidate and redacted commitment can pass the
owner-only JSON mapping of candidate commits to the previewed digests with
`--reviewed-disclosures`. After terminal reconciliation, restart the watcher or
run a one-time reconciliation when adding an approval.

Successful publications report the private PR URL. Add these links to a
curated Observatory archive only when authorized for its audience. Where
the scientific comparator diverges from the candidate's parent, the PR body
includes the exact local comparison command because GitHub shows a
merge-base diff.
