# U8 Workspace Dense qualification

This loopback-only integration exercise brings the 65 frozen Benchmark v4 U8
Sources through the practitioner application. The seeder uses the dedicated
synthetic Google account. The launcher substitutes retained Discovery and
Dense Reconciliation responses from Benchmark v4 Arm A. It uses the current
practitioner application, the authoritative PDF extractor, PostgreSQL, the
verified pinned CPU encoder, current Dense ranking and assembly, and ordinary
canonical proposal review. The Benchmark v4 Run, reference, verdict and spend
records remain read-only. A paid comparison is a separate authorization.

## Prepare and seed

Use a private directory outside the checkout for the PDFs, manifests, images
and local results. The renderer uses an embedded TrueType font. The PDF title
and Drive name retain the frozen Source title. The text layer preserves the
document body, including original hard line breaks, by encoding them in its
Unicode mapping and handling visual wrapping through text positioning. Page
breaks occur at original blank lines, which the application's extractor
reinstates. Every Source's ordinal, ID, title, text digests, PDF digest and
authoritative-extraction differences are recorded. Only the PDFs go to Drive.

```sh
umask 077
mkdir -m 700 "$U8_ROOT"
uv run --with reportlab==4.4.9 python -m local_development.workspace_pilot.u8_pdfs \
  "$PCG_BENCHMARK_V4_CUSTODY" "$U8_ROOT" "$U8_TRUETYPE_FONT"
uv run python -m local_development.workspace_pilot.u8_seed \
  "$U8_ROOT" "$PCG_BENCHMARK_V4_CUSTODY" "$EXISTING_WORKSPACE_PILOT" "$U8_OPERATOR"
```

Use the existing isolated desktop consent helper with the dedicated account
if the operator grant expires. Keep its credentials and the previous Alder
manifest in their separate directories. A repeat seed verifies the account,
folder and all PDFs. It creates zero objects when the seed is complete. Keep
the U8 journal after an interruption. Its preallocated Drive ID ensures that
resuming a create cannot duplicate that object. Future runs verify the exact membership,
binary revision, SHA-256, private status, names and extracted text. Drive
advanced the general metadata version of 51 files following the first upload,
while their verified bytes, names and folder membership stayed equal. The
final manifest retains the initial metadata version for audit and pins each
file's binary head revision for the approval policy. [Drive pre-generated IDs](https://developers.google.com/workspace/drive/api/guides/manage-uploads#pre-generated_ids) · [Drive binary revisions](https://developers.google.com/workspace/drive/api/guides/change-overview)

## Review the complete folder

Build the web application and migrate an isolated local database named
`pcg_u8_workspace` to Alembic head. Use a private Unix socket at
`$U8_ROOT/socket` on port 55482 or a dedicated disposable PostgreSQL bound to
IPv4 loopback. Point `PGHOST` and `PGPORT` to that instance. Install the pinned
Dense runtime from `research/dense-runtime-requirements.txt` and point
`PCG_DENSE_MODEL_DIR` to the verified assets.

```sh
export DATABASE_URL=postgresql:///pcg_u8_workspace
uv run alembic upgrade head
npm run build --prefix web
uv run python -m local_development.workspace_pilot.u8_server \
  "$U8_ROOT" "$EXISTING_WORKSPACE_PILOT" "$U8_ARM_A_DENSE_RUN"
```

Sign in at `https://localhost:8444/app` with the dedicated synthetic account,
connect the existing read-only Workspace client, then choose **Find approved
PDFs**. Select all 65 results, preview the exact Sources, fill in the synthetic
Matter details, and approve experimental analysis. The list uses bounded direct
folder pagination and the pinned order. The upload path retains its five-PDF
limit. Other Workspace collections continue to use their existing path.
The 10 MiB PDF collection and 100,000-character ceilings apply to acquisition.
Full-context worker requests still undergo the existing preflight.

The exact PDF and extracted text commitments are verified at preview and
re-read before queueing. Handoff consumes the approved review and commits the
ordered Sources and grant commitment in the job transaction. Repeating the
same approval retrieves the existing job. Before reserving a dispatch, and
again at publication, the runner verifies the matching online grant and the
complete folder's pinned membership, private status, binary head revisions and PDF hashes. The online grant lives
solely in the local application's process. Disconnect, expiry, restart and
access loss can prevent new dispatch or publication. A failed job has a safe
stage and classification, with no automatic fallback or uncertain retry.

The initial qualification collector reads five PDFs per preview request.
Approval re-reads the full set synchronously before submission acknowledgement.
A live acquisition timing is required before treating this as a remotely
hosted path. Use another qualification milestone to evaluate a resumable
approval phase if the measured latency exceeds the target ingress deadline.

## Compare the rehearsal

Save a private copy of the resulting local Matter Proposal API response with
mode `0600`. Compare it offline, using the benchmark reference solely in the
scorer. Never upload the reference to Drive or use it as model output.

```sh
uv run python -m local_development.workspace_pilot.u8_compare \
  "$PCG_BENCHMARK_V4_CUSTODY" "$PRIVATE_U8_PROPOSAL_JSON"
```

