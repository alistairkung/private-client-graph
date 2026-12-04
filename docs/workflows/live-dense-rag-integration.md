# Live Dense RAG integration status

Standard single-pass analysis remains the default for the synthetic practitioner
application. Dense intake is available through explicit local pilot
composition and opt-in. Production starts `private_client_graph.api.app:app`
without a Dense pilot or a Dense Workspace folder. The application image
excludes the local development launchers. Railway deploys `main` after the
GitHub checks and runs Alembic before starting the application. The additive
job migrations create storage. Starting a Dense worker or exposing either
Dense endpoint requires explicit composition. The production image smoke test
checks both endpoint boundaries with local Dense settings present and
ordinary Workspace discovery enabled. [Production image](../../Dockerfile) · [Railway configuration](../../railway.toml) · [Production gate](../../tests/production_dense_boundary.py)

## Completed qualification

- Provider-free synthetic PDF bundles used durable PostgreSQL jobs, one
  active execution and up to two waiting jobs, run-local embeddings and
  canonical graph publication.
- Native synthetic Workspace OAuth and a complete 65-PDF U8 collection were
  qualified on loopback with substituted providers. Exact authoritative
  Source text and Evidence attribution were verified. The standard
  five-PDF upload limit still applies. The approved U8 Workspace folder
  uses its own bounded collection path. [Workspace qualification](u8-workspace-qualification.md)
- The first paid U8 comparison stopped in Dense Discovery. The
  `live-dense-v1` prompt revision specifies contiguous quotations with the
  ID from the same Source. Research worker prompts, deterministic
  validation and Evidence publication rules retain their existing
  commitments. [First comparison and diagnosis](u8-paid-comparison-results.md)
- Both arms of the second paid U8 comparison completed on the same frozen
  65-Source snapshot. Each recovered six of six adjudicated relationships
  with zero false positives. Standard and Dense matched 6 and 15 of 87
  exact reference citations respectively. Dense retained every exact
  citation found by Standard and added nine across all six relationships.
  Standard took 2.25 seconds. Dense took 22.56 seconds. Four attempts settled
  at a usage-priced US$0.009252 under the US$1.30 ceiling. The peak uncached
  increment was US$0.013982. Both canonical results remained private.
- Blinded practitioner review is **deferred**. Two counterbalanced review
  packets, the facilitator guide, and the response collector are prepared
  in private custody. The measured quality gain for this single synthetic
  Matter supports further evaluation. Practitioner review effort,
  residual errors and substantive review of citations outside the
  reference are pending.

The original Benchmark v4 results and Q8 verdict retain their research
meaning. Full-context Hybrid remains the formal benchmark quality
incumbent. The U8 integration experiment is a separate product observation.
[Benchmark v4 closeout](../agent_architectures/retrieval-benchmark-v4-closeout.md)

## Operational boundaries

Dense failures preserve the stage and safe failure classification. The
worker fences the result of a stopped job and leaves subsequent jobs
queued while outstanding dispatches drain. Publication requires canonical
validation. An operator can deliberately choose a fresh standard analysis.
The pilot allows one attempt per stage and has no automatic fallback.

Production opt-in, general Workspace collections, Source revision,
reanalysis and persistent embeddings require separate decisions. Each new
paid comparison requires a new explicit dispatch authorization.

## Artifact custody

The owner-only local integration archive under
`runs/live-dense-rag-integration-2026-12-04` holds both frozen comparison
packets and their receipts, the Workspace/PDF qualification records, and
the prepared blinded review materials. The archive is outside Git and has
a SHA-256 inventory. The original execution locations remain authoritative.

| Packet | SHA-256 |
| --- | --- |
| First comparison | `eaec5021cddea8f278d3a4a219532405523a96e9a678f447907f3d50f4a0ee0c` |
| Second comparison | `bef25054a55fc1f2b370601aa02ed766dfd2cf5396408ed7e282843903d9becb` |
