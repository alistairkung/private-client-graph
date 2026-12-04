# RSI offline model asset rehearsal

The owner-side model catalogue exposes the neutral `offline-text-embedding`
capability. Its first entry is `sentence-transformers/all-MiniLM-L6-v2` at
`1110a243fdf4706b3f48f1d95db1a4f5529b4d41` under Apache-2.0. Selecting
the capability, repository and revision together resolves a frozen manifest
for Linux Arm64. The manifest commits to the publisher paths, staged
filenames, exact byte counts, size ceilings and SHA-256 digests.

| Publisher file | Staged bytes | File ceiling | SHA-256 |
| --- | ---: | ---: | --- |
| `onnx/model_qint8_arm64.onnx` | 23,026,053 | 24,000,000 | `4278337fd0ff3c68bfb6291042cad8ab363e1d9fbc43dcb499fe91c871902474` |
| `tokenizer.json` | 466,247 | 500,000 | `be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037` |

The catalogue accepts the two saved public artifacts from an owner-supplied
local directory. Admission rejects any
unlisted entry, missing artifact, symlink, non-regular file, size mismatch
or hash mismatch. The approved total ceiling is 24,000,000 bytes. Reads are
bounded by the exact size plus one byte per artifact to detect growth.
Admission writes the verified snapshots into fresh staging under a real
workspace owned by the effective user with no group or other permissions.
Use owner-controlled workspace ancestors. Staging publishes a read-only asset
directory and canonical manifest for the worker's read-only binds, then
removes the snapshots on exit.

The owner API lives in
[`private_client_graph.rsi.provisioning.model_assets`](../../private_client_graph/rsi/provisioning/model_assets.py).
The canonical manifest's SHA-256 for the two retained files is
`ab7f729bad9ae29aa3f05496245f53819b6f84de70b5d1f01f5cd220b5e14ac6`.

## Standalone scratch runtime

Run from the repository root with the normal project Python environment,
an owner-controlled local Docker Unix socket and the previously retained
`model-rehearsal` artifacts.

```bash
uv run --no-sync python -m tools.rsi.rehearse_model \
  --retained-scratch \
  --assets "$MODEL_REHEARSAL/assets" \
  --demo "$MODEL_REHEARSAL/demo.py" \
  --docker-socket "$LOCAL_DOCKER_SOCKET" > replay.json
```

`MODEL_REHEARSAL` points to the retained
`runs/rsi-capability-provisioning/model-rehearsal` directory in the owner
workspace. The command requires `--retained-scratch` and an already
available Linux Arm64 image with the local ID
`sha256:7948909fe1b52bf9bc4e903661a698968142b7899bc99994fdf8da5c6140fedf`.
It checks the demo SHA-256
`6bf6b5b892cfbce055334923f866c5ae408111a619441211a345ddbdf13d8407`,
then invokes Docker with an empty CLI config and `--pull=never`. The
worker runs with `--network=none`, a read-only root, no capabilities,
`no-new-privileges`, UID/GID 10001 and Python `-S`. Docker caps the
container at one vCPU, 512 MiB memory including swap, and 32 PIDs. The
worker has a 15-second deadline and a two-second forced-kill grace.
The only binds are the checked demo, canonical manifest and verified assets.

The fixture uses ONNX Runtime 1.21.0 on CPU, Tokenizers 0.21.1 and NumPy
2.2.6. It embeds four synthetic documents and four paraphrased queries with a
128-token cap, attention-mask mean pooling and L2 normalization. It ranks
the 384-dimensional vectors by exact cosine using document ID to break ties.
Both fresh containers returned the four expected top hits and identical
rankings, token counts and FP32 vector bytes. The vector SHA-256 was
`56ff9d2559b778bfd6ede5ac7a3d1f778f497f945060056929bf21fff291cd36`.
A same-size tokenizer substitution failed on the host before Docker ran.
The report records both worker results, approved manifest identity and
pinned runtime identity. The rehearsal made zero paid calls.

The scratch report is standalone evidence. Candidate registration and
Evaluation require their usual package-profile receipts. The CPU
broker rejects ONNX Runtime 1.21.0 as a direct selection and rejects wheels
with executable `.pth` hooks, including the retained `coloredlogs` wheel
from that dependency closure.

## First local service profile boundary

A future service profile would expose one evaluator-mediated operation for
exact, read-only search of an immutable synthetic index. The evaluator would
launch a fresh network-disabled non-root worker with capabilities dropped,
no new privileges, a read-only root and only read-only binds for its
approved seed and configuration. Its transport would be dedicated
stdin/stdout pipes with a fixed search request and result schema. Candidate
code would have no socket, host port, Docker API or backend database access.
The evaluator would bind the image, configuration and seed digests to the
evaluation record and verify them before startup.

The first trial ceiling would be 1,024 normalized 384-component FP32 vectors
in memory, 128 queries per run, at most 10 hits per query, one vCPU,
512 MiB memory, 32 PIDs and zero writable volumes. The evaluator would cap
input and output frames at 64 KiB each, require readiness within two seconds,
enforce a five-second request deadline and a 15-second total service
lifetime, and terminate and discard the worker on every exit. The exact
index in this rehearsal runs inside the worker process.

Before model assets can enter Evaluation, the evaluator needs a reviewed
runtime admissible under package policy, candidate and test-receipt
commitments to the model manifest and exact image, and independent
verification and accounting at the mount boundary. Any future fetcher
would need pinned public source and redirect policy, bounded ingress, and
a scratch-volume quota.

## Bound case capability rehearsal

The trusted owner-side `rsi.capability_binding` module can prepare one
exact binding for an already admitted candidate. The binding commits the
candidate, tree, runtime, existing test identity, approved model manifest
and optional pinned synthetic vector service. The case entry point
revalidates the admission and compares the whole binding with the owner
digest before starting workers.

Model files come from hash verification and mount read-only at
`/rsi-model-assets` in a network-disabled candidate sandbox. The image
must match the catalogue platform. The candidate can ask for a bounded
vector search over its existing stdio protocol. The trusted owner process
mediates that request through a separate network-disabled service with
a fixed worker, configuration and synthetic seed. The candidate receives
no Docker socket, service endpoint or host path. The remaining Case time
also bounds the service request.

The case receipt records the immutable capability binding, model storage,
search dispositions and hits, and the validated graph observation. Each
Case starts fresh capability state. A protected Docker rehearsal used the
pinned Linux Arm64 runtime, verified the retained tokenizer in the
candidate, and reproduced the same receipt across two isolated Cases.

This capability path only receives substituted model responses. It
mounts approved data and exercises the synthetic service without changing
the executable Python startup-hook policy. Integrating it with a live
Evaluation grant requires resource and capability-specific test admission,
a reusable service seed policy, and operational resource accounting.