The local render accounted for 65 of 65 Sources, 67 pages and 1,509,771 PDF
bytes. Every extracted body matched its original UTF-8 bytes. All 87 approved
relationship–Source–quotation triples remained available verbatim.

The browser rehearsal used a substituted Google HTTP boundary and the 65 real
PDF binaries. It discovered, selected and previewed all 65 Sources, resumed the
durable job after reload, and verified exact Evidence highlighting. The replay
published six of six reference relationships with Graph F1 of 1.00 and
matched 17 of the 87 reference citation triples. The provider fixtures came from
Arm A, so matching this historical result verifies the application path.
It supplies no new estimate of model quality or practitioner review effort.

| Local rehearsal measurement | Value |
| --- | ---: |
| Discovery through the substituted Google boundary | 0.05 s |
| Preview | 0.82 s |
| Approval to queue acknowledgement | 0.32 s |
| Approval to browser-observed review availability | 21.34 s |
| Active Dense execution | 20.54 s |
| Local server CPU during the browser journey | 14.83 s |
| Peak local server resident memory | 642.25 MiB |
| Automated jump from proposal review to exact Evidence highlight | 0.25 s |
| Substituted stages | 3 |
| Paid calls and charges | 0 |

The two full documentary worker requests measured 51,139 and 52,559 UTF-8
envelope bytes. The Reconciliation request measured 62,777 bytes including the
structured worker packet and selected passages. These are application byte
counts. Model token use, provider cost and blinded human review remain
unmeasured by this provider-free exercise.

## Live Drive read verification

The dedicated synthetic folder contains all 65 PDFs and no reference answers.
The repeat seed re-downloaded and verified all 65, with zero Drive objects
created. The private manifest records the original Source ID, Drive file ID,
binary head revision, original and extracted text hashes, and PDF hash. All 65
were visible and accessible to the qualification reader. The approved and
published ordered snapshot matched the original U8 Sources byte for byte.

The real-Drive browser rehearsal used the existing verified synthetic operator
grant for read-only Drive API calls and substituted the browser OAuth exchange
and the three model responses. The application performed real paginated folder
discovery, 13 preview batches, the complete approval re-read, grant and folder
verification before dispatch and publication, durable analysis, and existing
Evidence review. The native practitioner OAuth handshake was outside that
rehearsal. The protected PostgreSQL and Workspace tests separately exercised
disconnect, restart, revoked authorization, changed binary revision, changed
PDF bytes, idempotency, and publication fencing.

| Live Drive rehearsal measurement | Value |
| --- | ---: |
| Browser-observed folder discovery | 1.30 s |
| Preview of all 65 PDFs | 114.80 s |
| Approval to queue acknowledgement | 116.38 s |
| Approval to browser-observed review availability | 132.26 s |
| Active Dense job | 15.13 s |
| Local CPU during the active job | 10.69 s |
| Combined local server process peak | 696.09 MiB |
| Pinned ONNX model load | 0.13 s |
| Passage encoding, 72 rows | 8.50 s inference |
| Query encoding, 24 rows | 1.89 s inference |
| Automated jump to exact Source highlight | 0.19 s |
| Paid calls and charges | 0 |

The replay delivered Graph F1 of 1.00, six of six reference relationships and 17
matching triples out of 87 in the independent reference. It published 21
relationship–Source–quotation triples total. The same result through both
acquisition routes verifies identical integration behavior with retained
responses. Measure model quality and practitioner review effort independently
under a separately authorized protocol. The measured approval-to-queue wait
was more than seven times the active Dense execution. The remaining hosting
decision is how to make that read-only verification observable and recoverable
through ordinary request interruptions.

## Native practitioner OAuth verification

On 4 December 2026, the synthetic practitioner signed in and connected
Workspace through the real Google OAuth flow in Chrome. The local callback
returned to the connected intake. The practitioner workflow listed, selected,
previewed and approved all 65 PDFs using the native online grant for Drive
reads and authorization checks. The approved collection entered the durable
PostgreSQL queue with policy `synthetic_drive_dense_v2`. Both substituted
Discovery workers and the substituted Reconciliation stage completed, and the
job reached `succeeded` in publication.

The proposal retained the 65 original Sources in order, with byte-identical
text. It reproduced all six adjudicated relationships with Graph F1 of 1.00
and matched 17 of 87 adjudicated citation triples. All published Evidence
quotes appeared verbatim in their attributed Sources. In Chrome, selecting
one Evidence item opened its original Source and focused the exact highlighted
quotation. The result remains a reviewable proposal.

| Native Chrome qualification measurement | Value |
| --- | ---: |
| Folder discovery HTTP handler | 1.11 s |
| Authoritative preview, 13 HTTP batches total | 110.64 s |
| Approval re-read to HTTP 202 | 112.21 s |
| Active durable Dense job | 17.59 s |
| Local CPU during the active job | 12.50 s |
| Local server process peak | 747.1 MiB |
| Passage encoding, 72 rows | 10.73 s inference |
| Query encoding, 24 rows | 2.08 s inference |
| Substituted model stages | 3 |
| Paid calls and charges | 0 |
